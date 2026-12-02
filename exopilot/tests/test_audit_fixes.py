"""Direct per-fix regression tests for the full-lineage Scrutinize audit on dev/NGP10.

Every test directly exercises a specific safety, runtime, protocol, or UI fix made
across cereal, controls/policies, gridd, monod, locationd, tripd, BigModel, PLP v5,
footprint, and GPU compute. Portable modules live on NGP10 and flow byte-identical
into EOP10, 01M, and 02M.
"""
from __future__ import annotations

import json
import math
import threading
import time
from pathlib import Path
from types import SimpleNamespace as NS

import numpy as np
import pytest

from cereal import log
from openpilot.common.realtime import DT_DMON, DT_MDL
from openpilot.selfdrive.controls.lib.longitudinal_planner import FeatureFlags, LongitudinalPlanner

from exopilot.selfdrive.controls.lib.alcc import ALCC, ALCCInput, ALCCState
from exopilot.selfdrive.controls.lib.arbiter import MAX_OFFSET_M, Proposal, arbitrate
from exopilot.selfdrive.controls.lib.cat import CAT, SteerRatioFilter
from exopilot.selfdrive.controls.lib.curve_speed import blend_mtsc_vtsc
from exopilot.selfdrive.controls.lib.cutin_adapter import cutin_objects
from exopilot.selfdrive.controls.lib.cutin_speed import PlannedPath
from exopilot.selfdrive.controls.lib.ddsc import DDSC
from exopilot.selfdrive.controls.lib.detect import Letterbox, decode
from exopilot.selfdrive.controls.lib.dlon import DLON, DLONMode, DriveMode
from exopilot.selfdrive.controls.lib.dpp import DISAGREE_STRIKE_S, DPP, Situation
from exopilot.selfdrive.controls.lib.drive_mode import DriveModeApplier
from exopilot.selfdrive.controls.lib.lane_gap import evaluate_gap, validate_lane_width
from exopilot.selfdrive.controls.lib.lc_lead_handoff import LaneChangeDirection, LaneChangeState, LeadHandoff
from exopilot.selfdrive.controls.lib.lon_nudge import LonNudge
from exopilot.selfdrive.controls.lib.map_speed import MapSpeed
from exopilot.selfdrive.controls.lib.mslc import MSLC
from exopilot.selfdrive.controls.lib.nslc import NSLC
from exopilot.selfdrive.controls.lib.path_selector import PObj, PathSelector
from exopilot.selfdrive.controls.lib.policy_arbiter import Mode, PolicyArbiter
from exopilot.selfdrive.controls.lib.predict import predict
from exopilot.selfdrive.controls.lib.red import vision_edges
from exopilot.selfdrive.controls.lib.road_edge import evaluate_road_edges
from exopilot.selfdrive.controls.lib.rule_channel import RuleChannel
from exopilot.selfdrive.controls.lib.rule_planner import A_BRAKE_LIMIT, RuleCmd, RulePlanner
from exopilot.selfdrive.controls.lib.speed_reduction import compute_speed_reduction
from exopilot.selfdrive.gridd.fusion_tracks import CameraTrackAnnotator
from exopilot.selfdrive.gridd.gridd import Gridd
from exopilot.selfdrive.locationd.map_horizon import BadHorizon, MapHorizon
from exopilot.selfdrive.modeld.bigmodel.ffs import FfsListener
from exopilot.selfdrive.modeld.bigmodel.gadget import BULK, GadgetOwner
from exopilot.selfdrive.modeld.bigmodel.gate import BigModelGate
from exopilot.selfdrive.modeld.bigmodel.hook import BigModelFacade
from exopilot.selfdrive.modeld.bigmodel.joining import Joining
from exopilot.system.plp import frame as plp_frame
from exopilot.system.plp.ble_stream import MAX_QUEUE_FRAMES, BleStream
from exopilot.system.plp.hello import Hello
from exopilot.system.plp.locate import LocateSink
from exopilot.system.plp.session import PlpSession
from exopilot.tools import footprint


class _DictParams:
  def __init__(self, initial=None):
    self._store = dict(initial or {})
    self.nonblocking_calls = 0

  def get(self, key, return_default=False):
    return self._store.get(key)

  def get_bool(self, key):
    return bool(self._store.get(key, False))

  def put(self, key, val):
    self._store[key] = val

  def put_bool(self, key, val):
    self._store[key] = bool(val)

  def put_nonblocking(self, key, val):
    self.nonblocking_calls += 1
    self._store[key] = val

  def put_bool_nonblocking(self, key, val):
    self.nonblocking_calls += 1
    self._store[key] = bool(val)

  def remove(self, key):
    self._store.pop(key, None)


