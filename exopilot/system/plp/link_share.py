"""Wi-Fi sharing, the LAN offer and camera-view control between openpilot and NavPilot (PLP v5).

Owner request (2026-12-30): when one side is on Wi-Fi and the other is not, share the login so both
join the same network, then use that LAN as an IP channel to NavPilot, with BLE as the fallback.

Rules this module enforces:
- `system.wifi_share` is handled and sent only on a BLE session. BLE is bonded and encrypted before PLP
  is served (PLP_V5_SPEC section 8); the LAN link is not, so a share arriving over TCP is refused.
- The receiver joins only when it has no Wi-Fi now. It never replaces an active network, never re-joins
  the same share twice in one session, and a side never shares its own hotspot.
- A secret never reaches a log, a repr, Params or a file of ours. It goes straight to the Wi-Fi backend
  (NetworkManager keeps it in its own root-only store).
- `system.lan_offer` (address, ports, token) is sent only over BLE.

Pure standard library plus `exopilot.system.plp`; the Wi-Fi backend is injected (see `wifi_nm.py`).
No cereal or Params here, so the module runs in bluetoothd and in host tests.
"""
from __future__ import annotations

import json
import secrets
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Protocol

from exopilot.system.plp import dispatch
from exopilot.system.plp import registry
from exopilot.system.plp.channel import Message
from exopilot.system.plp.frame import CH_INTERACTIVE, ENC_JSON
from exopilot.system.plp.session import PlpSession

_WIFI_STATUS = registry.BY_NAME['system.wifi_status']
_WIFI_SHARE = registry.BY_NAME['system.wifi_share']
_LAN_OFFER = registry.BY_NAME['system.lan_offer']
_CAMERA_STREAM = registry.BY_NAME['perception.camera_stream']
_CAMERA_REQUEST = registry.BY_NAME['perception.camera_request']
_TRIP_LIST = registry.BY_NAME['system.trip_list']
_TRIP_CHUNK = registry.BY_NAME['system.trip_chunk']

# Owner toggles (2026-12-30), Params keys; all on by default except GuardModeEnabled (camstreamd/guardd).
FLAG_WIFI_SHARE = 'NavPilotWifiShare'
FLAG_LAN_LINK = 'NavPilotLanLink'
FLAG_CAMERA_VIEW = 'NavPilotCameraView'
FLAG_REALITY_VIEW = 'NavPilotRealityView'
FLAG_TRAFFIC = 'NavPilotTrafficLights'
FLAG_TRIP_LOG = 'NavPilotTripLog'

SECURITY = ('open', 'wpa2', 'wpa3')
CAMERAS = ('side_left', 'side_right', 'rear', 'road', 'wide_road', 'stereo_left', 'stereo_right')   # wire ids 0..6
FRONT_CAMERAS = ('road', 'wide_road', 'stereo_left', 'stereo_right')
# camera_request only: the front cameras in turn, for NavPilot's reality view. Front only (owner, 2026-12-30):
# the side camera mounting angles are not known, so side and rear feed only the blinker and reverse popups.
FRONT = 'front'
LAN_PORT = 5601      # PLP over TCP (the retired cable transport's port)
VIDEO_PORT = 5602    # camera frames, see camstreamd
TOKEN_BYTES = 16


@dataclass(frozen=True)
class WifiState:
  connected: bool = False
  ssid: str = ''
  band: str = ''              # '2.4', '5' or ''
  ip: str = ''
  is_hotspot: bool = False    # this side is serving the network itself

  def public(self) -> dict:
    """What goes on the wire in `system.wifi_status` (no address, no secret)."""
    return {'connected': self.connected, 'ssid': self.ssid if self.connected else '', 'band': self.band}


@dataclass(frozen=True)
class WifiCredential:
  ssid: str
  psk: str = field(repr=False)
  security: str = 'wpa2'
  hidden: bool = False

  def __repr__(self) -> str:      # never print the secret
    return f'WifiCredential(ssid={self.ssid!r}, security={self.security!r}, hidden={self.hidden})'

  def to_wire(self) -> dict:
    return {'ssid': self.ssid, 'psk': self.psk, 'security': self.security, 'hidden': self.hidden}


class WifiBackend(Protocol):
  def state(self) -> WifiState: ...
  def secret_for(self, ssid: str) -> WifiCredential | None: ...
  def join(self, cred: WifiCredential) -> tuple[bool, str]: ...


