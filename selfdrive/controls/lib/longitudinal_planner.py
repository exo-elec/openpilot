#!/usr/bin/env python3
import math
import time
from types import SimpleNamespace
import numpy as np

import cereal.messaging as messaging
from opendbc.car.interfaces import ACCEL_MIN, ACCEL_MAX
from openpilot.common.constants import CV
from openpilot.common.filter_simple import FirstOrderFilter
from openpilot.common.params import Params
from openpilot.common.realtime import DT_MDL
from openpilot.selfdrive.modeld.constants import ModelConstants
from openpilot.selfdrive.controls.lib.longcontrol import LongCtrlState
from openpilot.selfdrive.controls.lib.longitudinal_mpc_lib.long_mpc import (
  LongitudinalMpc, get_T_FOLLOW, get_jerk_factor, STOP_DISTANCE, COMFORT_BRAKE,
)
from openpilot.selfdrive.controls.lib.longitudinal_mpc_lib.long_mpc import T_IDXS as T_IDXS_MPC
from openpilot.selfdrive.controls.lib.drive_helpers import CONTROL_N, get_accel_from_plan
from openpilot.selfdrive.controls.radard import RADAR_TO_CAMERA
from openpilot.selfdrive.car.cruise import V_CRUISE_MAX, V_CRUISE_UNSET
from openpilot.common.swaglog import cloudlog
from exopilot.common.speed_zones import longitudinal_accel_max, longitudinal_jerk_up
from exopilot.selfdrive.controls.lib.longitudinal_policy import (
  ACCELERATION_PROFILES, acceleration_profile_limit, adaptive_follow_gap,
  apply_adaptive_accel_limit as _apply_adaptive_accel_limit,
  apply_cruise_speed_offset_mps as _apply_speed_offset,
)
from exopilot.selfdrive.controls.lib.tja import TrafficJamAssist
from exopilot.selfdrive.controls.lib.driver_activity import monitoring_speed_target
from exopilot.selfdrive.controls.lib.longitudinal_params import (
  load_accel_profile as _load_accel_profile, load_adaptive_gap_enabled as _load_adaptive_gap_enabled,
)
from exopilot.selfdrive.controls.lib.dlon import DLON
# BRSC: Bumpy Road Speed Controller — vertical-IMU roughness policy, shared across
# EOP10/NGP10/EDP10 via exopilot/selfdrive/controls/lib (see exopilot/selfdrive/controls/lib/brsc.py).
# Interacts with v_cruise the same way TJA interacts with accel: it only ever
# tightens the clamp.
from exopilot.selfdrive.controls.lib.brsc import BRSC
from exopilot.selfdrive.controls.lib.cutin_speed import CutInSpeed
from exopilot.selfdrive.controls.lib.pathd_consumer import speed_cap
from exopilot.selfdrive.controls.lib.cutin_adapter import cutin_objects, cutin_path
from exopilot.selfdrive.controls.lib.map_speed import MapSpeed
from exopilot.selfdrive.controls.lib.tlsc import TLSC_STOP_BUFFER
from exopilot.selfdrive.controls.lib.rule_channel import RuleChannelConsumer, apply_accel
# Lane Change Lead Handoff: pure-camera adjacent-lane lead tracking during
# laneChangeStarting. See exopilot/selfdrive/controls/lib/lc_lead_handoff.py.
from exopilot.selfdrive.controls.lib.lc_lead_handoff import LeadHandoff
# VTSC: vision turn speed advisory (0-250m); the one module shared with EOP10
# (NGP10 passes no comfort store and no learned speeds: plain vision target). See vtsc.py.
from exopilot.selfdrive.controls.lib.vtsc import VTSC

LON_MPC_STEP = 0.2  # first step is 0.2s
A_CRUISE_MAX_VALS = list(ACCELERATION_PROFILES["normal"])
A_CRUISE_MAX_BP = [0., 10.0, 25., 40.]
CONTROL_N_T_IDX = ModelConstants.T_IDXS[:CONTROL_N]
ALLOW_THROTTLE_THRESHOLD = 0.4
MIN_ALLOW_THROTTLE_SPEED = 2.5

