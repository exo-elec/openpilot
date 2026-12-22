#!/usr/bin/env python3
import math
import time
from types import SimpleNamespace
import numpy as np

import cereal.messaging as messaging
from cereal import log
from openpilot.system.socketd.vehicle.car.vehicle_model import VehicleModel

# Upstream used opendbc.car.interfaces.ACCEL_MIN/ACCEL_MAX (generic per-car limits).
# EOP uses Tesla CarControllerParams directly (single-vehicle fork; opendbc removed).
from openpilot.system.socketd.vehicle.tesla.values import CarControllerParams
ACCEL_MIN = CarControllerParams.ACCEL_MIN
ACCEL_MAX = CarControllerParams.ACCEL_MAX
from openpilot.common.constants import CV
from openpilot.common.filter_simple import FirstOrderFilter
from openpilot.common.params import Params
from openpilot.common.realtime import DT_MDL
from openpilot.selfdrive.modeld.constants import ModelConstants
from openpilot.selfdrive.controls.lib.longcontrol import LongCtrlState
from openpilot.selfdrive.controls.lib.longitudinal_mpc_lib.long_mpc import (
  LongitudinalMpc, T_IDXS as T_IDXS_MPC,
  get_T_FOLLOW, get_jerk_factor, STOP_DISTANCE, COMFORT_BRAKE,
)
from openpilot.selfdrive.controls.lib.drive_helpers import CONTROL_N, get_accel_from_plan
from openpilot.system.socketd.vehicle.car.cruise import V_CRUISE_MAX, V_CRUISE_UNSET
from openpilot.common.swaglog import cloudlog
from exopilot.common.speed_zones import (CRAWL_SPEED_MPS, HIGHWAY_SPEED_MPS, MAX_SPEED_MPS, URBAN_SPEED_MPS,
                                    longitudinal_accel_max, longitudinal_jerk_up)
from exopilot.selfdrive.controls.lib.tja import TrafficJamAssist
from exopilot.selfdrive.controls.lib.runtime_policy import limit_accel_in_turns
from exopilot.selfdrive.controls.lib.driver_activity import monitoring_speed_target
from exopilot.selfdrive.controls.lib.longitudinal_params import LongitudinalSettings
from exopilot.selfdrive.controls.lib.rule_channel import RuleChannelConsumer, apply_accel
from exopilot.selfdrive.controls.lib.longitudinal_policy import (
  ACCELERATION_PROFILES, acceleration_profile_limit, adaptive_follow_gap,
  apply_adaptive_accel_limit as _apply_adaptive_accel_limit,
)

# EOP: Vision Turn Speed Control
from exopilot.selfdrive.controls.lib.vtsc import VTSC, ComfortCalibration, CurvatureBucket
from exopilot.selfdrive.controls.lib.speed_utils import get_learned_speed
# VTSC comfort per curve sharpness, read from and learned into these params (the shared VTSC has no Params of its own)
VTSC_COMFORT_KEYS = {CurvatureBucket.MILD: 'TSCTargetLatAccelMild', CurvatureBucket.MEDIUM: 'TSCTargetLatAccelMedium',
                     CurvatureBucket.SHARP: 'TSCTargetLatAccelSharp'}
# EOP: Dynamic Longitudinal Profile
from exopilot.selfdrive.controls.lib.dlon import DLON
from openpilot.selfdrive.controls.lib.accel_boost import AccelBoost
from openpilot.selfdrive.controls.lib.curve_speed import CurveSpeed
# Map / navigation / traffic-light / distraction / road-condition speed caps, shared with NGP10
# (MTSC, MSLC, NSLC, TLSC, DDSC, RCSC; the posted limits through one SpeedLimitPolicy)
from exopilot.selfdrive.controls.lib.map_speed import MapSpeed
from exopilot.selfdrive.controls.lib.tlsc import TLSC_STOP_BUFFER
from exopilot.system.plp.locate import PlpHorizonFallbackProxy
# EOP: Driver Preferences (speed offset, following distance)
from openpilot.selfdrive.controls.lib.driver_prefs import DriverPrefs
# EOP: SQSC - Surface Quality Speed Controller (road quality speed control)
from openpilot.selfdrive.controls.lib.sqsc import SQSC
# EOP: Lane Change Lead Handoff (pure camera — adjacent lead tracking during lane change)
from openpilot.selfdrive.controls.lib.lc_lead_handoff import LaneChangeLeadHandoff
# BRSC: Bumpy Road Speed Controller — vertical-IMU roughness policy, shared across
# EOP10/NGP10/EDP10 via exopilot/selfdrive/controls/lib (see exopilot/selfdrive/controls/lib/brsc.py).
# Interacts with v_cruise the same way VTSC/SQSC/RCSC do: it only ever tightens the
# clamp already established by VTSC/MTSC's curve-speed blend earlier in update().
from exopilot.selfdrive.controls.lib.brsc import BRSC