class _SM(dict):
  def __init__(self, data, *, valid=None, alive=None, updated=None):
    super().__init__(data)
    self.valid = dict.fromkeys(data, True) if valid is None else dict(valid)
    self.alive = dict.fromkeys(data, True) if alive is None else dict(alive)
    self.updated = dict.fromkeys(data, True) if updated is None else dict(updated)


def test_cereal_schema_restored_and_dead_mapdata_removed():
  import cereal.services as services
  assert 'mapData' not in services.SERVICE_LIST
  rs = log.RadarState.new_message()
  rs.radarErrorsDEPRECATED = ['canError']
  assert list(rs.radarErrorsDEPRECATED) == ['canError']
  evt = log.Event.new_message()
  assert not hasattr(evt, 'mapData') or 'removedService154DEPRECATED' in evt.schema.union_fields


def test_driver_activityd_uses_dmon_frequency_not_carstate_poll():
  src = Path(__file__).resolve().parents[1].joinpath('selfdrive/monitoring/driver_activityd.py').read_text()
  assert "frequency=1.0 / DT_DMON" in src
  assert "poll='carState'" not in src
  assert DT_DMON == pytest.approx(0.05)


def test_cutin_adapter_prefers_gridd_tracked_stereo_objects():
  so = NS(objects=[
    NS(trackId=7, dRel=18.0, yRel=2.2, vRel=-5.0, vyRel=-1.4, prob=0.9, className='car', obstacleType='vehicle'),
    NS(trackId=0, dRel=30.0, yRel=0.0, vRel=0.0, vyRel=0.0, prob=0.95, className='traffic light', obstacleType='trafficLight'),
  ])
  md = NS(detections=[NS(trackId=0, x=18.0, y=2.2, vx=0.0, vy=0.0, sigmaX=1.0, confidence=0.9, className='car')])
  sm = _SM({'stereoObjects': so, 'monoDetections': md})
  objs, fresh = cutin_objects(sm)
  assert fresh and len(objs) == 1
  assert objs[0].track_id == 7 and objs[0].vx == -5.0 and objs[0].vy == -1.4


def test_alcc_soft_disable_expiry_requires_rearm():
  alcc = ALCC()
  assert alcc.update(ALCCInput(feature_enabled=True, engage_request=True)).state is ALCCState.ENABLED
  # Expire soft_disable while engage_request stays level-held True
  alcc.update(ALCCInput(feature_enabled=True, engage_request=True, soft_disable=True, dt=3.5))
  assert alcc.state is ALCCState.DISABLED
  # Next tick with level-held engage_request must NOT silently re-latch
  res = alcc.update(ALCCInput(feature_enabled=True, engage_request=True, soft_disable=False))
  assert res.state is ALCCState.DISABLED and not res.latched
  # Explicit engage_button re-arms
  assert alcc.update(ALCCInput(feature_enabled=True, engage_request=True, engage_button=True)).state is ALCCState.ENABLED


def test_arbiter_sanitizes_nan_room_and_negative_speed_cap():
  out = arbitrate([Proposal('soc', 5.0, -3.0), Proposal('bad', 0.0, float('nan'))], float('nan'), float('nan'))
  assert out.offset_m == 0.0
  assert out.speed_cap == 0.0
  assert 'bad' not in out.sources
  assert arbitrate([Proposal('soc', 5.0)], 2.0, 2.0).offset_m == pytest.approx(MAX_OFFSET_M)


def test_cat_caps_valid_samples_guards_nan_and_resets_when_disabled():
  flt = SteerRatioFilter(base_steer_ratio=15.0)
  for i in range(200):
    flt.step(now=float(i) * 0.05, gated=True, steer_ratio=16.0, stiffness=1.05, angle_offset_deg=0.2)
  assert flt.valid_samples <= CAT.PERSIST_MIN_SAMP
  st_nan = flt.step(now=10.5, gated=True, steer_ratio=float('nan'), stiffness=1.0, angle_offset_deg=0.0)
  assert math.isfinite(st_nan.steer_ratio) and st_nan.note == 'gated'

  p = _DictParams({'CATEnabled': True})
  cat = CAT(NS(steerRatio=15.0, carFingerprint='GENERIC'), params=p)
  cat.core.status = st_nan
  cat.cat_enabled = False
  cat.last_param_t = time.monotonic()
  st_off = cat.update(_SM({'carState': NS(), 'liveParameters': NS()}))
  assert not st_off.adaptive and st_off.note == 'disabled'