# Lookup table for turns
_A_TOTAL_MAX_V = [1.7, 3.2]
_A_TOTAL_MAX_BP = [20., 40.]


class FeatureFlags:
  BRSC = 2 ** 3
  LC_LEAD_HANDOFF = 2 ** 4
  VTSC = 2 ** 5
  CUTIN = 2 ** 7
  PATHD = 2 ** 8

# BRSC: only applies above walking speed and never cuts speed below a floor.
BRSC_MIN_V_EGO = 5.0        # m/s — below this, don't apply the speed cut
BRSC_MIN_SPEED_MS = 8.3     # m/s (~30 km/h) — never cut speed below this floor


def _sm_valid(sm, service: str) -> bool:
  valid = getattr(sm, 'valid', None)
  return bool(valid.get(service, False)) if valid is not None else (service in sm)


def _sm_alive(sm, service: str) -> bool:
  alive = getattr(sm, 'alive', None)
  return bool(alive.get(service, False)) if alive is not None else (service in sm)


def _with_virtual_stop_lead(radar_state, stop_dist_m: float, v_ego: float):
  """Inject a stationary virtual stop-line lead into LongitudinalMpc when TLSC requests a red-light stop
  and no closer real lead exists, preserving leadTwo."""
  virtual_d_rel = max(0.0, stop_dist_m - TLSC_STOP_BUFFER - 2.0) + STOP_DISTANCE
  lead_one = radar_state.leadOne
  if lead_one.status and lead_one.dRel <= virtual_d_rel:
    return radar_state
  vlead = SimpleNamespace(
    status=True,
    dRel=float(virtual_d_rel),
    vLead=0.0,
    vLeadK=0.0,
    vRel=float(-v_ego),
    aLeadK=0.0,
    aLeadTau=1.5,
    modelProb=0.0,
  )
  return SimpleNamespace(leadOne=vlead, leadTwo=radar_state.leadTwo)


def get_max_accel(v_ego):
  profile = _load_accel_profile()
  profile_limit = acceleration_profile_limit(v_ego, profile, A_CRUISE_MAX_BP)
  return min(profile_limit, longitudinal_accel_max(v_ego))


def get_coast_accel(pitch):
  return np.sin(pitch) * -5.65 - 0.3  # fitted from data using xx/projects/allow_throttle/compute_coast_accel.py


def limit_accel_in_turns(v_ego, angle_steers, a_target, CP):
  """
  This function returns a limited long acceleration allowed, depending on the existing lateral acceleration
  this should avoid accelerating when losing the target in turns
  """
  # FIXME: This function to calculate lateral accel is incorrect and should use the VehicleModel
  # The lookup table for turns should also be updated if we do this
  a_total_max = np.interp(v_ego, _A_TOTAL_MAX_BP, _A_TOTAL_MAX_V)
  a_y = v_ego ** 2 * angle_steers * CV.DEG_TO_RAD / (CP.steerRatio * CP.wheelbase)
  a_x_allowed = math.sqrt(max(a_total_max ** 2 - a_y ** 2, 0.))

  return [a_target[0], min(a_target[1], a_x_allowed)]