def parse_wifi_share(raw: bytes) -> WifiCredential:
  """Validate a share; raises ValueError with a message that never contains the secret."""
  try:
    d = json.loads(raw.decode('utf-8'))
  except (UnicodeDecodeError, json.JSONDecodeError):
    raise ValueError('wifi_share: not JSON') from None
  if not isinstance(d, dict):
    raise ValueError('wifi_share: not an object')
  ssid, psk = d.get('ssid'), d.get('psk', '')
  security, hidden = d.get('security', 'wpa2'), d.get('hidden', False)
  if not isinstance(ssid, str) or not 1 <= len(ssid.encode('utf-8')) <= 32:
    raise ValueError('wifi_share: ssid must be 1 to 32 bytes')
  if security not in SECURITY:
    raise ValueError('wifi_share: security must be open, wpa2 or wpa3')
  if not isinstance(psk, str) or not isinstance(hidden, bool):
    raise ValueError('wifi_share: bad field type')
  if security == 'open':
    if psk:
      raise ValueError('wifi_share: open network with a password')
  elif not (8 <= len(psk) <= 63 or (len(psk) == 64 and all(c in '0123456789abcdefABCDEF' for c in psk))):
    raise ValueError('wifi_share: password length is not valid for WPA')
  if any(ord(c) < 32 for c in ssid + psk):
    raise ValueError('wifi_share: control characters')
  return WifiCredential(ssid=ssid, psk=psk, security=security, hidden=hidden)


def parse_wifi_status(raw: bytes) -> WifiState:
  d = json.loads(raw.decode('utf-8'))
  if not isinstance(d, dict):
    raise ValueError('wifi_status: not an object')
  connected = bool(d.get('connected', False))
  ssid = d.get('ssid', '') if connected else ''
  return WifiState(connected=connected, ssid=str(ssid)[:64], band=str(d.get('band', ''))[:4])


def decide_join(local: WifiState, share: WifiCredential, already_tried: set[str]) -> str | None:
  """None means join; otherwise the reason for refusing (sent back to the peer)."""
  if local.connected:
    return 'already_connected'
  if share.ssid in already_tried:
    return 'already_tried'
  return None


def should_offer(local: WifiState, peer: WifiState | None, already_offered: set[str]) -> bool:
  """Share our network only when we are on a real network (not our own hotspot) and the peer is not."""
  return (peer is not None and not peer.connected and local.connected and not local.is_hotspot
          and bool(local.ssid) and local.ssid not in already_offered)


def parse_camera_request(raw: bytes) -> tuple[str, bool]:
  d = json.loads(raw.decode('utf-8'))
  if not isinstance(d, dict) or d.get('camera') not in (*CAMERAS, FRONT) or not isinstance(d.get('on'), bool):
    raise ValueError('camera_request: needs camera (one of CAMERAS, or front) and on (bool)')
  return d['camera'], d['on']


def new_token() -> bytes:
  return secrets.token_bytes(TOKEN_BYTES)