def test_curve_speed_handover_and_stateful_blend():
  tgt, _ = blend_mtsc_vtsc(10.0, 18.0, 120.0, 25.0, True, 0.05)
  assert tgt == 18.0

  now = [0.0]
  params = _DictParams({'MTSCEnabled': True})
  ms = MapSpeed(params.get_bool, params.get, clock=lambda: now[0])
  ms._mtsc = (12.0, 220.0)
  ms._mtsc_t = 0.0
  sm = _SM({'carState': NS(gasPressed=False, standstill=False)})
  ms.update(sm, 25.0, 25.0, 18.0, False, DT_MDL)
  ms._mtsc = (12.0, 180.0)
  ms._prev_curve = 25.0
  targets = []
  for _ in range(15):
    now[0] += DT_MDL
    r = ms.update(sm, 25.0, 25.0, 18.0, False, DT_MDL)
    targets.append(r.sources['mtsc'])
  assert targets[-1] < targets[0] - 0.5


def test_ddsc_clears_standstill_latch_on_recovery():
  ddsc = DDSC()
  assert ddsc.update(NS(safeSpeedLimitMps=16.67, unconsciousActive=True),
                     NS(gasPressed=False, vEgo=0.0, standstill=True)) == 0.0
  assert ddsc.standstill_latched
  assert ddsc.update(NS(safeSpeedLimitMps=0.0, unconsciousActive=False),
                     NS(gasPressed=False, vEgo=20.0, standstill=False)) is None
  assert not ddsc.standstill_latched
  cap = ddsc.update(NS(safeSpeedLimitMps=16.67, unconsciousActive=False),
                    NS(gasPressed=False, vEgo=20.0, standstill=False))
  assert cap is not None and cap > 10.0


def test_detect_handles_exactly_six_nms_fused_rows_sorted_by_score():
  lb = Letterbox.fit(640, 480, 640)
  arr = np.array([
    [10, 10, 50, 50, 0.45, 2],
    [20, 20, 60, 60, 0.92, 2],
    [30, 30, 70, 70, 0.70, 2],
    [40, 40, 80, 80, 0.55, 2],
    [50, 50, 90, 90, 0.85, 2],
    [60, 60, 100, 100, 0.60, 2],
  ], dtype=np.float32)
  boxes = decode(arr, lb, 640, 480, max_det=3)
  assert len(boxes) == 3
  assert [round(b.conf, 2) for b in boxes] == [0.92, 0.85, 0.70]


def test_dlon_fcw_bypasses_enter_debounce_and_rejects_zero_nav_dist(monkeypatch):
  import exopilot.selfdrive.controls.lib.dlon as dlon_mod
  t = [100.0]
  monkeypatch.setattr(dlon_mod.time, 'monotonic', lambda: t[0])
  dlon = DLON(get_bool=lambda _: True, get=lambda k: 2 if k == 'DlonMode' else None)
  dlon.mode = DLONMode.AUTO
  nav_sm = _SM({'navInstruction': NS(maneuverDistance=0.0)})
  assert dlon.detect_nav_trigger(nav_sm) is False

  # Feed MPC FCW for 3 frames (< 0.5s enter debounce): emergency must switch immediately to E2E
  cs = NS(vEgo=20.0, gasPressed=False, leftBlinker=False, rightBlinker=False)
  mdl = NS(action=NS(shouldStop=False), orientationRate=NS(z=[0.0] * 33))
  rs = NS(leadOne=NS(status=True, dRel=12.0, vLead=10.0, vRel=-10.0))
  sm = _SM({'carState': cs, 'modelV2': mdl, 'radarState': rs, 'controlsState': NS(dlatUseLaneless=False),
            'navInstruction': NS(maneuverDistance=0.0, speedLimit=0.0), 'mapdOut': NS(speedLimit=0.0)})
  for _ in range(5):
    t[0] += DT_MDL
    res = dlon.update(sm, mpc_crash_cnt=3)
  assert res['e2e_enabled'] is True and res['internal_mode'] == DriveMode.E2E.value