class LongitudinalPlanner:
  def __init__(self, CP, init_v=0.0, init_a=0.0, dt=DT_MDL, speed_offset_kph=0):
    self.CP = CP
    # Driver preference: constant kph offset applied to the final v_cruise,
    # after all other limits (matches EOP10's driver_prefs.py application
    # point). Read once by the caller (plannerd.py), not re-read here --
    # default 0 is a no-op.
    self.speed_offset_kph = speed_offset_kph
    self.mpc = LongitudinalMpc(dt=dt)
    # TODO remove mpc modes when TR released
    self.mpc.mode = 'acc'
    self.fcw = False
    self.dt = dt
    self.allow_throttle = True

    self.a_desired = init_a
    self.v_desired_filter = FirstOrderFilter(init_v, 2.0, self.dt)
    self.prev_accel_clip = [ACCEL_MIN, ACCEL_MAX]
    self.output_a_target = 0.0
    self.output_should_stop = False
    self.tja = TrafficJamAssist(self.dt)
    self.tja_result = self.tja.update(init_v, None)

    self.v_desired_trajectory = np.zeros(CONTROL_N)
    self.a_desired_trajectory = np.zeros(CONTROL_N)
    self.j_desired_trajectory = np.zeros(CONTROL_N)
    self.solverExecutionTime = 0.0
    _dlon_params = Params()
    self.dlon = DLON(get_bool=_dlon_params.get_bool, get=_dlon_params.get)
    self.dlon_result = {'mode': 'Disabled', 'e2e_enabled': False, 'force_stop': False}

    # BRSC: Bumpy Road Speed Controller (vertical-IMU roughness policy)
    self.brsc = BRSC()
    self.brsc_result = None
    self.brsc_v_target = None

    # Cut-in speed trim: predicted cut-in from monoDetections -> lower cruise speed only (default off).
    self.cutin = CutInSpeed()
    # Map / navigation / traffic-light / distraction speed caps (MTSC, MSLC, NSLC, TLSC, DDSC, RCSC); every one default off,
    # they only lower the cruise speed. The posted limits (MSLC, NSLC) go through one SpeedLimitPolicy.
    _params = Params()
    self.map_speed = MapSpeed(_params.get_bool, _params.get)
    # Parallel rule channel (pathd + DPP): blends pathd's accel into the policy accel per DPP's mode (policy unchanged without it)
    self.rule_consumer = RuleChannelConsumer()

    # Lane Change Lead Handoff (pure camera)
    self.lc_handoff = LeadHandoff(radar_to_camera=RADAR_TO_CAMERA)

    # VTSC: Vision Turn Speed Control (0-250m advisory)
    self.vtsc = VTSC(enabled=False)
    self.vtsc_result = None
    self.vtsc_v_target = None

    self._adaptive_gap_enabled = _load_adaptive_gap_enabled()
    self._adaptive_gap_t_follow = None
    self._adaptive_gap_jerk_factor = None

  @staticmethod
  def parse_model(model_msg):
    if (len(model_msg.position.x) == ModelConstants.IDX_N and
      len(model_msg.velocity.x) == ModelConstants.IDX_N and
      len(model_msg.acceleration.x) == ModelConstants.IDX_N):
      x = np.interp(T_IDXS_MPC, ModelConstants.T_IDXS, model_msg.position.x)
      v = np.interp(T_IDXS_MPC, ModelConstants.T_IDXS, model_msg.velocity.x)
      a = np.interp(T_IDXS_MPC, ModelConstants.T_IDXS, model_msg.acceleration.x)
      j = np.zeros(len(T_IDXS_MPC))
    else:
      x = np.zeros(len(T_IDXS_MPC))
      v = np.zeros(len(T_IDXS_MPC))
      a = np.zeros(len(T_IDXS_MPC))
      j = np.zeros(len(T_IDXS_MPC))
    if len(model_msg.meta.disengagePredictions.gasPressProbs) > 1:
      throttle_prob = model_msg.meta.disengagePredictions.gasPressProbs[1]
    else:
      throttle_prob = 1.0
    return x, v, a, j, throttle_prob

  def update(self, sm, feature_flags=0):
    self._adaptive_gap_enabled = _load_adaptive_gap_enabled()

    # BRSC: vertical-IMU roughness policy (always fed so its internal baseline/hold
    # state stays current; application is gated below). accel_max_full=1.0 makes
    # result.accel_max double as the [0-1] accel-scale fraction directly, matching
    # TJA's own accel_scale usage below.
    brsc_enabled = bool(feature_flags & FeatureFlags.BRSC)
    if _sm_valid(sm, 'accelerometer'):
      # locationd.py maps raw IMU [v0, v1, v2] -> meas = [-v2, -v1, -v0] (vertical is -v[0]).
      v_acc = sm['accelerometer'].acceleration.v
      if len(v_acc) >= 3 and math.isfinite(v_acc[0]):
        self.brsc_result = self.brsc.update(-float(v_acc[0]), self.dt, accel_max_full=1.0)
    else:
      # Clear hold on IMU dropout so a stale roughness timer cannot stay latched forever.
      self.brsc.reset()
      self.brsc_result = None

    # DLON: always-on standard behavior of this branch, not user-selectable
    # (automatic ACC/E2E switching only -- no forced-mode override exists).
    self.dlon_result = self.dlon.update(sm, mpc_crash_cnt=getattr(self.mpc, 'crash_cnt', 0))
    mode = 'blended' if self.dlon_result['e2e_enabled'] else 'acc'

    if len(sm['carControl'].orientationNED) == 3:
      accel_coast = get_coast_accel(sm['carControl'].orientationNED[1])
    else:
      accel_coast = ACCEL_MAX

    v_ego = sm['carState'].vEgo
    self.tja_result = self.tja.update(v_ego, sm['radarState'].leadOne)

    v_cruise_kph = min(sm['carState'].vCruise, V_CRUISE_MAX)
    v_cruise = v_cruise_kph * CV.KPH_TO_MS
    v_cruise_initialized = sm['carState'].vCruise != V_CRUISE_UNSET

    long_control_off = sm['controlsState'].longControlState == LongCtrlState.off
    force_slow_decel = sm['controlsState'].forceDecel

    # Reset current state when not engaged, or user is controlling the speed
    reset_state = long_control_off if self.CP.openpilotLongitudinalControl else not sm['selfdriveState'].enabled
    # PCM cruise speed may be updated a few cycles later, check if initialized
    reset_state = reset_state or not v_cruise_initialized

    # No change cost when user is controlling the speed, or when standstill
    prev_accel_constraint = not (reset_state or sm['carState'].standstill)

    if mode == 'acc':
      profile_limit = acceleration_profile_limit(v_ego, _load_accel_profile(), A_CRUISE_MAX_BP)
      max_accel = min(_apply_adaptive_accel_limit(profile_limit, v_cruise, v_ego), longitudinal_accel_max(v_ego))
      accel_clip = [ACCEL_MIN, max_accel]
      steer_angle_without_offset = sm['carState'].steeringAngleDeg - sm['liveParameters'].angleOffsetDeg
      accel_clip = limit_accel_in_turns(v_ego, steer_angle_without_offset, accel_clip, self.CP)
    else:
      accel_clip = [ACCEL_MIN, ACCEL_MAX]

    if reset_state:
      self.v_desired_filter.x = v_ego
      # Clip aEgo to cruise limits to prevent large accelerations when becoming active
      self.a_desired = np.clip(sm['carState'].aEgo, accel_clip[0], accel_clip[1])

    # Prevent divergence, smooth in current v_ego
    self.v_desired_filter.x = max(0.0, self.v_desired_filter.update(v_ego))
    x, v, a, j, throttle_prob = self.parse_model(sm['modelV2'])
    # Don't clip at low speeds since throttle_prob doesn't account for creep
    self.allow_throttle = throttle_prob > ALLOW_THROTTLE_THRESHOLD or v_ego <= MIN_ALLOW_THROTTLE_SPEED

    if not self.allow_throttle:
      clipped_accel_coast = max(accel_coast, accel_clip[0])
      clipped_accel_coast_interp = np.interp(v_ego, [MIN_ALLOW_THROTTLE_SPEED, MIN_ALLOW_THROTTLE_SPEED*2], [accel_clip[1], clipped_accel_coast])
      accel_clip[1] = min(accel_clip[1], clipped_accel_coast_interp)

    # BRSC: reduce cruise speed while rough-road hold is active. Gated on v_ego and
    # floored so a long rough stretch can't crawl the car below a safe minimum.
    self.brsc_v_target = None
    if (brsc_enabled and self.brsc_result is not None
        and self.brsc_result.active and v_ego > BRSC_MIN_V_EGO):
      self.brsc_v_target = max(v_cruise * self.brsc_result.speed_factor, BRSC_MIN_SPEED_MS)
      v_cruise = min(v_cruise, self.brsc_v_target)

    # Cut-in speed trim (monoDetections, opt-in): only ever lowers v_cruise; the MPC keeps braking authority.
    cutin_objs, cutin_fresh = cutin_objects(sm)
    cutin = self.cutin.update(v_ego, cutin_objs, self.dt, enabled=bool(feature_flags & FeatureFlags.CUTIN), fresh=cutin_fresh,
                            path=cutin_path(sm) if cutin_fresh else None)
    if cutin.target_speed is not None:
      v_cruise = min(v_cruise, cutin.target_speed)

    # pathd add-on speed factor (opt-in): only ever lowers v_cruise, floored; the MPC keeps braking authority.
    if feature_flags & FeatureFlags.PATHD:
      pa_cap = speed_cap(v_ego, sm['pathAdjust'].speedFactor, bool(_sm_alive(sm, 'pathAdjust') and _sm_valid(sm, 'pathAdjust')))
      if pa_cap is not None:
        v_cruise = min(v_cruise, pa_cap)

    # VTSC: advisory vision-only turn speed, 0-250m. Only clamps v_cruise while
    # ENTERING/TURNING (see vtsc.py's state machine); target_speed is None
    # otherwise, matching TJA/BRSC's "only ever tightens" contract. No speed
    # floor here -- checked against EOP10's own application site
    # (longitudinal_planner.py's `if self.vtsc_v_target < v_cruise: v_cruise =
    # self.vtsc_v_target`), which has none either; this matches parity rather
    # than being a gap relative to it.
    vtsc_enabled = bool(feature_flags & FeatureFlags.VTSC)
    self.vtsc_v_target = None
    if _sm_valid(sm, 'modelV2'):
      self.vtsc_result = self.vtsc.update(v_ego, sm['modelV2'], enabled=vtsc_enabled)
      self.vtsc_v_target = self.vtsc_result.target_speed
      if self.vtsc_v_target is not None:
        v_cruise = min(v_cruise, self.vtsc_v_target)

    map_speed = self.map_speed.update(sm, v_ego, v_cruise, self.vtsc_v_target, bool(self.output_should_stop), self.dt)
    if map_speed.cap is not None:
      v_cruise = min(v_cruise, map_speed.cap)

    if force_slow_decel:
      v_cruise = 0.0

    # Driver preference: constant kph offset on the final v_cruise. Applied
    # last, matching EOP10's own placement (driver_prefs.py's application
    # site is the last v_cruise adjustment before mpc.set_weights there too).
    # Deliberate divergence from EOP10: EOP10 applies the offset
    # unconditionally, so a positive offset can add speed back on top of a
    # force_slow_decel zero -- verified by tracing EOP10's v_cruise clamps
    # between the two sites, none of which re-raise v_cruise once zeroed.
    # force_slow_decel is set by selfdrived for driver-distraction/escalation
    # events; a user-set positive offset must not undo that here, so the
    # offset is skipped while force_slow_decel is active. Default 0 makes
    # this a no-op for anyone who hasn't set the param either way.
    if self.speed_offset_kph and not force_slow_decel:
      v_cruise = max(0.0, _apply_speed_offset(v_cruise, self.speed_offset_kph))

    personality = sm['selfdriveState'].personality
    # Lane Change Lead Handoff — if laneChangeStarting, replace radarState.leadOne
    # with the lead in the target lane so both adaptive gap and MPC track it.
    lc_lead_handoff_enabled = bool(feature_flags & FeatureFlags.LC_LEAD_HANDOFF)
    radar_state_for_mpc = sm['radarState']
    if _sm_valid(sm, 'modelV2'):
      model_meta = sm['modelV2'].meta
      radar_state_for_mpc = self.lc_handoff.update(
        enabled=lc_lead_handoff_enabled,
        model_v2=sm['modelV2'],
        radar_state=sm['radarState'],
        lc_state=model_meta.laneChangeState,
        lc_dir=model_meta.laneChangeDirection,
        v_ego=v_ego,
        now=time.monotonic(),
      )

    self._adaptive_gap_t_follow = None
    self._adaptive_gap_jerk_factor = None
    lead_one = radar_state_for_mpc.leadOne
    if self._adaptive_gap_enabled and lead_one.status:
      self._adaptive_gap_t_follow, self._adaptive_gap_jerk_factor = adaptive_follow_gap(
        v_ego, lead_one.dRel, lead_one.vLead, get_T_FOLLOW(personality),
        get_jerk_factor(personality), STOP_DISTANCE, COMFORT_BRAKE)

    self.mpc.set_weights(
      prev_accel_constraint, personality=personality, jerk_factor=self._adaptive_gap_jerk_factor)
    self.mpc.set_cur_state(self.v_desired_filter.x, self.a_desired)

    # TLSC virtual stop-line lead (CarrotPilot / FrogPilot pattern): when a red/yellow traffic
    # light is active ahead with no closer real lead, feed a stationary stop-line lead into
    # LongitudinalMpc (preserving leadTwo) so MPC executes a smooth, jerk-limited full stop.
    if map_speed.tlsc_distance is not None:
      radar_state_for_mpc = _with_virtual_stop_lead(radar_state_for_mpc, map_speed.tlsc_distance, v_ego)

    v_cruise = monitoring_speed_target(v_cruise, force_slow_decel)
    self.mpc.update(radar_state_for_mpc, v_cruise, x, v, a, j, personality=personality,
                    t_follow_override=self._adaptive_gap_t_follow)

    self.v_desired_trajectory = np.interp(CONTROL_N_T_IDX, T_IDXS_MPC, self.mpc.v_solution)
    self.a_desired_trajectory = np.interp(CONTROL_N_T_IDX, T_IDXS_MPC, self.mpc.a_solution)
    self.j_desired_trajectory = np.interp(CONTROL_N_T_IDX, T_IDXS_MPC[:-1], self.mpc.j_solution)

    # TODO counter is only needed because radar is glitchy, remove once radar is gone
    self.fcw = self.mpc.crash_cnt > 2 and not sm['carState'].standstill
    if self.fcw:
      cloudlog.info("FCW triggered")

    # Interpolate 0.05 seconds and save as starting point for next iteration
    a_prev = self.a_desired
    self.a_desired = float(np.interp(self.dt, CONTROL_N_T_IDX, self.a_desired_trajectory))
    self.v_desired_filter.x = self.v_desired_filter.x + self.dt * (self.a_desired + a_prev) / 2.0

    action_t =  self.CP.longitudinalActuatorDelay + DT_MDL
    output_a_target_mpc, output_should_stop_mpc = get_accel_from_plan(self.v_desired_trajectory, self.a_desired_trajectory, CONTROL_N_T_IDX,
                                                                        action_t=action_t, vEgoStopping=self.CP.vEgoStopping)
    output_a_target_e2e = sm['modelV2'].action.desiredAcceleration
    output_should_stop_e2e = sm['modelV2'].action.shouldStop

    if mode == 'acc':
      output_a_target = output_a_target_mpc
      self.output_should_stop = output_should_stop_mpc
    else:
      output_a_target = min(output_a_target_mpc, output_a_target_e2e)
      self.output_should_stop = output_should_stop_e2e or output_should_stop_mpc

    if self.dlon_result.get('force_stop', False):
      self.output_should_stop = True
    if map_speed.tlsc_distance is not None and map_speed.tlsc_distance <= TLSC_STOP_BUFFER + 3.0 and v_ego < 1.5 and not sm['carState'].gasPressed:
      self.output_should_stop = True
      output_a_target = min(output_a_target, -1.0)

    for idx in range(2):
      accel_clip[idx] = np.clip(accel_clip[idx], self.prev_accel_clip[idx] - 0.05, self.prev_accel_clip[idx] + 0.05)
    # Limit only rising acceleration. Planner-requested braking remains
    # immediately available.
    if self.tja_result.active:
      output_a_target = min(output_a_target, longitudinal_accel_max(v_ego) * self.tja_result.accel_scale)
    # BRSC: cap positive accel while rough-road hold is active.
    if brsc_enabled and self.brsc_result is not None and self.brsc_result.active:
      accel_scale = min(max(self.brsc_result.accel_max, 0.0), 1.0)
      output_a_target = min(output_a_target, longitudinal_accel_max(v_ego) * accel_scale)
    if not reset_state and output_a_target > 0.0:
      # Only throttle positive acceleration buildup; releasing brakes toward 0.0 must stay immediate.
      jerk_up_base = max(self.output_a_target, 0.0)
      output_a_target = min(output_a_target,
                            jerk_up_base + longitudinal_jerk_up(v_ego) * self.tja_result.jerk_scale * self.dt)
    output_a_target = apply_accel(self.rule_consumer, sm, float(output_a_target), self.dt)
    self.output_a_target = np.clip(output_a_target, accel_clip[0], accel_clip[1])
    self.prev_accel_clip = accel_clip

  def publish(self, sm, pm):
    plan_send = messaging.new_message('longitudinalPlan')

    plan_send.valid = sm.all_checks(service_list=['carState', 'controlsState', 'selfdriveState', 'radarState'])

    longitudinalPlan = plan_send.longitudinalPlan
    longitudinalPlan.modelMonoTime = sm.logMonoTime['modelV2']
    longitudinalPlan.processingDelay = (plan_send.logMonoTime / 1e9) - sm.logMonoTime['modelV2']
    longitudinalPlan.solverExecutionTime = self.mpc.solve_time

    longitudinalPlan.speeds = self.v_desired_trajectory.tolist()
    longitudinalPlan.accels = self.a_desired_trajectory.tolist()
    longitudinalPlan.jerks = self.j_desired_trajectory.tolist()

    longitudinalPlan.hasLead = sm['radarState'].leadOne.status
    longitudinalPlan.longitudinalPlanSource = self.mpc.source
    longitudinalPlan.fcw = self.fcw

    longitudinalPlan.aTarget = float(self.output_a_target)
    longitudinalPlan.shouldStop = bool(self.output_should_stop)
    longitudinalPlan.allowBrake = True
    longitudinalPlan.allowThrottle = bool(self.allow_throttle)
    longitudinalPlan.dlonMode = self.dlon_result['mode']
    longitudinalPlan.dlonModeKind = self.dlon_result['mode'].lower()  # enum names are the lower-cased mode strings
    longitudinalPlan.dlonE2EEnabled = bool(self.dlon_result['e2e_enabled'])
    longitudinalPlan.dlonForceStop = bool(self.dlon_result.get('force_stop', False))
    longitudinalPlan.tjaActive = bool(self.tja_result.active)
    longitudinalPlan.tjaCutIn = bool(self.tja_result.cut_in)
    longitudinalPlan.tjaDesiredGap = float(self.tja_result.desired_gap)

    # BRSC debug info
    if self.brsc_result is not None:
      longitudinalPlan.brscActive = self.brsc_result.active
      longitudinalPlan.brscRoughness = float(self.brsc_result.roughness_rms)
    if self.brsc_v_target is not None:
      longitudinalPlan.brscSpeed = float(self.brsc_v_target)

    pm.send('longitudinalPlan', plan_send)
