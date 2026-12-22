"""The real controlsd.state_control: which way the lateral add-ons steer, and when ALCC gives the wheel back."""
import math
from types import SimpleNamespace as NS

import pytest

import cereal.messaging as messaging
from cereal import car, log
from opendbc.car.byd.values import CAR
from opendbc.car.car_helpers import interfaces
from openpilot.common.params import Params
from openpilot.selfdrive.controls.controlsd import Controls

ALCC_PARAMS = {"LatALCC": True, "ALCCBrakeMode": 0}


class _SM:
  def __init__(self, services):
    self.data = {s: getattr(messaging.new_message(s, 1) if s in ('pandaStates', 'onroadEvents') else messaging.new_message(s), s) for s in services}
    self.updated = dict.fromkeys(services, True)
    self.alive = dict.fromkeys(services, True)
    self.valid = dict.fromkeys(services, True)
    self.recv_time = dict.fromkeys(services, math.inf)
    self.data['onroadEvents'] = []

  def __getitem__(self, s):
    return self.data[s]


@pytest.fixture
def controls(monkeypatch):
  params = Params()
  CP = interfaces[CAR.BYD_ATTO_3].get_non_essential_params(CAR.BYD_ATTO_3)
  params.put("CarParams", CP.to_bytes())

  def make(**settings):
    for key, value in {"SOCControllerEnabled": False, "RedControllerEnabled": False, **ALCC_PARAMS, **settings}.items():
      params.put_bool(key, value) if isinstance(value, bool) else params.put(key, value)
    c = Controls()
    c.sm = sm = _SM(list(c.sm.services))
    cs = sm['carState']
    cs.vEgo, cs.gearShifter, cs.canValid = 25.0, car.CarState.GearShifter.drive, True
    cs.cruiseState.available = True
    sm['liveCalibration'].calStatus = log.LiveCalibrationData.Status.calibrated
    sm['liveParameters'].stiffnessFactor, sm['liveParameters'].steerRatio = 1.0, c.CP.steerRatio
    panda = sm['pandaStates'][0]
    config = c.CP.safetyConfigs[0]
    panda.safetyModel, panda.safetyParam, panda.controlsAllowed = config.safetyModel, config.safetyParam, True
    model = sm['modelV2']
    for line, y in zip(model.init('laneLines', 4), (-5.25, -1.75, 1.75, 5.25), strict=True):
      line.x, line.y = [float(i) for i in range(33)], [y] * 33
    model.laneLineProbs, model.laneLineStds = [0.95] * 4, [0.1] * 4
    return c, sm
  yield make
  for key in ("CarParams", "SOCControllerEnabled", "RedControllerEnabled", *ALCC_PARAMS):
    params.remove(key)


def _event(name, **kinds):
  return NS(name=name, **{'immediateDisable': False, 'softDisable': False, 'noEntry': False, 'userDisable': False, 'overrideLongitudinal': False, **kinds})


def _run(c, n=1):
  for _ in range(n):
    CC, _ = c.state_control()
  return CC


@pytest.mark.parametrize("side,sign", [("rightBlindspot", -1), ("leftBlindspot", 1)])
def test_soc_moves_the_command_away_from_the_neighbour(controls, side, sign):
  c, sm = controls(SOCControllerEnabled=True)
  setattr(sm['carState'], side, True)
  CC = _run(c, 400)
  assert CC.latActive and CC.actuators.curvature * sign > 1e-5  # curvature is right-positive


@pytest.mark.parametrize("right_edge,sign", [(True, -1), (False, 1)])
def test_red_moves_the_command_away_from_the_road_edge(controls, right_edge, sign):
  c, sm = controls(RedControllerEnabled=True)
  model = sm['modelV2']
  model.laneLineProbs, model.laneLineStds = [0.0] * 4, [1.0] * 4  # laneless
  model.position.x, model.position.y, model.position.yStd = [float(i) for i in range(33)], [0.0] * 33, [0.1] * 33
  for edge, y in zip(model.init('roadEdges', 2), (-4.5, 0.6) if right_edge else (-0.6, 4.5), strict=True):
    edge.x, edge.y = [float(i) for i in range(33)], [y] * 33
  model.roadEdgeStds = [0.1, 0.1]
  CC = _run(c, 400)
  assert c.dlat_use_laneless and CC.latActive and CC.actuators.curvature * sign > 1e-6


def test_maintain_keeps_steering_through_the_brake_events(controls):
  c, sm = controls()
  assert _run(c, 5).latActive
  sm['carState'].brakePressed = True
  sm.data['onroadEvents'] = [_event('pedalPressed', noEntry=True, userDisable=True)]
  assert _run(c, 5).latActive


def test_disengage_mode_is_not_undone_by_the_brake_events_or_a_fault(controls):
  for event in (_event('pedalPressed', noEntry=True, userDisable=True), _event('controlsMismatch', immediateDisable=True, noEntry=True)):
    c, sm = controls(ALCCBrakeMode=2)
    assert _run(c, 5).latActive
    sm['carState'].brakePressed = True
    sm.data['onroadEvents'] = [event]
    assert not _run(c, 5).latActive
    sm['carState'].brakePressed = False
    sm.data['onroadEvents'] = []
    assert not _run(c, 50).latActive


def test_soft_disable_event_ends_alcc_after_three_seconds_and_an_immediate_one_at_once(controls):
  c, sm = controls()
  assert _run(c, 5).latActive
  sm.data['onroadEvents'] = [_event('commIssue', softDisable=True)]
  assert _run(c, 290).latActive
  assert not _run(c, 15).latActive
  c, sm = controls()
  assert _run(c, 5).latActive
  sm.data['onroadEvents'] = [_event('controlsMismatch', immediateDisable=True)]
  assert not _run(c).latActive


def test_cruise_only_events_do_not_stop_alcc(controls):
  # Honda raises cruiseDisabled for as long as cruise is armed but not set
  c, sm = controls()
  sm.data['onroadEvents'] = [_event('cruiseDisabled', immediateDisable=True)]
  assert _run(c, 5).latActive


@pytest.mark.parametrize("field", ["steeringPressed", "steeringDisengage"])
def test_driver_at_the_wheel_takes_over_even_while_soft_disabling(controls, field):
  c, sm = controls()
  assert _run(c, 5).latActive
  sm.data['onroadEvents'] = [_event('commIssue', softDisable=True)]
  _run(c, 5)
  setattr(sm['carState'], field, True)
  assert not _run(c).latActive


def test_dead_model_stops_alcc(controls):
  c, sm = controls()
  assert _run(c, 5).latActive
  sm.alive['modelV2'] = False
  assert not _run(c).latActive


def test_non_finite_model_and_parameters_never_reach_the_actuators(controls):
  c, sm = controls()
  assert _run(c, 5).latActive
  sm['modelV2'].action.desiredCurvature = float('nan')
  sm['liveParameters'].roll = sm['liveParameters'].angleOffsetDeg = float('nan')
  _run(c, 5)
  sm['modelV2'].action.desiredCurvature = 0.002
  sm['liveParameters'].roll = sm['liveParameters'].angleOffsetDeg = 0.0
  CC = _run(c, 300)
  assert CC.actuators.curvature == pytest.approx(0.002, rel=0.05)  # recovers, no latched NaN