class LinkShare:
  """PLP handlers for Wi-Fi sharing, the LAN offer and camera requests, one per process.

  `attach(session, link)` is called for every new session; `link` is 'ble' or 'tcp'. Credentials and
  the LAN offer only ever move on 'ble' sessions.
  """

  def __init__(self, backend: WifiBackend, *,
               available_cameras: tuple[str, ...] = (),
               on_camera_request: Callable[[str, bool, bool], dict] | None = None,
               is_parked: Callable[[], bool] | None = None,
               flag: Callable[[str], bool] | None = None,
               trip_dir: str | None = None,
               clock: Callable[[], float] = time.monotonic) -> None:
    self.backend = backend
    self.available_cameras = tuple(c for c in available_cameras if c in CAMERAS)
    self._on_camera_request_cb = on_camera_request
    self._is_parked = is_parked or (lambda: True)
    self.flag = flag or (lambda name: True)
    self.trip_dir = trip_dir
    self.clock = clock
    self.peer_wifi: WifiState | None = None
    self._tried: set[str] = set()       # shares joined this BLE session
    self._offered: set[str] = set()     # our ssids already offered this BLE session
    self.joins = 0

  @staticmethod
  def advertised_services(camera: bool) -> tuple[tuple[str, int, int], ...]:
    return (('system', 1, 1),) + ((('perception', 1, 1),) if camera else ())

  def reset_peer(self) -> None:
    """A new BLE phone: forget what the last one told us."""
    self.peer_wifi = None
    self._tried.clear()
    self._offered.clear()

  def attach(self, session: PlpSession, link: str) -> None:
    session.on('system.wifi_status', self._on_wifi_status)
    if link == 'ble':
      session.on('system.wifi_share', lambda m: self._on_wifi_share(session, m))
    else:
      session.on('system.wifi_share', self._refuse_share)
      if self.trip_dir is not None:
        session.on('system.trip_list', self._on_trip_list)
        session.on('system.trip_chunk', self._on_trip_chunk)
    if self.available_cameras and self._on_camera_request_cb is not None:
      session.on('perception.camera_request', self._on_camera_request)

  # ---- inbound ----
  def _on_wifi_status(self, m: Message) -> None:
    try:
      self.peer_wifi = parse_wifi_status(m.payload)
    except (ValueError, UnicodeDecodeError, json.JSONDecodeError):
      self.peer_wifi = None
    return None

  @staticmethod
  def _refuse_share(m: Message) -> Message | None:
    if m.kind != registry.KIND_REQUEST:
      return None
    return dispatch.error_reply(m, dispatch.ERR_UNSUPPORTED, 'wifi_share is accepted over BLE only')

  def _on_wifi_share(self, session: PlpSession, m: Message) -> Message | None:
    if m.kind == registry.KIND_RESPONSE:          # the phone's answer to our own share
      return None
    if not self.flag(FLAG_WIFI_SHARE):
      return _reply(m, _WIFI_SHARE, {'ok': False, 'reason': 'turned_off'})
    try:
      cred = parse_wifi_share(m.payload)
    except ValueError as e:
      return dispatch.error_reply(m, dispatch.ERR_BAD_PAYLOAD, str(e))
    reason = decide_join(self.backend.state(), cred, self._tried)
    if reason is None:
      self._tried.add(cred.ssid)
      ok, why = self.backend.join(cred)
      self.joins += int(ok)
      body = {'ok': ok, 'reason': '' if ok else why}
    else:
      body = {'ok': False, 'reason': reason}
    return _reply(m, _WIFI_SHARE, body)

  def _on_camera_request(self, m: Message) -> Message:
    try:
      camera, on = parse_camera_request(m.payload)
    except (ValueError, UnicodeDecodeError, json.JSONDecodeError) as e:
      return dispatch.error_reply(m, dispatch.ERR_BAD_PAYLOAD, str(e))
    if not self.flag(FLAG_CAMERA_VIEW):
      return _reply(m, _CAMERA_REQUEST, {'ok': False, 'reason': 'turned_off'})
    if camera != FRONT and camera not in self.available_cameras:
      return _reply(m, _CAMERA_REQUEST, {'ok': False, 'reason': 'no_such_camera'})
    if on and camera.startswith('side') and not self._is_parked():
      return _reply(m, _CAMERA_REQUEST, {'ok': False, 'reason': 'parked_only'})
    assert self._on_camera_request_cb is not None
    return _reply(m, _CAMERA_REQUEST, self._on_camera_request_cb(camera, on, self._is_parked()))

  def _on_trip_list(self, m: Message) -> Message:
    from exopilot.system.plp.trip_log import list_trips
    assert self.trip_dir is not None
    return _reply(m, _TRIP_LIST, {'trips': list_trips(self.trip_dir) if self.flag(FLAG_TRIP_LOG) else []})

  def _on_trip_chunk(self, m: Message) -> Message:
    from exopilot.system.plp.trip_log import read_chunk
    assert self.trip_dir is not None
    try:
      d = json.loads(m.payload.decode('utf-8'))
      body = read_chunk(d.get('name'), d.get('offset', 0), self.trip_dir)
    except (ValueError, OSError, AttributeError, UnicodeDecodeError) as e:
      return dispatch.error_reply(m, dispatch.ERR_BAD_PAYLOAD, 'trip_chunk: ' + type(e).__name__)
    return _reply(m, _TRIP_CHUNK, body)

  # ---- outbound ----
  @staticmethod
  def _negotiated(session: PlpSession | None, service: str) -> bool:
    return session is not None and session.agreed is not None and service in session.agreed.services

  def send_wifi_status(self, session: PlpSession | None, state: WifiState) -> bool:
    if not self._negotiated(session, 'system'):
      return False
    assert session is not None
    session.send(_notify(_WIFI_STATUS, state.public()))
    return True

  def maybe_offer_share(self, ble_session: PlpSession | None, state: WifiState) -> bool:
    """Send our network to the phone once, if it has none. BLE sessions only."""
    if not self.flag(FLAG_WIFI_SHARE) or not self._negotiated(ble_session, 'system') or \
       not should_offer(state, self.peer_wifi, self._offered):
      return False
    cred = self.backend.secret_for(state.ssid)
    self._offered.add(state.ssid)
    if cred is None:
      return False
    assert ble_session is not None
    ble_session.send(Message(registry.KIND_REQUEST, _WIFI_SHARE.service, _WIFI_SHARE.message,
                             json.dumps(cred.to_wire(), separators=(',', ':')).encode(), CH_INTERACTIVE, ENC_JSON,
                             secrets.randbelow(0xFFFF) + 1))
    return True

  def send_lan_offer(self, ble_session: PlpSession | None, ip: str, token: bytes, video: bool) -> bool:
    if not self._negotiated(ble_session, 'system') or not ip:
      return False
    body = {'ip': ip, 'port': LAN_PORT, 'videoPort': VIDEO_PORT if video else 0, 'token': token.hex()}
    assert ble_session is not None
    ble_session.send(_notify(_LAN_OFFER, body))
    return True

  def send_camera_stream(self, session: PlpSession | None, state: dict) -> bool:
    if not self._negotiated(session, 'perception'):
      return False
    assert session is not None
    session.send(_notify(_CAMERA_STREAM, state))
    return True


def _notify(d: registry.MessageDef, body: dict) -> Message:
  return Message(registry.KIND_NOTIFY, d.service, d.message, json.dumps(body, separators=(',', ':')).encode(),
                 CH_INTERACTIVE, ENC_JSON)


def _reply(m: Message, d: registry.MessageDef, body: dict) -> Message:
  return Message(registry.KIND_RESPONSE, d.service, d.message, json.dumps(body, separators=(',', ':')).encode(),
                 m.channel, ENC_JSON, m.request_id)
