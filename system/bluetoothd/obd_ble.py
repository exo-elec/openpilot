"""OBD2 dongle over BLE: pick UART characteristics, talk ELM327, decode read-only PIDs,
and manage dongle pairing/status state for `bluetoothd` and PLP `vehicle.obd_*`.

Pure standard library only, so the board's BLE central can reuse it and tests run on any
host without BlueZ or `msgq`. Nothing here opens a radio or touches the car: the caller
owns the GATT connection. The dongle is read-only data for display; it must never be a
control path, so only the AT init commands and SAE J1979 mode-01 PID reads listed below
can be built or sent.
"""
from __future__ import annotations

import re
import time
from collections.abc import Callable
from dataclasses import dataclass

# Common BLE OBD2 UART service UUIDs (checked in priority order).
# Pick characteristics strictly by GATT property flags, never by list position.
UART_SERVICES = (
  '0000fff0-0000-1000-8000-00805f9b34fb',  # notify fff1, write fff2 (Veepeak / Vgate / OBDLink clone)
  '0000ffe0-0000-1000-8000-00805f9b34fb',  # shared characteristic ffe1 (HM-10 / ELM327 BLE)
  '000018f0-0000-1000-8000-00805f9b34fb',  # Vgate iCar Pro BLE 4.0
  '6e400001-b5a3-f393-e0a9-e50e24dcca9e',  # Nordic UART Service (vLinker / Veepeak BLE+)
  '49535343-fe7d-4ae5-8fa9-9fafd205e455',  # Microchip ISSC Transparent UART (OBDLink CX/MX+)
)
INIT_COMMANDS = ('ATZ', 'ATE0', 'ATL0', 'ATH0', 'ATS0', 'ATSP0')
_AT_ALLOWED = set(INIT_COMMANDS) | {'ATI', 'ATDP', 'ATRV'}
_PID_RE = re.compile(r'^01[0-9A-F]{2}$')
_MAC_RE = re.compile(r'^[0-9A-F]{2}(:[0-9A-F]{2}){5}$')
MAX_REPLY_BUF = 4096
DEFAULT_PIDS = ('010D', '010C', '0105', '012F')


@dataclass(frozen=True)
class UartChars:
  service: str
  write: str
  notify: str
  write_without_response: bool


def _norm_cmd(cmd: str) -> str:
  return cmd.strip().upper().replace(' ', '')


def pick_uart_characteristics(services: dict[str, list[tuple[str, set[str]]]]) -> UartChars | None:
  """services: {service uuid: [(characteristic uuid, {'read', 'write', 'write-without-response', 'notify', ...})]}.

  Returns the first known UART service with a notifying characteristic and a writable one
  (they may be the same characteristic), or None. Never relies on characteristic order."""
  lower = {k.lower(): [(u, {prop.lower() for prop in p}) for u, p in v] for k, v in services.items()}
  for svc in UART_SERVICES:
    chars = lower.get(svc)
    if not chars:
      continue
    notify = next((u for u, p in chars if 'notify' in p or 'indicate' in p), None)
    write_entry = next(((u, p) for u, p in chars if 'write' in p), None) or next(
      ((u, p) for u, p in chars if 'write-without-response' in p), None
    )
    if notify and write_entry:
      write_uuid, write_props = write_entry
      return UartChars(svc, write_uuid, notify, 'write' not in write_props)
  return None


def is_allowed_command(cmd: str) -> bool:
  """Only the init AT commands and mode-01 PID reads. Anything else (modes 02-0A write/clear/actuate, UDS) is refused."""
  c = _norm_cmd(cmd)
  return c in _AT_ALLOWED or bool(_PID_RE.fullmatch(c))


def build_command(cmd: str) -> bytes:
  if not is_allowed_command(cmd):
    raise ValueError(f'command not allowed: {cmd!r}')
  return (_norm_cmd(cmd) + '\r').encode('ascii')


class Reply:
  """One or more replies from the dongle, assembled from notification chunks (BLE splits lines at MTU size)."""
  def __init__(self, max_buf: int = MAX_REPLY_BUF) -> None:
    self._buf = ''
    self._max_buf = max(64, int(max_buf))

  def reset(self) -> None:
    self._buf = ''

  def feed(self, chunk: bytes) -> str | None:
    """Add a notification; return the next full reply text once a '>' prompt arrives, else None."""
    self._buf += chunk.decode('ascii', 'ignore')
    if len(self._buf) > self._max_buf and '>' not in self._buf:
      # Misbehaving dongle spamming bytes without prompt: bound memory by keeping the newest tail.
      self._buf = self._buf[-self._max_buf:]
      return None
    if '>' not in self._buf:
      return None
    text, _, self._buf = self._buf.partition('>')
    return text

  def feed_all(self, chunk: bytes) -> list[str]:
    """Drain all complete replies present after feeding `chunk` (handles coalesced notifications)."""
    out: list[str] = []
    first = self.feed(chunk)
    if first is not None:
      out.append(first)
      while '>' in self._buf:
        nxt, _, self._buf = self._buf.partition('>')
        out.append(nxt)
    return out


