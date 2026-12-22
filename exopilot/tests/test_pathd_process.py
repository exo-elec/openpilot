"""The pathd process (avoidance.PathD) on real cereal messages."""
import time

import pytest

from cereal import messaging
from openpilot.selfdrive.modeld.constants import ModelConstants


class Capture:
  def __init__(self):
    self.sent = []

  def send(self, name, msg):
    self.sent.append(msg.as_reader())


@pytest.fixture
def pathd(monkeypatch):
  from exopilot.selfdrive.pathd import avoidance
  monkeypatch.setattr(avoidance, 'set_daemon_affinity', lambda name: None)
  d = avoidance.PathD()
  d.pm = Capture()
  return d


def feed(pathd, t=None, **fill):
  """Deliver one valid message per keyword and run one frame; returns the published enhancedTrajectory."""
  msgs = []
  for name, setter in fill.items():
    m = messaging.new_message(name)
    m.valid = True
    setter(getattr(m, name))
    msgs.append(m.as_reader())
  now = time.monotonic() if t is None else t
  pathd.sm.update = lambda *a, **k: pathd.sm.update_msgs(now, msgs)
  pathd.update()
  return pathd.pm.sent[-1].enhancedTrajectory


def speed(v):
  def set_speed(cs):
    cs.vEgo = v
  return set_speed


def test_the_loop_is_paced_and_does_not_spin(pathd):
  t0, n = time.monotonic(), 0
  while time.monotonic() - t0 < 0.3:
    pathd.update()
    n += 1
  assert n <= 6                                    # waits for a model frame (100 ms timeout); it used to spin at > 1 kHz


def test_ego_speed_holds_between_carstate_messages(pathd):
  assert feed(pathd, carState=speed(20.0)).v[0] == pytest.approx(20.0)
  assert feed(pathd).v[0] == pytest.approx(20.0)                                     # no new carState this frame
  assert feed(pathd, t=time.monotonic() + 5.0).v[0] == pytest.approx(0.0)            # carState gone: no speed


def road(half_width, curvature, exit_right=0.0):
  """modelV2 (y right positive) driving a road of this half width; `exit_right` moves the path out of the road ahead."""
  def fill(m):
    edges = m.init('roadEdges', 2)
    for edge, side in zip(edges, (-1.0, 1.0), strict=True):
      edge.x = list(ModelConstants.X_IDXS)
      edge.y = [side * half_width + 0.5 * curvature(x) * x * x for x in ModelConstants.X_IDXS]
    xs = [20.0 * t for t in ModelConstants.T_IDXS]
    m.position.x = xs
    m.position.y = [0.5 * curvature(x) * x * x + (exit_right if x > 40.0 else 0.0) for x in xs]
  return fill


def commanded(curvature):
  def fill(d):
    d.action.desiredCurvature = curvature
  return fill


@pytest.mark.parametrize('half_width, curvature', [
  (5.0, lambda x: 0.001),                                      # road wider than the 6 m the corridor accepts: edges unknown
  (1.8, lambda x: 0.002 if x > 50.0 else 0.0),                 # curve ahead: the present curvature does not describe it
  (1.8, lambda x: -0.002),
])
def test_no_critical_brake_alert_while_the_planned_path_stays_on_the_road(pathd, half_width, curvature):
  """controlsd brakes at -2.5 m/s^2 on 'critical'."""
  et = feed(pathd, carState=speed(20.0), modelV2=road(half_width, curvature), drivingModelData=commanded(curvature(0.0)))
  assert et.trajectoryAlertLevel == 'none', et.trajectorySafetyReason


def test_a_planned_path_that_leaves_the_road_is_still_critical(pathd):
  et = feed(pathd, carState=speed(20.0), modelV2=road(1.8, lambda x: 0.0, exit_right=2.0), drivingModelData=commanded(0.0))
  assert et.trajectoryAlertLevel == 'critical' and 'corridor_right' in et.trajectorySafetyReason
