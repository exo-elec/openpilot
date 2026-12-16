"""PLP over BLE GATT, the transport-independent part: chunk a frame stream to the link's MTU,
prioritize urgent/realtime frames over bulk, and rate-limit bulk notifications.

A BLE stack hands the transport two things: a function that sends one notification (at most MTU - 3 bytes) and the writes the phone makes. `BleStream` turns those into the
byte pipe a `PlpSession` wants. Whole frames are queued per PLP priority channel (0 control, 1 realtime, 2 interactive, 3 bulk) and one sender thread writes them chunk by chunk,
so two frames can never interleave and blind-spot / vehicle frames always overtake waiting bulk data (such as microphone audio). BlueZ takes notifications without back-pressure,
so bulk can be rate-limited via `bulk_bytes_per_s`. A notification the stack refuses (queue full) is retried after a short wait; a link that stays blocked is dropped. No BlueZ
import here; the D-Bus objects live in `system/bluetoothd/plp_gatt.py` on ExoPilot boards.
"""
from __future__ import annotations

import collections
import logging
import threading
import time
from collections.abc import Callable

from exopilot.system.plp.frame import CH_BULK, CH_CONTROL, CH_INTERACTIVE, CH_REALTIME, MAGIC

logger = logging.getLogger('plp.ble')

ATT_OVERHEAD = 3                 # opcode (1) + handle (2)
DEFAULT_ATT_MTU = 23             # what a link has before the phone asks for more
MIN_USABLE_PAYLOAD = 64          # below this a link cannot carry PLP efficiently (spec 4.2)
RETRY_WAIT_S = 0.01
BLOCKED_LIMIT_S = 5.0            # a notification refused for this long ends the link
_CHANNELS = (CH_CONTROL, CH_REALTIME, CH_INTERACTIVE, CH_BULK)
_MAGIC_BYTES = MAGIC.to_bytes(2, 'big')


def usable_payload(att_mtu: int) -> int:
  return max(0, att_mtu - ATT_OVERHEAD)


def split(data: bytes, att_mtu: int) -> list[bytes]:
  n = usable_payload(att_mtu)
  if n <= 0:
    raise ValueError('ATT MTU too small')
  return [data[i:i + n] for i in range(0, len(data), n)]


def _frame_channel(frame_bytes: bytes) -> int:
  if len(frame_bytes) >= 6 and frame_bytes[:2] == _MAGIC_BYTES and frame_bytes[5] in _CHANNELS:
    return frame_bytes[5]
  return CH_INTERACTIVE


MAX_QUEUE_FRAMES = 64            # bound pending frames per stream so a stalled link cannot leak memory


class BleStream:
  def __init__(
    self,
    notify: Callable[[bytes], bool],
    on_dead: Callable[[], None] | None = None,
    clock: Callable[[], float] = time.monotonic,
    sleep: Callable[[float], None] = time.sleep,
    *,
    bulk_bytes_per_s: float | None = None,
  ) -> None:
    """`notify(chunk)` returns True when the stack took the chunk and False when its queue is full."""
    self._notify = notify
    self._on_dead = on_dead
    self._clock, self._sleep = clock, sleep
    self._bulk_bytes_per_s = float(bulk_bytes_per_s) if bulk_bytes_per_s is not None and bulk_bytes_per_s > 0 else None
    self._bulk_next_t: float | None = None
    self.att_mtu = DEFAULT_ATT_MTU
    self._cond = threading.Condition()
    self._queues: dict[int, collections.deque[bytes]] = {ch: collections.deque() for ch in _CHANNELS}
    self._stop = False
    self._dead = False
    self._thread: threading.Thread | None = None
    self.dropped_frames = 0

  def set_mtu(self, att_mtu: int) -> None:
    self.att_mtu = att_mtu

  def plp_usable(self) -> bool:
    return usable_payload(self.att_mtu) >= MIN_USABLE_PAYLOAD

  def queued_bytes(self, channel: int) -> int:
    with self._cond:
      return sum(len(f) for f in self._queues.get(channel, ()))

  def _total_queued(self) -> int:
    return sum(len(q) for q in self._queues.values())

  def start(self) -> None:
    with self._cond:
      if self._thread is None or not self._thread.is_alive():
        self._stop = False
        self._dead = False
        self._thread = threading.Thread(target=self._run, daemon=True, name='plp_ble_tx')
        self._thread.start()

  def stop(self) -> None:
    with self._cond:
      self._stop = True
      self._cond.notify_all()
      t = self._thread
    if t is not None and t is not threading.current_thread():
      t.join(timeout=2.0)
      with self._cond:
        if not t.is_alive():
          self._thread = None

  def send(self, frame_bytes: bytes) -> None:
    """The `send` callable of a PlpSession: queues one whole frame into its priority channel."""
    ch = _frame_channel(frame_bytes)
    with self._cond:
      if self._stop or self._dead or self._total_queued() >= MAX_QUEUE_FRAMES:
        self.dropped_frames += 1
        return
      self._queues[ch].append(frame_bytes)
      self._cond.notify_all()

  def _pick(self, now: float, *, flush: bool = False) -> tuple[bytes | None, float | None]:
    """Select the next frame to send in priority order; returns `(frame, wait_s)`."""
    with self._cond:
      for ch in (CH_CONTROL, CH_REALTIME, CH_INTERACTIVE):
        if self._queues[ch]:
          return self._queues[ch].popleft(), None
      bulk_q = self._queues[CH_BULK]
      if not bulk_q:
        return None, None
      if not flush and self._bulk_bytes_per_s is not None:
        if self._bulk_next_t is not None and now < self._bulk_next_t:
          return None, self._bulk_next_t - now
        frame = bulk_q.popleft()
        base = now if self._bulk_next_t is None else max(now, self._bulk_next_t)
        self._bulk_next_t = base + len(frame) / self._bulk_bytes_per_s
        return frame, None
      return bulk_q.popleft(), None

  def _run(self) -> None:
    try:
      while True:
        with self._cond:
          stopping = self._stop
        frame, wait_s = self._pick(self._clock(), flush=stopping)
        if frame is None:
          if stopping:
            return
          with self._cond:
            if not self._stop:
              self._cond.wait(timeout=0.1 if wait_s is None else min(wait_s, 0.1))
          continue
        if not self._send_frame(frame, allow_during_stop=stopping):
          with self._cond:
            self._dead = True
          self.dropped_frames += 1
          if not stopping and self._on_dead:
            self._on_dead()
          return
    finally:
      with self._cond:
        self._thread = None

  def _send_frame(self, frame: bytes, *, allow_during_stop: bool = False) -> bool:
    for chunk in split(frame, self.att_mtu):
      blocked_since = self._clock()
      while not self._notify(chunk):
        if self._clock() - blocked_since > BLOCKED_LIMIT_S:
          logger.warning('plp ble: notifications blocked for %.0f s, ending the link', BLOCKED_LIMIT_S)
          return False
        if not allow_during_stop and self._stop:
          return False
        self._sleep(RETRY_WAIT_S)
    return True
