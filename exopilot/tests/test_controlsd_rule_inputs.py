"""controlsd's boundary with the rule-based inputs, driven through the real Controls.state_control()."""
import time
from types import SimpleNamespace as NS

import pytest

from cereal import messaging
from exopilot.selfdrive.controls.lib.dlat import DLATSuggestion
from exopilot.selfdrive.controls.lib.red import RED
from openpilot.common.params import Params
from openpilot.common.pid import PIDController
from openpilot.selfdrive.controls.lib.side_units import SideUnits
from openpilot.system.socketd.vehicle.car.card import Car


class _Params:
  def get(self, key, *args, **kwargs):
    return None

  def get_bool(self, key, *args, **kwargs):
    return False


@pytest.fixture
def controls(tmp_path, monkeypatch):
  import openpilot.selfdrive.controls.lib.surface_quality_db as sq
  monkeypatch.setattr(sq.SurfaceQualityDB, 'DB_PATH', tmp_path / 'surface.db')
  car = Car.__new__(Car)
  car.params = _Params()
  Params().put("CarParams", Car._get_vehicle_params(car).to_bytes())
  from openpilot.selfdrive.controls.controlsd import Controls
  return Controls()


def feed(controls, **msgs):
  controls.sm.update_msgs(time.monotonic(), [m.as_reader() for m in msgs.values()])


def road_model(left, right):
  m = messaging.new_message('modelV2')
  m.valid = True
  edges = m.modelV2.init('roadEdges', 2)
  for edge, y in zip(edges, (left, right), strict=True):
    edge.x = [float(i) for i in range(33)]
    edge.y = [y] * 33                                  # modelV2: y right positive
  m.modelV2.roadEdgeStds = [0.1, 0.1]
  return m


@pytest.mark.parametrize('left, right, away', [(-5.0, 0.6, -1), (-0.6, 5.0, 1)])
def test_red_steers_away_from_a_close_road_edge(controls, left, right, away):
  """desiredCurvature is positive to the RIGHT: an edge on the right must make it negative, and the reverse."""
  controls.red = RED(lambda key: True)
  controls.dlat = NS(update_model=lambda *a, **k: NS(suggestion=DLATSuggestion.LANELESS, lane_confidence=0.0))
  cs = messaging.new_message('carState')
  cs.valid = True
  cs.carState.vEgo = 20.0
  sd = messaging.new_message('selfdriveState')
  sd.valid = sd.selfdriveState.enabled = sd.selfdriveState.active = True
  for _ in range(10):
    feed(controls, carState=cs, modelV2=road_model(left, right), selfdriveState=sd)
    controls.state_control()
  assert controls.desired_curvature * away > 1e-5


def test_a_dead_pathd_does_not_keep_braking(controls):
  """SubMaster.valid keeps the last message's flag forever: a critical alert must end when pathd stops publishing."""
  controls.CP = NS(**{k: getattr(controls.CP, k) for k in ('passive', 'minSteerSpeed', 'steerAtStandstill', 'safetyConfigs', 'alternativeExperience',
                                                           'steerControlType', 'lateralTuning')}, openpilotLongitudinalControl=True)
  controls.LoC.pid = PIDController(0.0, 0.0, k_f=1.0, rate=100)       # the CarParams of this port carry no longitudinal gains
  cs = messaging.new_message('carState')
  cs.valid = True
  cs.carState.vEgo = 20.0
  ss = messaging.new_message('selfdriveState')
  ss.valid = True
  ss.selfdriveState.enabled = True
  et = messaging.new_message('enhancedTrajectory')
  et.valid = True
  et.enhancedTrajectory.trajectoryAlertLevel = 'critical'
  t = time.monotonic()
  controls.sm.update_msgs(t, [m.as_reader() for m in (cs, ss, et)])
  assert controls.state_control()[0].actuators.accel == pytest.approx(-2.5)
  controls.sm.update_msgs(t + 2.0, [m.as_reader() for m in (cs, ss)])
  assert controls.state_control()[0].actuators.accel > -0.5


def test_an_installed_side_is_unknown_when_gridd_stops_delivering_its_tracks(controls):
  """Corner tracks reach the zone monitor only inside gridd's stereoObjects; a healthy radar2d alone is no evidence of a clear side."""
  controls._last_param_t = float('inf')                        # keep the features set here
  controls._cached_feature_params = {'BSDEnabled': True}
  controls._side_units = SideUnits({'gateway': [0, 2]})        # front and rear radar on the left
  cs = messaging.new_message('carState')
  cs.valid = True
  r2 = messaging.new_message('radar2d')
  r2.valid = True
  for ret, side in zip(r2.radar2d.init('returns', 2), (0, 1), strict=True):
    ret.side, ret.stale = side, False
  so = messaging.new_message('stereoObjects')
  so.valid = True
  t = time.monotonic()
  controls.sm.update_msgs(t, [m.as_reader() for m in (cs, r2, so)])
  controls.state_control()
  assert not controls.zone_monitor.lca_blocked_left
  controls.sm.update_msgs(t + 2.0, [m.as_reader() for m in (cs, r2)])
  controls.state_control()
  assert controls.zone_monitor.lca_blocked_left and not controls.zone_monitor.lca_blocked_right