LON_MPC_STEP = 0.2  # first step is 0.2s
# EOP: breakpoints aligned with CRAWL/URBAN/HIGHWAY/MAX (0/43/86/130 km/h).
# Upstream: [0, 10, 25, 40] m/s
A_CRUISE_MAX_BP = [CRAWL_SPEED_MPS, URBAN_SPEED_MPS, HIGHWAY_SPEED_MPS, MAX_SPEED_MPS]

# EOP: Acceleration profiles (merged from FrogPilot)
# Normal: stock conservative curve
# Eco: gentler curve for efficiency / smoother ride
# Sport: more aggressive curve for responsive feel
_A_CRUISE_PROFILES = ACCELERATION_PROFILES

CONTROL_N_T_IDX = ModelConstants.T_IDXS[:CONTROL_N]
ALLOW_THROTTLE_THRESHOLD = 0.4
MIN_ALLOW_THROTTLE_SPEED = 2.5

# Product names stay at this boundary; policies and cache implementation are shared.
_longitudinal_settings = LongitudinalSettings()
_load_accel_profile = _longitudinal_settings.load_accel_profile
_load_adaptive_gap_enabled = _longitudinal_settings.load_adaptive_gap_enabled


def get_max_accel(v_ego, v_cruise=None):
  profile = _load_accel_profile()
  profile_limit = acceleration_profile_limit(v_ego, profile, A_CRUISE_MAX_BP, _A_CRUISE_PROFILES)
  if v_cruise is not None:
    profile_limit = _apply_adaptive_accel_limit(profile_limit, v_cruise, v_ego)
  return min(profile_limit, longitudinal_accel_max(v_ego))


def _sm_valid(sm, key: str) -> bool:
  valid = getattr(sm, 'valid', None)
  return bool(valid.get(key, False)) if valid is not None else (key in sm)


def _sm_alive(sm, key: str) -> bool:
  alive = getattr(sm, 'alive', None)
  return bool(alive.get(key, False)) if alive is not None else (key in sm)


def _sm_updated(sm, key: str) -> bool:
  updated = getattr(sm, 'updated', None)
  return bool(updated.get(key, False)) if updated is not None else (key in sm)


def _with_virtual_stop_lead(radar_state, stop_dist_m: float, v_ego: float = 0.0):
  """Inject a stationary virtual stop-line lead into LongitudinalMpc when TLSC requests a red-light stop
  and no closer real lead exists (CarrotPilot/FrogPilot stop-line MPC pattern)."""
  # Shift target stopping point inside TLSC_STOP_BUFFER (+2.0m nose margin) so MPC holds before the stop line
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


# BRSC: Bumpy Road Speed Controller — reduce speed/accel on rough pavement, detected
# from vertical IMU acceleration (exopilot.selfdrive.controls.lib.brsc). Only applies above
# walking speed and never cuts speed below a floor, mirroring VTSC's MIN_VELOCITY.
BRSC_MIN_V_EGO = 5.0        # m/s — below this, don't apply the speed cut
BRSC_MIN_SPEED_MS = 8.3     # m/s (~30 km/h) — never cut speed below this floor
_brsc_enabled_cache = {'ts': 0.0, 'enabled': True}


