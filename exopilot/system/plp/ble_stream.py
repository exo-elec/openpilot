"""PLP over BLE GATT, the transport-independent part: chunk a frame stream to the link's MTU and pace it.

A BLE stack hands the transport two things: a function that sends one notification (at most MTU - 3 bytes) and the writes the phone makes. `BleStream` turns
those into the byte pipe a `PlpSession` wants. Whole frames are queued and one sender thread writes them chunk by chunk, so two frames can never interleave
(the NCP sender took its lock per chunk). The queue is ordered by PLP channel, so a vehicle message overtakes waiting bulk data at the next frame boundary,
and bulk is rate limited: BlueZ accepts a notification without pushing back, so unpaced bulk would only queue up further down, ahead of everything sent after
it. A notification the stack refuses (queue full) is retried after a short wait; a link that stays blocked is dropped. No BlueZ import here; the D-Bus objects
live in bluetoothd (`system/bluetoothd/plp_ble.py`), which exists only on ExoPilot boards: a comma 3 has no BLE hardware.
"""
from __future__ import annotations

import logging
import threading
import time
from collections import deque
from collections.abc import Callable

from exopilot.system.plp.channel import CHANNELS, STARVATION_LIMIT
from exopilot.system.plp.frame import CH_BULK, CH_INTERACTIVE

logger = logging.getLogger('plp.ble')

ATT_OVERHEAD = 3                 # opcode (1) + handle (2)
DEFAULT_ATT_MTU = 23             # what a link has before the phone asks for more
MIN_USABLE_PAYLOAD = 64          # below this a link stays NCP v4.1 (spec 4.2)
RETRY_WAIT_S = 0.01
BLOCKED_LIMIT_S = 5.0            # a notification refused for this long ends the link
BULK_BYTES_PER_S = 16_000        # twice what 16 kHz ADPCM audio needs; not measured on a board yet
CHANNEL_OFFSET = 5               # of the channel byte in a PLP frame header


def usable_payload(att_mtu: int) -> int:
  return max(0, att_mtu - ATT_OVERHEAD)


def split(data: bytes, att_mtu: int) -> list[bytes]:
  n = usable_payload(att_mtu)
  if n <= 0:
    raise ValueError('ATT MTU too small')
  return [data[i:i + n] for i in range(0, len(data), n)]


class BleStream:
  def __init__(self, notify: Callable[[bytes], bool], on_dead: Callable[[], None] | None = None, clock: Callable[[], float] = time.monotonic,
               sleep: Callable[[float], None] = time.sleep, bulk_bytes_per_s: float = BULK_BYTES_PER_S) -> None:
    """`notify(chunk)` returns True when the stack took the chunk and False when its queue is full."""
    self._notify = notify
    self._on_dead = on_dead
    self._clock, self._sleep = clock, sleep
    self.att_mtu = DEFAULT_ATT_MTU
    self._queues: list[deque[bytes]] = [deque() for _ in range(CHANNELS)]
    self._waited = [0] * CHANNELS
    self._cv = threading.Condition()
    self._stopping = False
    self._bulk_rate = bulk_bytes_per_s
    self._bulk_at = 0.0                      # earliest time the next bulk frame may start
    self._thread: threading.Thread | None = None
    self.dropped_frames = 0

  def set_mtu(self, att_mtu: int) -> None:
    self.att_mtu = att_mtu

  def plp_usable(self) -> bool:
    return usable_payload(self.att_mtu) >= MIN_USABLE_PAYLOAD

  def start(self) -> None:
    if self._thread is None:
      self._stopping = False
      self._thread = threading.Thread(target=self._run, daemon=True, name='plp_ble_tx')
      self._thread.start()

  def stop(self) -> None:
    with self._cv:
      self._stopping = True
      self._cv.notify()
    if self._thread is not None:
      self._thread.join(timeout=2.0)
      self._thread = None

  def send(self, frame_bytes: bytes) -> None:
    """The `send` callable of a PlpSession: queues one whole frame on its channel."""
    channel = frame_bytes[CHANNEL_OFFSET] if len(frame_bytes) > CHANNEL_OFFSET else CH_INTERACTIVE
    with self._cv:
      self._queues[channel if channel < CHANNELS else CH_INTERACTIVE].append(frame_bytes)
      self._cv.notify()

  def queued_bytes(self, channel: int) -> int:
    """Backlog of a channel, so a producer can stop adding audio that would arrive late. Frames are never dropped here: that would corrupt a split message."""
    with self._cv:
      return sum(len(f) for f in self._queues[channel])

  def _pick(self, now: float) -> tuple[bytes | None, float | None]:
    """The next frame to write, or None and how long to wait for one (None: until something is queued). Caller holds `_cv`."""
    ready = [c for c in range(CHANNELS) if self._queues[c] and (c != CH_BULK or self._stopping or now >= self._bulk_at)]
    if not ready:
      return None, (self._bulk_at - now if self._queues[CH_BULK] else None)
    pick = ready[0]
    starved = [c for c in ready[1:] if self._waited[c] >= STARVATION_LIMIT]
    if starved:
      pick = starved[0]
    for c in ready:
      self._waited[c] = 0 if c == pick else self._waited[c] + 1
    frame = self._queues[pick].popleft()
    if pick == CH_BULK:
      self._bulk_at = max(now, self._bulk_at) + len(frame) / self._bulk_rate
    return frame, None

  def _run(self) -> None:
    while True:
      with self._cv:
        frame, wait = self._pick(self._clock())
        if frame is None:
          if self._stopping and not any(self._queues):
            return
          self._cv.wait(wait)
          continue
      if not self._send_frame(frame):
        self.dropped_frames += 1
        if self._on_dead:
          self._on_dead()
        return

  def _send_frame(self, frame: bytes) -> bool:
    for chunk in split(frame, self.att_mtu):
      blocked_since = self._clock()
      while not self._notify(chunk):
        if self._clock() - blocked_since > BLOCKED_LIMIT_S:
          logger.warning('plp ble: notifications blocked for %.0f s, ending the link', BLOCKED_LIMIT_S)
          return False
        self._sleep(RETRY_WAIT_S)
    return True