def test_dpp_sustained_disagreement_escalates_to_off():
  dpp = DPP()
  s = Situation(20.0, True, True, 0.9, 0.001, None, False, False, False, disagree=True)
  dec = None
  for _ in range(int(DISAGREE_STRIKE_S / 0.1) + 2):
    dec = dpp.update(s, Mode.PRIMARY_BOTH, 0.1)
  assert dec is not None and dec.mode is Mode.OFF


def test_drive_mode_applier_uses_nonblocking_puts():
  p = _DictParams({'DriveMode': 'sport'})
  applier = DriveModeApplier(p)
  assert applier.update(now=2.0) is True
  assert p.nonblocking_calls == 3


def test_lane_gap_blocks_close_slow_closing_vehicle_and_curved_width():
  mdl_close = NS(leadsV3=[NS(prob=0.9, x=[5.5], y=[-2.5], v=[19.5])])
  safe, _ = evaluate_gap(mdl_close, 'left', v_ego=20.0)
  assert safe is False

  def line(y):
    return NS(x=[5.0, 10.0, 20.0, 30.0, 40.0], y=[y] * 5)
  curved = NS(laneLines=[line(-2.5), line(1.0), line(4.6), line(8.2)], roadEdges=[line(-4.0), line(10.0)])
  assert validate_lane_width(curved, 'left', 2.5)


def test_lc_lead_handoff_updates_during_finishing_and_hands_back_to_radar():
  lh = LeadHandoff()
  mdl1 = NS(leadsV3=[NS(prob=0.9, x=[31.52], y=[-3.0], v=[15.0], a=[0.0])])
  mdl2 = NS(leadsV3=[NS(prob=0.9, x=[21.52], y=[-3.0], v=[12.0], a=[-1.0])])
  rs_empty = NS(leadOne=NS(status=False, dRel=0.0, yRel=0.0, vRel=0.0, vLead=0.0))
  rs_real = NS(leadOne=NS(status=True, dRel=19.0, yRel=0.1, vRel=-8.0, vLead=12.0))

  w1 = lh.update(True, mdl1, rs_empty, LaneChangeState.laneChangeStarting, LaneChangeDirection.left, 20.0, 1.0)
  assert w1.leadOne.status and w1.leadOne.dRel == pytest.approx(30.0, abs=0.2)
  w2 = lh.update(True, mdl2, rs_empty, LaneChangeState.laneChangeFinishing, LaneChangeDirection.left, 20.0, 1.1)
  assert w2.leadOne.dRel < w1.leadOne.dRel
  w3 = lh.update(True, mdl2, rs_real, LaneChangeState.laneChangeFinishing, LaneChangeDirection.left, 20.0, 1.2)
  assert w3 is rs_real


def test_lon_nudge_uses_vz_not_vx_for_tracked_clusters():
  ln = LonNudge()
  ln.enabled = True
  trk = NS(z=15.0, x=0.2, vx=0.0, vz=-8.0)
  assert ln._lead_delta([trk], v_ego=20.0) < 0.0


def test_mslc_override_and_nslc_confirmation_clear():
  mslc = MSLC(enabled=True, confirm_lower=True)
  mslc.update(25.0, 0.0, 0.0, 20.0, False, 1.0)
  tgt, st = mslc.update(25.0, 0.0, 0.0, 20.0, True, 2.0)
  assert tgt is None and st == MSLC.STATE_OVERRIDDEN
  mslc.update(0.0, 0.0, 0.0, 20.0, False, 15.0)
  assert mslc._confirmation._confirmed_limit_ms is None

  nslc = NSLC(confirm_lower=True)
  assert nslc.update(25.0, False, 1.0) == pytest.approx(25.0)
  assert nslc.update(0.0, False, 2.0) is None
  assert nslc.update(15.0, False, 3.0) == pytest.approx(15.0)


def test_path_selector_curve_adjacent_car_does_not_false_collide():
  xs = [float(i * 5) for i in range(17)]
  ys = [0.004 * x * x for x in xs]
  path = PlannedPath(xs, ys)
  # Adjacent car 3.5 m left of the curved path at x=20 m, matching ego speed
  obj = PObj(1, 'car', 20.0, path.y_at(20.0) + 3.5, 0.0, 0.0, 0.95)
  sel = PathSelector().update(20.0, [obj], path, 0.5, 0.5, enabled=True, fresh=True)
  assert sel.reason == 'clear' and sel.offset_m == 0.0 and sel.speed_factor == 1.0


