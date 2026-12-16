import threading
import time

import pytest

from exopilot.system.plp import frame as F
from exopilot.system.plp import ble_stream as B
from exopilot.system.plp import registry as R
from exopilot.system.plp.channel import Message
from exopilot.system.plp.hello import Hello
from exopilot.system.plp.session import PlpSession


def test_split_respects_mtu_minus_att_overhead():
  assert B.usable_payload(185) == 182
  parts = B.split(bytes(range(256)) * 2, 100)
  assert all(len(p) <= 97 for p in parts) and b''.join(parts) == bytes(range(256)) * 2
  with pytest.raises(ValueError):
    B.split(b'x', 3)


def test_usable_threshold():
  s = B.BleStream(lambda c: True)
  assert not s.plp_usable()            # default MTU 23 is below the PLP minimum
  s.set_mtu(185)
  assert s.plp_usable()


def run_until_idle(s, got, expect_chunks):
  s.start()
  for _ in range(500):
    if len(got) >= expect_chunks:
      break
    time.sleep(0.01)
  s.stop()


def test_two_frames_never_interleave_and_decode_in_order():
  got = []
  s = B.BleStream(lambda c: got.append(c) or True)
  s.set_mtu(70)
  frames = [F.Frame(R.KIND_NOTIFY, 8, 2, bytes([i]) * 150, F.CH_BULK).encode() for i in (1, 2)]
  for fr in frames:
    s.send(fr)
  run_until_idle(s, got, sum(len(B.split(f, 70)) for f in frames))
  assert b''.join(got) == frames[0] + frames[1]
  d = F.FrameDecoder()
  out = []
  for c in got:
    out += d.feed(c)
  assert [f.payload[0] for f in out] == [1, 2]


def test_a_full_stack_queue_is_waited_out_then_the_stream_goes_on():
  got, refusals = [], [3]

  def notify(c):
    if refusals[0] > 0:
      refusals[0] -= 1
      return False
    got.append(c)
    return True

  s = B.BleStream(notify, sleep=lambda t: None)
  s.set_mtu(185)
  s.send(b'abc')
  run_until_idle(s, got, 1)
  assert got == [b'abc']


def test_a_link_blocked_too_long_is_ended():
  dead = threading.Event()
  t = [0.0]

  def clock():
    t[0] += 1.0
    return t[0]

  s = B.BleStream(lambda c: False, on_dead=dead.set, clock=clock, sleep=lambda x: None)
  s.send(b'abc')
  s.start()
  assert dead.wait(2)
  s.stop()
  assert s.dropped_frames == 1


def test_a_session_runs_over_the_ble_stream_with_small_mtu():
  """Phone and device sessions joined by two BLE streams; the horizon fixture goes through a 70-byte MTU."""
  import pathlib
  from exopilot.system.plp.locate import LocateSink
  fixture = (pathlib.Path(__file__).parent / 'fixtures' / 'map_horizon_navpilot.json').read_bytes()
  sessions = {}
  d2p = B.BleStream(lambda c: sessions['phone'].feed(c) or True)
  p2d = B.BleStream(lambda c: sessions['device'].feed(c) or True)
  for s in (d2p, p2d):
    s.set_mtu(70)
    s.start()
  svc = (('core', 1, 1), ('locate', 1, 1))
  sessions['phone'] = PlpSession(Hello(services=svc, max_payload=512, link='ble'), p2d.send, role='phone')
  sessions['device'] = PlpSession(Hello(services=svc, max_payload=512, link='ble'), d2p.send, role='device')
  sink = LocateSink(clock=lambda: 0.0)
  sink.attach(sessions['device'])
  sessions['phone'].hello_request()
  d = R.BY_NAME['locate.map_horizon']
  for _ in range(200):
    if sessions['phone'].agreed:
      break
    time.sleep(0.01)
  sessions['phone'].send(Message(R.KIND_NOTIFY, d.service, d.message, fixture, F.CH_BULK))
  for _ in range(300):
    if sink.horizons_taken:
      break
    time.sleep(0.01)
  for s in (d2p, p2d):
    s.stop()
  assert sink.horizons_taken == 1


def _frame(channel, tag, size=100):
  return F.Frame(R.KIND_NOTIFY, 8, 2, bytes([tag]) * size, channel).encode()


def _drain(s, now):
  out = []
  while True:
    frame, wait = s._pick(now)
    if frame is None:
      return out, wait
    out.append(frame)


def test_a_vehicle_frame_overtakes_waiting_bulk():
  s = B.BleStream(lambda c: True)
  bulk = [_frame(F.CH_BULK, i) for i in (1, 2)]
  car = _frame(F.CH_REALTIME, 9)
  for fr in bulk:
    s.send(fr)
  s.send(car)
  assert s._pick(0.0)[0] == car
  assert s._pick(0.0)[0] == bulk[0]


def test_bulk_is_rate_limited_but_other_channels_are_not():
  size = len(_frame(F.CH_BULK, 1))
  s = B.BleStream(lambda c: True, bulk_bytes_per_s=size * 10)    # ten bulk frames a second
  for i in range(3):
    s.send(_frame(F.CH_BULK, i))
  out, wait = _drain(s, 5.0)
  assert len(out) == 1 and wait == pytest.approx(0.1)
  assert s.queued_bytes(F.CH_BULK) == 2 * size
  s.send(_frame(F.CH_REALTIME, 9))
  assert len(_drain(s, 5.0)[0]) == 1                            # the vehicle frame does not wait
  assert len(_drain(s, 5.11)[0]) == 1


def test_stop_flushes_paced_bulk():
  got = []
  s = B.BleStream(lambda c: got.append(c) or True, bulk_bytes_per_s=1)
  s.set_mtu(185)
  frames = [_frame(F.CH_BULK, i) for i in (1, 2, 3)]
  for fr in frames:
    s.send(fr)
  s.start()
  s.stop()
  assert b''.join(got) == b''.join(frames)