def _load_brsc_enabled():
  """Read the BRSC toggle from Params (cached, 2s TTL)."""
  global _brsc_enabled_cache
  now = time.monotonic()
  if now - _brsc_enabled_cache['ts'] < 2.0:
    return _brsc_enabled_cache['enabled']
  p = Params().get("BRSCEnabled")
  enabled = p != b"0" if p else True
  _brsc_enabled_cache = {'ts': now, 'enabled': enabled}
  return enabled

def get_coast_accel(pitch):
  return np.sin(pitch) * -5.65 - 0.3  # fitted from data using xx/projects/allow_throttle/compute_coast_accel.py


class LongitudinalPlanner:
  def __init__(self, CP, init_v=0.0, init_a=0.0, dt=DT_MDL):
    self.CP = CP
    self.VM = VehicleModel(CP)  # EOP: VehicleModel for accurate lateral accel calculation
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
    self.rule_consumer = RuleChannelConsumer()  # shared parallel rule channel (pathadjustd + DPP); policy unchanged without it
    self.output_should_stop = False
    self.tja = TrafficJamAssist(self.dt)
    self.tja_result = self.tja.update(init_v, None)

    self.v_desired_trajectory = np.zeros(CONTROL_N)
    self.a_desired_trajectory = np.zeros(CONTROL_N)
    self.j_desired_trajectory = np.zeros(CONTROL_N)
    self.solverExecutionTime = 0.0

    # VTSC: the shared one, with EOP10's Params-backed comfort calibration and its learned curve speeds
    self._vtsc_params = Params()
    vp = self._vtsc_params
    self.vtsc = VTSC(enabled=False, comfort=ComfortCalibration(
      read=lambda b: vp.get(VTSC_COMFORT_KEYS[b]),
      write=lambda b, v: vp.put_nonblocking(VTSC_COMFORT_KEYS[b], float(v))))
    self._vtsc_flags = (False, False)  # (VTSCEnabled, CurveSpeedLearnEnabled), re-read at most once per second
    self._vtsc_flags_t = -1e9
    self.vtsc_v_target = None

    # EOP: DLON initialization
    _dlon_params = Params()
    self.dlon = DLON(get_bool=_dlon_params.get_bool, get=_dlon_params.get)
    self.dlon_e2e_enabled = False
    self.dlon_force_stop = False
    self.dlon_result = {'mode': 'Disabled', 'e2e_enabled': False, 'force_stop': False}
    # openpilot 1.0, applied to the model's acceleration only (DLON's model path), as on dev/NGP10: a personality
    # boost on a clear road and an early ease-off before sharp curves the model's path sees
    self.accel_boost = AccelBoost(self.dt)
    self.curve_speed = CurveSpeed(self.dt)

    # Map / navigation / light / distraction / road-condition speed caps: the shared MapSpeed, as NGP10. ExoPilot adds the
    # learned curve speeds (cslb, behind CurveSpeedLearnEnabled) and MTSC's comfort lateral acceleration (TSCTargetLatAccel).
    _map_params = Params()
    self.map_speed = MapSpeed(_map_params.get_bool, _map_params.get, learned_speed=self._mtsc_learned_speed,
                              lat_accel=lambda: _map_params.get("TSCTargetLatAccel"))
    self._plp_horizon_proxy = PlpHorizonFallbackProxy(_map_params.get)
    self.map_speed_result = None

    # EOP: Driver Preferences initialization
    self.driver_prefs = DriverPrefs()

    # EOP: SQSC initialization (Surface Quality Speed Controller)
    self.sqsc = SQSC()
    self.sqsc_v_target = None

    # BRSC: Bumpy Road Speed Controller (vertical-IMU roughness policy)
    self.brsc = BRSC()
    self.brsc_result = None
    self.brsc_v_target = None

    # EOP: LHLC initialization (Long Horizon Lateral Controller - 500m Hybrid A* from pathd)
    self.lhlc_active = False
    self.lhlc_v_target = None

    # EOP: Adaptive Gap (dynamic t_follow modulation based on lead relative speed)
    self._adaptive_gap_enabled = _load_adaptive_gap_enabled()

    # EOP: Lane Change Lead Handoff (pure camera)
    self.lc_handoff = LaneChangeLeadHandoff()

    # EOP: Speed limit pre-announcement TTS deduplication
    self._sl_tts_announced_limit = None
    self._sl_tts_announced_distance = float('inf')
    self._sl_tts_text = None

    self.vtsc_using_learned = False

  def _announce_speed_limit_change(self) -> None:
    """A spoken notice when the map shows a limit at least 20 km/h different within 300 m (once per limit, or again 100 m closer)."""
    self._sl_tts_text = None
    mslc = self.map_speed.mslc
    upcoming, current = getattr(mslc, 'upcoming_limit', None), mslc.current_limit
    distance = getattr(mslc, 'distance_to_limit', float('inf'))
    if self.map_speed.flags['mslc'] and upcoming is not None and current is not None and 10.0 < distance < 300.0:
      diff_kmh = upcoming - current
      if abs(diff_kmh) >= 20 and (self._sl_tts_announced_limit != upcoming or distance < self._sl_tts_announced_distance - 100.0):
        self._sl_tts_announced_limit = upcoming
        self._sl_tts_announced_distance = distance
        self._sl_tts_text = f"Speed limit {'drops to' if diff_kmh < 0 else 'rises to'} {upcoming} ahead."
    elif not (upcoming is not None and current is not None and 10.0 < distance < 300.0):
      self._sl_tts_announced_limit = None
      self._sl_tts_announced_distance = float('inf')

  def _mtsc_learned_speed(self, lat: float, lon: float, curvature: float) -> float:
    """MTSC's learned curve speed (m/s, 0 = none) at mapd's position, while CurveSpeedLearnEnabled is on."""
    if not self._vtsc_flags[1] or (lat == 0.0 and lon == 0.0):
      return 0.0
    return get_learned_speed(lat, lon, curvature, True, min_speed_kph=20.0)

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

  def _apply_speed_limit(self, v_cruise: float, v_limit: float | None) -> float:
    """Apply a speed limit to cruise speed if it's lower."""
    if v_limit is not None and v_limit < v_cruise:
      return v_limit
    return v_cruise

  def update(self, sm):
    # EOP: Refresh cached params
    self._adaptive_gap_enabled = _load_adaptive_gap_enabled()

    # EOP: DLON - Dynamic Longitudinal Profile
    # DLON can override experimental mode based on environmental triggers
    self.dlon_result = self.dlon.update(sm, mpc_crash_cnt=getattr(self.mpc, 'crash_cnt', 0))
    self.dlon_e2e_enabled = self.dlon_result['e2e_enabled']
    self.dlon_force_stop = self.dlon_result.get('force_stop', False)

    # DLON mode directly selects acc/blended based on profile (ACC/E2E/Dynamic)
    mode = 'blended' if self.dlon_e2e_enabled else 'acc'

    if len(sm['carControl'].orientationNED) == 3:
      accel_coast = get_coast_accel(sm['carControl'].orientationNED[1])
    else:
      accel_coast = ACCEL_MAX

    v_ego = sm['carState'].vEgo

    # BRSC: Bumpy Road Speed Controller — vertical-IMU roughness policy (always fed
    # so its internal baseline/hold state stays current; application is gated below).
    # locationd.py maps raw accelerometer [x, y, z] via meas = [-v[2], -v[1], -v[0]],
    # so the vertical (up/down) axis is -v[0], not longitudinal v[2].
    brsc_enabled = _load_brsc_enabled()
    if _sm_valid(sm, 'accelerometer'):
      accel_v = sm['accelerometer'].acceleration.v
      if len(accel_v) >= 1:
        self.brsc_result = self.brsc.update(-accel_v[0], self.dt, accel_max_full=1.0)
      else:
        self.brsc.reset()
        self.brsc_result = None
    else:
      self.brsc.reset()
      self.brsc_result = None
    self.tja_result = self.tja.update(v_ego, sm['radarState'].leadOne)
    tja_result = self.tja_result
    v_cruise_initialized = sm['carState'].vCruise != V_CRUISE_UNSET
    v_cruise_kph = float(sm['carState'].vCruise)
    # The driver's speed offset goes on the set speed, before V_CRUISE_MAX and every cap, so it can never lift one.
    self.driver_prefs.update(sm)
    if v_cruise_initialized and math.isfinite(v_cruise_kph):
      v_cruise_kph = self.driver_prefs.get_speed_with_offset(v_cruise_kph)
    v_cruise_kph = max(0.0, min(v_cruise_kph, V_CRUISE_MAX)) if math.isfinite(v_cruise_kph) else 0.0
    v_cruise = v_cruise_kph * CV.KPH_TO_MS

    long_control_off = sm['controlsState'].longControlState == LongCtrlState.off
    force_slow_decel = sm['controlsState'].forceDecel

    # Reset current state when not engaged, or user is controlling the speed
    reset_state = long_control_off if self.CP.openpilotLongitudinalControl else not sm['selfdriveState'].enabled
    # PCM cruise speed may be updated a few cycles later, check if initialized
    reset_state = reset_state or not v_cruise_initialized

    # No change cost when user is controlling the speed, or when standstill
    prev_accel_constraint = not (reset_state or sm['carState'].standstill)

    angle_offset = sm['liveParameters'].angleOffsetDeg
    steer_angle_without_offset = sm['carState'].steeringAngleDeg - (angle_offset if math.isfinite(angle_offset) else 0.0)
    if mode == 'acc':
      # Apply adaptive accel limit to the profile curve before clamping by speed_zones
      # so low-speed acceleration is not double-clamped at standstill.
      max_accel = get_max_accel(v_ego, v_cruise=v_cruise)
      # BRSC: cap positive accel while rough-road hold is active.
      if brsc_enabled and self.brsc_result is not None and self.brsc_result.active:
        accel_scale = min(max(self.brsc_result.accel_max, 0.0), 1.0)
        max_accel = max_accel * accel_scale
      accel_clip = [ACCEL_MIN, max_accel]
      accel_clip = limit_accel_in_turns(v_ego, steer_angle_without_offset, accel_clip, self.CP, self.VM)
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

    if force_slow_decel:
      v_cruise = 0.0

    # EOP: VTSC - Vision Turn Speed Control (0-250m range, with learned speeds)
    # Get GPS coordinates for learned speed lookup
    lat, lon = 0.0, 0.0
    if _sm_updated(sm, 'liveLocationKalman'):
      loc = sm['liveLocationKalman']
      if len(loc.positionGeodetic.value) >= 2:
        lat = loc.positionGeodetic.value[0]
        lon = loc.positionGeodetic.value[1]

    now = time.monotonic()
    if now - self._vtsc_flags_t >= 1.0:
      self._vtsc_flags_t = now
      self._vtsc_flags = (self._vtsc_params.get_bool('VTSCEnabled'), self._vtsc_params.get_bool('CurveSpeedLearnEnabled'))
    vtsc_enabled, curve_learn = self._vtsc_flags
    learned = None
    if curve_learn and lat != 0.0 and lon != 0.0:
      learned = lambda kappa: get_learned_speed(lat, lon, kappa, True, min_speed_kph=15.0)  # noqa: E731
    vtsc_result = self.vtsc.update(v_ego, sm['modelV2'], enabled=vtsc_enabled, learned_speed=learned)
    self.vtsc_v_target, self.vtsc_using_learned = vtsc_result.target_speed, vtsc_result.using_learned

    if self.vtsc_v_target is not None:
      v_cruise = min(v_cruise, self.vtsc_v_target)

    # Map / navigation / light / distraction / road-condition caps (shared with NGP10): MTSC with the MTSC -> VTSC handover, the
    # posted limit (MSLC map + NSLC navigation through SpeedLimitPolicy, offsets SLCOffset1..7), TLSC on our path, DDSC, RCSC.
    # When offline mapd is absent, PlpHorizonFallbackProxy feeds fresh BLE PLP locate.map_horizon into MapSpeed transparently.
    map_sm = self._plp_horizon_proxy.wrap(sm)
    self.map_speed_result = self.map_speed.update(map_sm, v_ego, v_cruise, self.vtsc_v_target, bool(self.output_should_stop), DT_MDL)
    if self.map_speed_result.cap is not None:
      v_cruise = min(v_cruise, self.map_speed_result.cap)
    self._announce_speed_limit_change()

    # EOP: SQSC - Surface Quality Speed Controller
    self.sqsc_v_target = self.sqsc.update(v_ego, sm)
    v_cruise = self._apply_speed_limit(v_cruise, self.sqsc_v_target)

    # BRSC: reduce cruise speed while rough-road hold is active, on top of whatever
    # VTSC/MTSC/SQSC/RCSC/TLSC already set v_cruise to. Gated on v_ego (matches VTSC's
    # MIN_VELOCITY) and floored so a long rough stretch can't crawl the car below a
    # safe minimum.
    self.brsc_v_target = None
    if (brsc_enabled and self.brsc_result is not None
        and self.brsc_result.active and v_ego > BRSC_MIN_V_EGO):
      self.brsc_v_target = max(v_cruise * self.brsc_result.speed_factor,
                                          BRSC_MIN_SPEED_MS)
    v_cruise = self._apply_speed_limit(v_cruise, self.brsc_v_target)

    # EOP: Adaptive Gap — adjust t_follow and jerk based on lead relative speed
    # Merged from FrogPilot. Only active when enabled via param (default off for safety).
    # Disabled in traffic mode — traffic personality uses its own tight-gap tables.
    self._adaptive_gap_t_follow = None
    self._adaptive_gap_jerk_factor = None
    personality = sm['selfdriveState'].personality
    if self._adaptive_gap_enabled and personality != log.LongitudinalPersonality.traffic:
      lead_one = sm['radarState'].leadOne
      if lead_one.status:
        d_rel = lead_one.dRel
        v_lead = lead_one.vLead
        t_follow_base = get_T_FOLLOW(personality)
        jerk_base = get_jerk_factor(personality)
        self._adaptive_gap_t_follow, self._adaptive_gap_jerk_factor = adaptive_follow_gap(
          v_ego, d_rel, v_lead, t_follow_base, jerk_base, STOP_DISTANCE, COMFORT_BRAKE)

    # EOP: LHLC - Long Horizon Lateral Controller (500m trajectory from pathd)
    self.lhlc_v_target = None
    self.lhlc_active = False

    if _sm_valid(sm, 'enhancedTrajectory') and _sm_alive(sm, 'enhancedTrajectory'):
      et = sm['enhancedTrajectory']
      if et.lhlcActive and len(et.lhlcSpeeds) > 0:
        # Find waypoint closest to lookahead distance
        LHLC_LOOKAHEAD_M = 200.0  # Plan for curves 200m ahead
        LHLC_WAYPOINT_SPACING_M = 10.0
        target_idx = int(LHLC_LOOKAHEAD_M / LHLC_WAYPOINT_SPACING_M)
        target_idx = min(target_idx, len(et.lhlcSpeeds) - 1)

        target_speed = et.lhlcSpeeds[target_idx]
        confidences = et.lhlcConfidences if len(et.lhlcConfidences) == len(et.lhlcSpeeds) else [0.5] * len(et.lhlcSpeeds)
        confidence = confidences[target_idx]

        if confidence > 0.6:
          self.lhlc_v_target = target_speed
          self.lhlc_active = True
          v_cruise = self._apply_speed_limit(v_cruise, target_speed)

    # Apply adaptive-gap adjusted jerk factor to MPC weights
    jerk_override = self._adaptive_gap_jerk_factor if self._adaptive_gap_jerk_factor is not None else None
    self.mpc.set_weights(prev_accel_constraint, personality=sm['selfdriveState'].personality, jerk_factor=jerk_override)
    self.mpc.set_cur_state(self.v_desired_filter.x, self.a_desired)
    t_follow_override = self._adaptive_gap_t_follow if self._adaptive_gap_t_follow is not None else None

    # EOP: Lane Change Lead Handoff — pure camera adjacent lead tracking
    # If laneChangeStarting, replace radarState.leadOne with the lead in the target lane
    radar_state_for_mpc = sm['radarState']
    if _sm_valid(sm, 'modelV2'):
      model_meta = sm['modelV2'].meta
      radar_state_for_mpc = self.lc_handoff.update(
        model_v2=sm['modelV2'],
        radar_state=sm['radarState'],
        lc_state=model_meta.laneChangeState,
        lc_dir=model_meta.laneChangeDirection,
        v_ego=sm['carState'].vEgo,
        now=time.monotonic(),
      )

    tlsc_dist = self.map_speed_result.tlsc_distance if self.map_speed_result is not None else None
    if tlsc_dist is not None:
      radar_state_for_mpc = _with_virtual_stop_lead(radar_state_for_mpc, tlsc_dist, v_ego)

    v_cruise = monitoring_speed_target(v_cruise, force_slow_decel)
    self.mpc.update(radar_state_for_mpc, v_cruise, x, v, a, j, personality=sm['selfdriveState'].personality, t_follow_override=t_follow_override)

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
                                                                        action_t=action_t, vEgoStopping=self.CP.deprecated.vEgoStopping)
    output_a_target_e2e = sm['modelV2'].action.desiredAcceleration
    output_should_stop_e2e = sm['modelV2'].action.shouldStop
    if mode == 'acc' or reset_state:
      self.accel_boost.reset()
      self.curve_speed.reset()
    else:
      curve_offset = self.curve_speed.update(sm['modelV2'], sm['liveParameters'].roll)
      output_a_target_e2e = self.accel_boost.update(sm, output_a_target_e2e + curve_offset, curve_offset)

    if mode == 'acc':
      output_a_target = output_a_target_mpc
      self.output_should_stop = output_should_stop_mpc
    else:
      output_a_target = min(output_a_target_mpc, output_a_target_e2e) if math.isfinite(output_a_target_e2e) else output_a_target_mpc
      self.output_should_stop = output_should_stop_e2e or output_should_stop_mpc

    # EOP: DLON force stop override — forces full stop at traffic lights/signs
    if self.dlon_force_stop:
      self.output_should_stop = True

    # Hold standstill cleanly inside the TLSC red-light stop zone so the car cannot creep past the stop line
    if tlsc_dist is not None and tlsc_dist <= TLSC_STOP_BUFFER + 3.0 and v_ego < 1.5 and not sm['carState'].gasPressed:
      self.output_should_stop = True
      output_a_target = min(output_a_target, -1.0)

    for idx in range(2):
      accel_clip[idx] = np.clip(accel_clip[idx], self.prev_accel_clip[idx] - 0.05, self.prev_accel_clip[idx] + 0.05)
    # Limit only rising positive acceleration. Planner-requested braking and
    # brake-release transitions toward 0.0 remain immediately responsive.
    if tja_result.active:
      output_a_target = min(output_a_target, longitudinal_accel_max(v_ego) * tja_result.accel_scale)
    if brsc_enabled and self.brsc_result is not None and self.brsc_result.active:
      accel_scale = min(max(self.brsc_result.accel_max, 0.0), 1.0)
      output_a_target = min(output_a_target, longitudinal_accel_max(v_ego) * accel_scale)
    if not reset_state and output_a_target > 0.0:
      output_a_target = min(output_a_target,
                            max(self.output_a_target, 0.0) + longitudinal_jerk_up(v_ego) * tja_result.jerk_scale * self.dt)
    rule_a_target = apply_accel(self.rule_consumer, sm, float(output_a_target), self.dt)
    # The rule channel sees objects and lanes only: it may add braking to a driver-monitoring slowdown or a red-light
    # stop, never release it
    if force_slow_decel or self.dlon_force_stop or tlsc_dist is not None:
      rule_a_target = min(rule_a_target, output_a_target)
    output_a_target = rule_a_target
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
    longitudinalPlan.dlonModeKind = self.dlon_result['mode'].lower()  # enum names are the lower-cased mode strings
    longitudinalPlan.tjaActive = bool(self.tja_result.active)
    longitudinalPlan.tjaCutIn = bool(self.tja_result.cut_in)
    longitudinalPlan.tjaDesiredGap = float(self.tja_result.desired_gap)

    # EOP: DLON debug info
    longitudinalPlan.dlonMode = self.dlon_result['mode']
    longitudinalPlan.dlonE2EEnabled = self.dlon_e2e_enabled
    longitudinalPlan.dlonForceStop = self.dlon_force_stop

    # EOP: VTSC/MTSC/MSLC/NSLC debug info (MTSC, MSLC, NSLC from the shared MapSpeed)
    ms = self.map_speed_result
    longitudinalPlan.vtscActive = self.vtsc_v_target is not None
    if self.vtsc_v_target is not None:
      longitudinalPlan.vtscSpeed = float(self.vtsc_v_target)
    longitudinalPlan.vtscUsingLearned = self.vtsc_using_learned
    if ms is not None:
      longitudinalPlan.mtscActive = ms.mtsc is not None
      if ms.mtsc is not None:
        longitudinalPlan.mtscSpeed = float(ms.mtsc)
      longitudinalPlan.mtscUsingLearned = ms.mtsc_using_learned
      if math.isfinite(ms.mtsc_distance):
        longitudinalPlan.mtscDistance = float(ms.mtsc_distance)
      longitudinalPlan.mslcActive = ms.mslc is not None
      if ms.mslc is not None:
        longitudinalPlan.mslcSpeed = float(ms.mslc)
      longitudinalPlan.nslcActive = ms.nslc is not None
      if ms.nslc is not None:
        longitudinalPlan.nslcSpeed = float(ms.nslc)

    # EOP: SQSC debug info
    sqsc_state = self.sqsc.get_state()
    longitudinalPlan.sqscActive = sqsc_state['active']
    longitudinalPlan.sqscProfile = sqsc_state['profile']
    if self.sqsc_v_target is not None:
      longitudinalPlan.sqscSpeed = float(self.sqsc_v_target)

    # RCSC debug info (cereal fields keep their rcd* names)
    rcsc = ms.sources.get('rcsc') if ms is not None else None
    longitudinalPlan.rcdActive = rcsc is not None
    if rcsc is not None:
      longitudinalPlan.rcdSpeed = float(rcsc)

    # BRSC debug info
    if self.brsc_result is not None:
      longitudinalPlan.brscActive = self.brsc_result.active
      longitudinalPlan.brscRoughness = float(self.brsc_result.roughness_rms)
    if self.brsc_v_target is not None:
      longitudinalPlan.brscSpeed = float(self.brsc_v_target)

    # EOP: LHLC (Long Horizon Lateral Controller)
    longitudinalPlan.lhlcActive = self.lhlc_active
    if self.lhlc_v_target is not None:
      longitudinalPlan.lhlcTargetSpeed = float(self.lhlc_v_target)
    # Publish target curvature from enhancedTrajectory if available
    if _sm_valid(sm, 'enhancedTrajectory') and _sm_alive(sm, 'enhancedTrajectory'):
      et = sm['enhancedTrajectory']
      if et.lhlcActive and len(et.lhlcCurvatures) > 0:
        target_idx = int(200.0 / 10.0)
        target_idx = min(target_idx, len(et.lhlcCurvatures) - 1)
        longitudinalPlan.lhlcTargetCurvature = float(et.lhlcCurvatures[target_idx])

    pm.send('longitudinalPlan', plan_send)

    # EOP: Speed Limit State (Topic 05): the posted limit the shared SpeedLimitPolicy chose (offsets included)
    if self.map_speed_result is not None:
      limit = self.map_speed_result.limit
      sl_send = messaging.new_message('speedLimitState')
      sl = sl_send.speedLimitState
      sl.active = limit is not None
      if limit is not None:
        sl.source = int(limit.source)
        sl.limitMps = float(limit.limit_mps)
        if limit.distance_to_change_m is not None and math.isfinite(limit.distance_to_change_m):
          sl.distanceToChangeM = float(limit.distance_to_change_m)
      pm.send('speedLimitState', sl_send)

    # EOP: Map-based speed limit pre-announcement TTS
    if self._sl_tts_text is not None:
      tts_msg = messaging.new_message('ttsRequest')
      tts_msg.ttsRequest.text = self._sl_tts_text
      tts_msg.ttsRequest.priority = 1
      tts_msg.ttsRequest.interrupt = False
      pm.send('ttsRequest', tts_msg)
      self._sl_tts_text = None