def test_policy_arbiter_clamps_disagree_hold_brake_and_predict_ignores_behind():
  pa = PolicyArbiter()
  bad_rule = RuleCmd(True, 0.05, -25.0, 0.0, 0.0, None, None, 'corrupt')
  b = None
  for _ in range(30):
    b = pa.update(Mode.PRIMARY_BOTH, 0.0, 0.0, bad_rule, True, False, 0.05)
  assert b is not None and b.accel >= A_BRAKE_LIMIT

  preds = predict([NS(track_id=1, x=0.0, z=-5.0, vx=0.0, vz=5.0)], v_ego=20.0)
  assert preds[0].threat_level == 0


def test_red_rejects_nan_std_and_road_edge_blocks_both_sides():
  mdl = NS(roadEdgeStds=[float('nan'), 0.1], roadEdges=[NS(x=[0, 10], y=[-2, -2]), NS(x=[0, 10], y=[2, 2])])
  edges = vision_edges(mdl)
  assert len(edges) == 1 and edges[0].side == 'right'

  re_both = evaluate_road_edges([0.1, 0.1], [0.05, 0.9, 0.9, 0.10])
  assert re_both.left_blocked and re_both.right_blocked
  re_nan = evaluate_road_edges([float('nan'), 0.1], [0.05, 0.9, 0.9, 0.05])
  assert not re_nan.left_blocked and re_nan.right_blocked


def test_rule_channel_and_rule_planner_curve_cutin_and_fresh_guard():
  xs = [float(i * 5) for i in range(13)]
  ys = [0.006 * x * x for x in xs]
  lane = PlannedPath(xs, ys)
  # Car at x=20 m, 2.2 m left of the curved lane, moving right at -1.2 m/s into the lane
  car = PObj(1, 'car', 20.0, lane.y_at(20.0) + 2.2, -4.0, -1.2, 0.95)
  rp = RulePlanner()
  cmd_stale = rp.plan(20.0, 25.0, lane, 0.5, 0.5, [car], fresh=False)
  assert cmd_stale.lead_id is None
  cmd_fresh = rp.plan(20.0, 25.0, lane, 0.5, 0.5, [car], fresh=True)
  assert cmd_fresh.lead_id == 1

  # NaN object velocity must not leak NaN accel
  nan_car = PObj(2, 'car', 15.0, lane.y_at(15.0), float('nan'), 0.0, 0.95)
  cmd_nan = rp.plan(20.0, 25.0, lane, 0.5, 0.5, [nan_car], fresh=True)
  assert cmd_nan.valid and math.isfinite(cmd_nan.accel)

  # RuleChannel also passes car-frame o.y without double-subtracting path
  ll = [NS(x=xs, y=[-y - 3.6 for y in ys]), NS(x=xs, y=[-y - 1.8 for y in ys]),
        NS(x=xs, y=[-y + 1.8 for y in ys]), NS(x=xs, y=[-y + 3.6 for y in ys])]
  mdl = NS(laneLines=ll, laneLineProbs=[0.9, 0.95, 0.95, 0.9],
           action=NS(desiredCurvature=0.012, desiredAcceleration=0.0))
  out = RuleChannel().step(20.0, 25.0, mdl, [car], [], (0.5, 0.5), True, False, int(Mode.PRIMARY_BOTH), 0.1)
  assert out.case == 'cut_in'


def test_speed_reduction_checks_future_trajectory_and_max_depth_guard():
  trk = NS(trackId=1, prob=0.9, dRel=15.0, yRel=3.0, vRel=-5.0)
  pred = NS(trackId=1, t=[0.0, 0.5, 1.0], y=[3.0, 2.2, 0.5], v=[-5.0, -6.0, -8.0], x=[15.0, 12.0, 8.0])
  red = compute_speed_reduction([trk], [pred], ego_velocity=20.0, max_depth_m=50.0, legacy_scale_bug=False)
  assert math.isfinite(red) and red < 0.0
  assert math.isinf(compute_speed_reduction([trk], [pred], ego_velocity=20.0, max_depth_m=0.0, legacy_scale_bug=False))