_ERRORS = (
  'NO DATA',
  'UNABLE TO CONNECT',
  'BUS INIT',
  'CAN ERROR',
  'BUS BUSY',
  'STOPPED',
  'BUFFER FULL',
  'DATA ERROR',
  '<DATA ERROR',
  'FB ERROR',
  'LV RESET',
  'ERROR',
  '?',
)


def parse_reply(text: str, request: str) -> bytes | None:
  """Data bytes of the first matching mode-01 reply to `request` (e.g. '010D' or '01 0D' ->
  bytes after '41 0D'), or None on any error, invalid request, or reply to another PID.
  Tolerates echo, 'SEARCHING...', spaces, case, and multi-ECU broadcast replies (returns
  the first matching ECU payload rather than concatenating duplicate ECUs)."""
  norm_req = _norm_cmd(request)
  if not _PID_RE.fullmatch(norm_req):
    return None
  want = '41' + norm_req[2:4]
  first_match: bytes | None = None
  for line in re.split(r'[\r\n]+', text.upper()):
    line = line.strip()
    if not line or line.startswith('SEARCHING') or line.startswith('AT'):
      continue
    hexs = line.replace(' ', '')
    if hexs == norm_req:
      continue
    if any(line.startswith(e) for e in _ERRORS):
      return None
    if re.fullmatch(r'[0-9A-F]+', hexs) and len(hexs) % 2 == 0 and hexs.startswith(want):
      payload = bytes.fromhex(hexs[len(want):])
      if payload and first_match is None:
        first_match = payload
  return first_match


# Standard SAE J1979 mode 01 decoders (value, unit). Brand-specific battery PIDs are not here.
PIDS = {
  '0105': ('coolant_c', 1, lambda d: d[0] - 40),
  '010C': ('rpm', 2, lambda d: (d[0] * 256 + d[1]) / 4),
  '010D': ('speed_kph', 1, lambda d: d[0]),
  '0111': ('throttle_pct', 1, lambda d: d[0] * 100 / 255),
  '012F': ('fuel_pct', 1, lambda d: d[0] * 100 / 255),
}


def decode(pid: str, data: bytes) -> tuple[str, float] | None:
  entry = PIDS.get(_norm_cmd(pid))
  if entry is None or len(data) < entry[1]:
    return None
  return entry[0], float(entry[2](data))


def normalize_obd_mac(raw: object) -> str:
  if not isinstance(raw, str):
    raise ValueError('address must be a MAC string')
  mac = raw.strip().upper().replace('-', ':')
  if not _MAC_RE.fullmatch(mac):
    raise ValueError(f'invalid BLE MAC: {raw!r}')
  return mac


