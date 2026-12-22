"""The pathd process (avoidance.PathD) on real cereal messages."""
import time

import pytest

from cereal import messaging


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