def test_gridd_one_to_one_track_matching_and_stale_expiry():
  t = [0.0]
  ann = CameraTrackAnnotator(clock=lambda: t[0])
  for _ in range(5):
    t[0] += 0.1
    objs = [
      {'dRel': 20.0, 'yRel': 0.0, 'obstacleType': 'car', 'source': 'road', 'vRel': 0.0, 'trackId': 0},
      {'dRel': 20.8, 'yRel': 0.3, 'obstacleType': 'car', 'source': 'road', 'vRel': 0.0, 'trackId': 0},
    ]
    ann.annotate(objs)
  ids = [o['trackId'] for o in objs if o['trackId']]
  assert len(ids) == len(set(ids))

  g = Gridd(clock=lambda: t[0])
  t[0] += 2.0
  sm_dead = _SM({'monoDetections': NS(detections=[])}, valid={'monoDetections': False},
                alive={'monoDetections': False}, updated={'monoDetections': False})
  assert g.tick(sm_dead, NS(send=lambda *a: None)) is False


def test_map_horizon_rejects_nonfinite_or_nonpositive_ttl():
  bad = json.dumps({'horizon_id': 1, 'route_id': 'r', 'start_s': 0.0, 'length_m': 300.0,
                    'ttl_s': 0.0, 'polyline': [[13.75, 100.5], [13.7527, 100.5]]})
  with pytest.raises(BadHorizon):
    MapHorizon.parse(bad, 0.0)


def test_bigmodel_gate_no_soft_disable_on_small_model_and_facade_give_up():
  gate = BigModelGate()
  # Engaged on small model (never active=True): failed phone load must NOT emit bigModelFailed (ET.SOFT_DISABLE)
  evs = gate.events(lambda k: False if 'Active' in k else False, enabled=True, now=1.0)
  assert 'bigModelFailed' not in evs

  closed = []
  joining = NS(big_model_state='off', is_big=False, handovers=0, close=lambda: closed.append('join'))
  facade = BigModelFacade(joining, NS(), _DictParams(), lambda *a: None,
                          on_give_up=lambda: closed.append('listener'), in_control=lambda: True)
  assert facade._expecting(1.0) is False
  facade._give_up()
  assert closed == ['join', 'listener']

  # FfsListener resets _taken_session when endpoint closes
  ep_closed = []
  fake_ep = NS(close=lambda: ep_closed.append(True), read=lambda n, t: b'', write=lambda b: None)
  fl = FfsListener(opener=lambda *a: fake_ep)
  sock = fl.take(0.1)
  assert sock is not None and fl._taken_session is True
  sock.close()
  assert fl._taken_session is False and ep_closed == [True]

  # GadgetOwner recovers from ep0 OSError instead of crashing
  released = []
  ctl = NS(events=lambda: (_ for _ in ()).throw(OSError('ep0 gone')),
           unbind=lambda: released.append('unbind'), close=lambda: released.append('close'))
  go = GadgetOwner(lambda: BULK, run=lambda *a: released.append(a) or True)
  go.kind = BULK
  go.control = ctl
  assert go.step() == 'working'
  assert not go.up and 'unbind' in released

  # Joining.close() sends best-effort LEAVE_STOPPED and closes retired + active links; client.leave() uses bounded timeout
  from exopilot.selfdrive.modeld.bigmodel.client import Client
  seen_timeouts = []
  fake_sock = NS(settimeout=lambda t: seen_timeouts.append(t), sendall=lambda b: None, close=lambda: None)
  cli = Client(sock=fake_sock)
  cli.leave('stopped')
  assert seen_timeouts and seen_timeouts[0] <= 0.05

  closed_retired = []
  closed_big = []
  j = Joining(NS(run=lambda *a: 's'), lambda: None, lambda *a: None, None,
              log=NS(warning=lambda *a: None, exception=lambda *a: None), start=False)
  j._retired = (NS(close=lambda: closed_retired.append(True)), 'dead')
  j._big = NS(client=NS(leave=lambda *a, **k: None, close=lambda: None), close=lambda: closed_big.append(True))
  j.close()
  assert closed_retired == [True] and closed_big == [True]