class ObdBleManager:
  """Pure BLE central state machine for one read-only ELM327 OBD2 dongle.

  Handles pairing/forgetting, read-only PID list management, UART characteristic
  selection, AT init sequencing, reply parsing, and `vehicle.obd_status` snapshots.
  The caller (`bluetoothd` / BlueZ adapter) performs the actual GATT scan/connect/write.
  """

  def __init__(self, params=None, *, clock: Callable[[], float] = time.monotonic) -> None:
    self._params = params
    self._clock = clock
    self._paired_addr: str = ''
    if params is not None:
      raw = params.get('ObdBleDeviceAddr')
      if raw:
        text = raw.decode('utf-8', 'ignore') if isinstance(raw, bytes) else str(raw)
        try:
          self._paired_addr = normalize_obd_mac(text)
        except ValueError:
          self._paired_addr = ''
    self._pids: tuple[str, ...] = DEFAULT_PIDS
    self._connected = False
    self._uart: UartChars | None = None
    self._reply = Reply()
    self._init_index = 0
    self._inflight: str | None = None
    self._poll_index = 0
    self._values: dict[str, float] = {}
    self._last_sample_ts: float | None = None
    self._blocked = False
    self._candidates: dict[str, dict] = {}
    self._scanning = False

  @property
  def paired_address(self) -> str:
    return self._paired_addr

  @property
  def connected(self) -> bool:
    return self._connected

  @property
  def uart(self) -> UartChars | None:
    return self._uart

  @property
  def pids(self) -> tuple[str, ...]:
    return self._pids

  @property
  def values(self) -> dict[str, float]:
    return dict(self._values)

  def _persist_addr(self) -> None:
    if self._params is None:
      return
    put_nb = getattr(self._params, 'put_nonblocking', None)
    put = put_nb if callable(put_nb) else self._params.put
    put('ObdBleDeviceAddr', self._paired_addr)

  def record_candidate(self, address: str, name: str = '', rssi: int = -100) -> None:
    mac = normalize_obd_mac(address)
    self._candidates[mac] = {'address': mac, 'name': str(name or ''), 'rssi': int(rssi), 'seenAt': round(self._clock(), 2)}

  def set_pids(self, pids: list[str] | tuple[str, ...]) -> tuple[str, ...]:
    clean: list[str] = []
    for raw in pids:
      if not isinstance(raw, str):
        raise ValueError('each PID must be a string')
      norm = _norm_cmd(raw)
      if not _PID_RE.fullmatch(norm):
        raise ValueError(f'only read-only mode-01 PIDs are allowed: {raw!r}')
      if norm not in clean:
        clean.append(norm)
    if not clean:
      raise ValueError('pids list must not be empty')
    self._pids = tuple(clean)
    self._poll_index = 0
    return self._pids

  def handle_setup(self, payload: dict, *, parked: bool) -> dict:
    """Handle PLP `vehicle.obd_setup` (scan, pair, forget, set_pids, status)."""
    action = str(payload.get('action', '')).strip().lower()
    if action == 'status':
      return {'ok': True, 'action': 'status', 'status': self.status_payload()}
    if action == 'scan':
      self._scanning = bool(payload.get('enable', True))
      return {'ok': True, 'action': 'scan', 'scanning': self._scanning, 'candidates': list(self._candidates.values())}
    if action == 'pair':
      if not parked:
        return {'ok': False, 'error': 'parked_only', 'message': 'Park the vehicle to pair an OBD2 dongle'}
      mac = normalize_obd_mac(payload.get('address'))
      self._paired_addr = mac
      self._blocked = False
      self._persist_addr()
      return {'ok': True, 'action': 'pair', 'address': mac, 'status': self.status_payload()}
    if action == 'forget':
      if not parked:
        return {'ok': False, 'error': 'parked_only', 'message': 'Park the vehicle to forget an OBD2 dongle'}
      self._paired_addr = ''
      self.on_disconnected()
      self._persist_addr()
      return {'ok': True, 'action': 'forget', 'status': self.status_payload()}
    if action == 'set_pids':
      raw_pids = payload.get('pids')
      if not isinstance(raw_pids, list):
        raise ValueError('set_pids requires a list of mode-01 PIDs')
      updated = self.set_pids(raw_pids)
      return {'ok': True, 'action': 'set_pids', 'pids': list(updated), 'status': self.status_payload()}
    raise ValueError(f'unknown obd_setup action: {action!r}')

  def on_connected(self, services: dict[str, list[tuple[str, set[str]]]]) -> UartChars | None:
    uart = pick_uart_characteristics(services)
    if uart is None:
      self._connected = False
      self._uart = None
      return None
    self._uart = uart
    self._connected = True
    self._reply.reset()
    self._init_index = 0
    self._inflight = None
    self._blocked = False
    return uart

  def on_disconnected(self) -> None:
    self._connected = False
    self._uart = None
    self._reply.reset()
    self._init_index = 0
    self._inflight = None

  def next_command(self) -> bytes | None:
    """Return the next read-only ELM327 command to write, waiting for each previous prompt."""
    if not self._connected or self._inflight is not None:
      return None
    if self._init_index < len(INIT_COMMANDS):
      cmd = INIT_COMMANDS[self._init_index]
      self._inflight = cmd
      return build_command(cmd)
    if not self._pids:
      return None
    pid = self._pids[self._poll_index % len(self._pids)]
    self._poll_index = (self._poll_index + 1) % len(self._pids)
    self._inflight = pid
    return build_command(pid)

  def on_notify(self, chunk: bytes) -> list[tuple[str, float]]:
    """Feed a BLE notification chunk; returns any decoded `(metric_name, value)` pairs."""
    decoded: list[tuple[str, float]] = []
    for reply_text in self._reply.feed_all(chunk):
      req = self._inflight
      self._inflight = None
      if req is None:
        continue
      if req in _AT_ALLOWED:
        self._init_index = min(len(INIT_COMMANDS), self._init_index + 1)
        continue
      raw_bytes = parse_reply(reply_text, req)
      if raw_bytes is None:
        if 'UNABLE TO CONNECT' in reply_text.upper() or 'CAN ERROR' in reply_text.upper():
          self._blocked = True
        continue
      self._blocked = False
      res = decode(req, raw_bytes)
      if res is not None:
        self._values[res[0]] = res[1]
        self._last_sample_ts = self._clock()
        decoded.append(res)
    return decoded

  def status_payload(self, now: float | None = None) -> dict:
    """Build `vehicle.obd_status` payload matching the PLP registry contract."""
    t = self._clock() if now is None else now
    age = round(max(0.0, t - self._last_sample_ts), 2) if self._last_sample_ts is not None else None
    if not self._paired_addr:
      state = 'not_installed'
    elif not self._connected:
      state = 'searching'
    elif self._blocked:
      state = 'blocked'
    elif age is None or age > 10.0:
      state = 'no_data'
    else:
      state = 'connected'
    return {
      'state': state,
      'installed': bool(self._paired_addr),
      'connected': self._connected,
      'address': self._paired_addr or None,
      'pids': list(self._pids),
      'sampleAgeS': age,
      'values': dict(self._values),
    }
