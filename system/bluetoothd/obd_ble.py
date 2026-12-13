"""OBD2 dongle over BLE: pick the UART characteristics, talk ELM327, decode read-only PIDs.

Pure functions, standard library only, so the board's BLE central can reuse them and
they run on any host. Nothing here opens a radio or touches the car: the caller owns the
GATT connection. The dongle is read-only data for display; it must never be a control
path, so only the commands listed below can be built or sent.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

# Common clone layouts. Pick by what a characteristic can do, never by position.
UART_SERVICES = (
  '0000fff0-0000-1000-8000-00805f9b34fb',  # notify fff1, write fff2 (OBDLink CX style)
  '0000ffe0-0000-1000-8000-00805f9b34fb',  # one shared characteristic ffe1
  '000018f0-0000-1000-8000-00805f9b34fb',
)
INIT_COMMANDS = ('ATZ', 'ATE0', 'ATL0', 'ATH0', 'ATS0', 'ATSP0')
_AT_ALLOWED = set(INIT_COMMANDS) | {'ATI', 'ATDP', 'ATRV'}
_PID_RE = re.compile(r'^01[0-9A-F]{2}$')


@dataclass(frozen=True)
class UartChars:
  service: str
  write: str
  notify: str
  write_without_response: bool


def pick_uart_characteristics(services: dict[str, list[tuple[str, set[str]]]]) -> UartChars | None:
  """services: {service uuid: [(characteristic uuid, {'read', 'write', 'write-without-response', 'notify', ...})]}.

  Returns the first known UART service with a notifying characteristic and a writable one
  (they may be the same characteristic), or None. Never relies on characteristic order."""
  lower = {k.lower(): v for k, v in services.items()}
  for svc in UART_SERVICES:
    chars = lower.get(svc)
    if not chars:
      continue
    notify = next((u for u, p in chars if 'notify' in p or 'indicate' in p), None)
    write = next((u for u, p in chars if 'write' in p), None) or next((u for u, p in chars if 'write-without-response' in p), None)
    if notify and write:
      return UartChars(svc, write, notify, 'write' not in dict(chars)[write])
  return None


def is_allowed_command(cmd: str) -> bool:
  """Only the init AT commands and mode-01 PID reads. Anything else (modes 02-0A write/clear/actuate, UDS) is refused."""
  c = cmd.strip().upper().replace(' ', '')
  return c in _AT_ALLOWED or bool(_PID_RE.match(c))


def build_command(cmd: str) -> bytes:
  if not is_allowed_command(cmd):
    raise ValueError(f'command not allowed: {cmd!r}')
  return (cmd.strip().upper().replace(' ', '') + '\r').encode('ascii')


class Reply:
  """One reply from the dongle, assembled from notification chunks (BLE splits lines at MTU size)."""
  def __init__(self) -> None:
    self._buf = ''

  def feed(self, chunk: bytes) -> str | None:
    """Add a notification; return the full reply text once the '>' prompt arrives, else None."""
    self._buf += chunk.decode('ascii', 'ignore')
    if '>' not in self._buf:
      return None
    text, _, self._buf = self._buf.partition('>')
    return text


_ERRORS = ('NO DATA', 'UNABLE TO CONNECT', 'BUS INIT', 'CAN ERROR', 'BUS BUSY', 'STOPPED', 'ERROR', '?')


def parse_reply(text: str, request: str) -> bytes | None:
  """Data bytes of a mode-01 reply to `request` (e.g. '010D' -> bytes after '41 0D'), or None on any
  error or on a reply to something else. Tolerates echo, 'SEARCHING...', spaces, case and several lines."""
  want = '41' + request.strip().upper()[2:4]
  data = b''
  for line in re.split(r'[\r\n]+', text.upper()):
    line = line.strip()
    if not line or line.startswith('SEARCHING') or line == request.strip().upper() or line.startswith('AT'):
      continue
    if any(line.startswith(e) for e in _ERRORS):
      return None
    hexs = line.replace(' ', '')
    if re.fullmatch(r'[0-9A-F]+', hexs) and len(hexs) % 2 == 0:
      if hexs.startswith(want):
        data += bytes.fromhex(hexs[len(want):])
  return data or None


# Standard SAE J1979 mode 01 decoders (value, unit). Brand-specific battery PIDs are not here.
PIDS = {
  '0105': ('coolant_c', 1, lambda d: d[0] - 40),
  '010C': ('rpm', 2, lambda d: (d[0] * 256 + d[1]) / 4),
  '010D': ('speed_kph', 1, lambda d: d[0]),
  '0111': ('throttle_pct', 1, lambda d: d[0] * 100 / 255),
  '012F': ('fuel_pct', 1, lambda d: d[0] * 100 / 255),
}


def decode(pid: str, data: bytes) -> tuple[str, float] | None:
  entry = PIDS.get(pid.upper())
  if entry is None or len(data) < entry[1]:
    return None
  return entry[0], float(entry[2](data))