def test_tlsc_rejects_nan_distance_and_desire_helper_resets_lca_auto_timer():
  from exopilot.selfdrive.controls.lib.tlsc import TLSC
  from openpilot.selfdrive.controls.lib.desire_helper import DesireHelper, LaneChangeState

  tlsc = TLSC(enabled=True)
  assert tlsc.update_from(False, 15.0, [('red', 0.9, float('nan'))]) is None
  assert tlsc.update_from(False, 15.0, [('red', float('nan'), 30.0)]) is None
  assert tlsc.update_from(False, float('nan'), [('red', 0.9, 30.0)]) is None

  dh = DesireHelper()
  dh.lca_auto_sec = 2.0
  dh.lca_auto_timer = 1.9
  dh.lane_change_state = LaneChangeState.laneChangeStarting
  cs = NS(vEgo=20.0, steeringPressed=False, steeringTorque=0.0, leftBlinker=True, rightBlinker=False,
          leftBlindspot=False, rightBlindspot=False)
  dh.update(cs, lateral_active=True, lane_change_prob=0.5)
  assert dh.lca_auto_timer == 0.0


def test_plp_frame_channel_hello_ble_stream_and_nonreentrant_session():
  # Invalid channel >= 4 rejected by FrameDecoder
  bad_raw = plp_frame.Frame(kind=0, service=0, message=1, payload=b'{}', channel=7).encode()
  dec = plp_frame.FrameDecoder()
  assert dec.feed(bad_raw) == [] and dec.bad_header >= 1

  # Strict Hello.parse rejects null/non-dict services and non-positive max_payload
  with pytest.raises(ValueError):
    Hello.parse(b'{"version":[5,5],"services":null,"max_payload":256,"max_message":1024}')
  with pytest.raises(ValueError):
    Hello.parse(b'{"version":[5,5],"services":{},"max_payload":0,"max_message":1024}')

  # BleStream bounds queue and stops cleanly
  bs = BleStream(notify=lambda _: False, sleep=lambda _: None)
  for _ in range(MAX_QUEUE_FRAMES + 10):
    bs.send(b'frame')
  assert bs.dropped_frames == 10
  bs.stop()

  # LocateSink has lock
  sink = LocateSink()
  assert isinstance(sink._lock, type(threading.Lock()))

  # Synchronous re-entrant PlpSession loopback completes hello without deadlocking
  box = {}
  h = Hello(services=(('core', 1, 1),), max_payload=256, link='usb')
  box['dev'] = PlpSession(h, lambda b: box['ph'].feed(b), role='device')
  box['ph'] = PlpSession(h, lambda b: box['dev'].feed(b), role='phone')
  box['ph'].hello_request()
  assert box['ph'].agreed is not None and box['dev'].agreed is not None


def test_footprint_root_resolves_repo_root():
  assert (footprint.ROOT / 'selfdrive').is_dir()
  cur = footprint.measure()
  assert len(cur['modified']) > 0


def test_longitudinal_planner_negative_speed_offset_clamped_to_zero():
  from cereal import car
  import cereal.messaging as messaging
  from openpilot.selfdrive.controls.lib.longcontrol import LongCtrlState
  from openpilot.selfdrive.modeld.constants import ModelConstants

  CP = car.CarParams.new_message()
  CP.openpilotLongitudinalControl = True
  CP.longitudinalActuatorDelay = 0.15
  CP.vEgoStopping = 0.5
  CP.steerRatio = 15.0
  CP.wheelbase = 2.72

  planner = LongitudinalPlanner(CP, init_v=5.0, init_a=0.0, dt=DT_MDL)
  planner.speed_offset_kph = -50.0  # larger negative offset than cruise speed 10 km/h
  cs = messaging.new_message('carState').carState
  cs.vEgo = 5.0
  cs.vCruise = 10.0
  ctrl = messaging.new_message('controlsState').controlsState
  ctrl.longControlState = LongCtrlState.pid
  sd = messaging.new_message('selfdriveState').selfdriveState
  sd.enabled = True
  cc = messaging.new_message('carControl').carControl
  cc.orientationNED = [0.0, 0.0, 0.0]
  lp = messaging.new_message('liveParameters').liveParameters
  rs = messaging.new_message('radarState').radarState
  mdl = messaging.new_message('modelV2').modelV2
  n = ModelConstants.IDX_N
  mdl.position.x = [float(5.0 * t) for t in ModelConstants.T_IDXS]
  mdl.velocity.x = [5.0] * n
  mdl.acceleration.x = [0.0] * n
  mdl.orientationRate.z = [0.0] * n
  sm = _SM({'carState': cs, 'controlsState': ctrl, 'selfdriveState': sd, 'carControl': cc,
            'liveParameters': lp, 'radarState': rs, 'modelV2': mdl})
  planner.update(sm, feature_flags=FeatureFlags.VTSC)
  assert all(math.isfinite(v) and v >= -1e-6 for v in planner.v_desired_trajectory)
