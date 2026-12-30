"""Wi-Fi sharing, the LAN offer and camera-view control between openpilot and NavPilot (PLP v5).

Owner request (2026-12-30): when one side is on Wi-Fi and the other is not, share the login so both
join the same network, then use that LAN as an IP channel to NavPilot, with BLE as the fallback.
Contract: NavPilot `docs/architecture/WIFI_SHARE_AND_LAN_LINK.md` (single source; sections 3, 4, 8). The Wi-Fi
messages are the `net` service (10); `system.wifi_status` / `wifi_share` / `lan_offer` (9, 4-6) are retired.

Rules this module enforces:
- `net.key`, `net.wifi_offer` and `net.lan_offer` move only on the bonded BLE link. On TCP a request is
  answered `unsupported` and a notify is dropped.
- Secrets are sealed per BLE connection (`net_seal.py`): `wifi_offer` and `lan_offer` carry only `{"secret"}`.
- The receiver joins only when it has no Wi-Fi now. It never replaces an active network, never re-joins the
  same offer twice in one connection, and a side never shares its own hotspot. Enterprise networks are not shared.
- A secret never reaches a log, a repr, Params or a file of ours. It goes straight to the Wi-Fi backend
  (NetworkManager keeps it in its own root-only store).

Pure standard library plus `exopilot.system.plp` and pyca `cryptography`; the Wi-Fi backend is injected
(see `wifi_nm.py`). No cereal or Params here, so the module runs in bluetoothd and in host tests.
"""
from __future__ import annotations

import json
import logging
import secrets
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Protocol

from exopilot.system.plp import dispatch
from exopilot.system.plp import registry
from exopilot.system.plp.channel import Message
from exopilot.system.plp.frame import CH_CONTROL, CH_INTERACTIVE, ENC_JSON
from exopilot.system.plp.net_seal import ROLE_DEVICE, NetKeyPair, NetSeal, SealError
from exopilot.system.plp.session import PlpSession

logger = logging.getLogger('plp.net')

_WIFI_STATE = registry.BY_NAME['net.wifi_state']
_NET_KEY = registry.BY_NAME['net.key']
_WIFI_OFFER = registry.BY_NAME['net.wifi_offer']
_WIFI_RESULT = registry.BY_NAME['net.wifi_result']
_WIFI_ASK = registry.BY_NAME['net.wifi_ask']
_LAN_OFFER = registry.BY_NAME['net.lan_offer']
_CAMERA_STREAM = registry.BY_NAME['perception.camera_stream']
_CAMERA_REQUEST = registry.BY_NAME['perception.camera_request']
_TRIP_LIST = registry.BY_NAME['system.trip_list']
_TRIP_CHUNK = registry.BY_NAME['system.trip_chunk']

# Owner toggles (2026-12-30), Params keys, all on by default.
FLAG_WIFI_SHARE = 'NavPilotWifiShare'
FLAG_LAN_LINK = 'NavPilotLanLink'
FLAG_CAMERA_VIEW = 'NavPilotCameraView'
FLAG_REALITY_VIEW = 'NavPilotRealityView'
FLAG_TRAFFIC = 'NavPilotTrafficLights'
FLAG_TRIP_LOG = 'NavPilotTripLog'

SECURITY = ('open', 'wpa2', 'wpa3')
SOURCES = ('saved', 'typed', 'local_hotspot')
RESULTS = ('joined', 'declined', 'failed', 'needs_driver')
CAMERAS = ('side_left', 'side_right', 'rear', 'road', 'wide_road', 'stereo_left', 'stereo_right')   # wire ids 0..6
FRONT_CAMERAS = ('road', 'wide_road', 'stereo_left', 'stereo_right')
# camera_request only: the front cameras in turn, for NavPilot's reality view. Front only (owner, 2026-12-30):
# the side camera mounting angles are not known, so side and rear feed only the blinker and reverse popups.
FRONT = 'front'
LAN_PORT = 5601      # PLP over TLS
VIDEO_PORT = 5602    # camera frames over TLS, see camstreamd
TOKEN_BYTES = 16
LAN_TTL_MS = 600_000         # each lan_offer is good for 10 minutes from receipt; resent well before
OFFER_TIMEOUT_S = 60.0       # we answer a wifi_offer within this (nmcli waits 25 s)


@dataclass(frozen=True)
class WifiState:
  connected: bool = False
  ssid: str = ''
  band: str = ''              # '2.4', '5' or ''
  ip: str = ''
  is_hotspot: bool = False    # this side is serving the network itself
  security: str = ''          # 'open', 'wpa2', 'wpa3' or '' (unknown or enterprise)
  metered: bool = False
  internet: bool = False
  bssid: str = ''

  def public(self, share_enabled: bool, can_join: str) -> dict:
    """`net.wifi_state` body (all fields present, null where not known). No secret."""
    on = self.connected
    return {'connected': on, 'ssid': self.ssid if on and self.ssid else None, 'bssid': self.bssid if on and self.bssid else None,
            'band': self.band if on and self.band else None, 'security': self.security if on and self.security else None,
            'metered': on and self.metered, 'internet': on and self.internet, 'hotspot': on and self.is_hotspot,
            'ipv4': self.ip if on and self.ip else None,
            'canShare': bool(share_enabled and on and not self.is_hotspot and self.security in SECURITY),
            'canJoin': can_join, 'shareEnabled': bool(share_enabled)}


@dataclass(frozen=True)
class PeerWifi:
  connected: bool = False
  ssid: str = ''
  can_join: str = 'none'      # 'auto', 'ask' or 'none'
  share_enabled: bool = False


@dataclass(frozen=True)
class WifiCredential:
  ssid: str
  psk: str = field(repr=False)
  security: str = 'wpa2'
  hidden: bool = False
  metered: bool = False
  internet: bool = True
  source: str = 'saved'
  reason: str = 'auto'

  def __repr__(self) -> str:      # never print the secret
    return f'WifiCredential(ssid={self.ssid!r}, security={self.security!r}, hidden={self.hidden}, metered={self.metered})'

  def sealed_body(self) -> dict:
    return {'ssid': self.ssid, 'psk': self.psk if self.security != 'open' else None, 'security': self.security,
            'hidden': self.hidden, 'metered': self.metered, 'internet': self.internet, 'source': self.source,
            'reason': self.reason}


class WifiBackend(Protocol):
  def state(self) -> WifiState: ...
  def secret_for(self, ssid: str) -> WifiCredential | None: ...
  def join(self, cred: WifiCredential) -> tuple[bool, str]: ...


def parse_offer(d: object) -> WifiCredential:
  """Validate an opened `wifi_offer` body; raises ValueError with a message that never contains the secret."""
  if not isinstance(d, dict):
    raise ValueError('wifi_offer: not an object')
  ssid, psk = d.get('ssid'), d.get('psk')
  security, hidden = d.get('security', 'wpa2'), d.get('hidden', False)
  if not isinstance(ssid, str) or not 1 <= len(ssid.encode('utf-8')) <= 32:
    raise ValueError('wifi_offer: ssid must be 1 to 32 bytes')
  if security not in SECURITY:
    raise ValueError('wifi_offer: security must be open, wpa2 or wpa3')
  if psk is None:
    psk = ''
  if not isinstance(psk, str) or not isinstance(hidden, bool):
    raise ValueError('wifi_offer: bad field type')
  if security == 'open':
    if psk:
      raise ValueError('wifi_offer: open network with a password')
  elif not (8 <= len(psk) <= 63 or (len(psk) == 64 and all(c in '0123456789abcdefABCDEF' for c in psk))):
    raise ValueError('wifi_offer: password length is not valid for WPA')
  if any(ord(c) < 32 for c in ssid + psk):
    raise ValueError('wifi_offer: control characters')
  source = d.get('source', 'saved')
  reason = d.get('reason', 'auto')
  return WifiCredential(ssid=ssid, psk=psk, security=security, hidden=hidden, metered=d.get('metered') is True,
                        internet=d.get('internet') is not False, source=source if source in SOURCES else 'saved',
                        reason=reason if reason in ('auto', 'driver') else 'auto')


def parse_wifi_state(raw: bytes) -> PeerWifi:
  d = json.loads(raw.decode('utf-8'))
  if not isinstance(d, dict):
    raise ValueError('wifi_state: not an object')
  connected = d.get('connected') is True
  ssid = d.get('ssid') if connected and isinstance(d.get('ssid'), str) else ''
  can_join = d.get('canJoin') if d.get('canJoin') in ('auto', 'ask', 'none') else 'none'
  return PeerWifi(connected=connected, ssid=ssid[:64], can_join=can_join, share_enabled=d.get('shareEnabled') is True)


def decide_join(local: WifiState, offer: WifiCredential, already_tried: set[str]) -> str | None:
  """None means join; otherwise why not (logged; the peer gets `declined`)."""
  if local.connected:
    return 'already_connected'      # never replace an active network, also on the driver's ask (section 8)
  if offer.ssid in already_tried:
    return 'already_tried'
  return None


def should_offer(local: WifiState, peer: PeerWifi | None, already_offered: set[str]) -> bool:
  """Share our network only when we are on a real network (not our own hotspot) and the peer is not on one."""
  return (peer is not None and not peer.connected and peer.can_join != 'none' and local.connected
          and not local.is_hotspot and bool(local.ssid) and local.security in SECURITY
          and local.ssid not in already_offered)


def parse_camera_request(raw: bytes) -> tuple[str, bool]:
  d = json.loads(raw.decode('utf-8'))
  if not isinstance(d, dict) or d.get('camera') not in (*CAMERAS, FRONT) or not isinstance(d.get('on'), bool):
    raise ValueError('camera_request: needs camera (one of CAMERAS, or front) and on (bool)')
  return d['camera'], d['on']


def new_token() -> bytes:
  return secrets.token_bytes(TOKEN_BYTES)


class _NetConn:
  """Per BLE connection: our key, the derived seal, and what was offered or tried. Never stored."""

  def __init__(self, session: PlpSession | None) -> None:
    self.session = session
    self.own = NetKeyPair()
    self.seal: NetSeal | None = None
    self.peer_pub: bytes | None = None
    self.key_sent = False
    self.tried: set[str] = set()       # offers we joined or tried this connection
    self.offered: set[str] = set()     # our ssids offered this connection
    self.ask: str | None = None        # the peer asked us to offer now ('auto' or 'driver')
    self.peer_wifi: PeerWifi | None = None


class LinkShare:
  """PLP handlers for Wi-Fi sharing, the LAN offer and camera requests, one per process.

  `attach(session, link)` is called for every new session; `link` is 'ble' or 'tcp'. Keys, credentials and
  the LAN offer only ever move on 'ble' sessions.
  """

  def __init__(self, backend: WifiBackend, *,
               available_cameras: tuple[str, ...] = (),
               on_camera_request: Callable[[str, bool, bool], dict] | None = None,
               is_parked: Callable[[], bool] | None = None,
               flag: Callable[[str], bool] | None = None,
               trip_dir: str | None = None,
               run_async: Callable[[Callable[[], None]], None] | None = None,
               clock: Callable[[], float] = time.monotonic) -> None:
    self.backend = backend
    self.available_cameras = tuple(c for c in available_cameras if c in CAMERAS)
    self._on_camera_request_cb = on_camera_request
    self._is_parked = is_parked or (lambda: True)
    self.flag = flag or (lambda name: True)
    self.trip_dir = trip_dir
    self.clock = clock
    self._run_async = run_async or (lambda f: threading.Thread(target=f, daemon=True, name='plp_wifi_join').start())
    self._net = _NetConn(None)
    self._join_lock = threading.Lock()
    self.joins = 0
    self.last_offer_result = ''      # the peer's answer to our last offer (status word only)

  @staticmethod
  def advertised_services(camera: bool) -> tuple[tuple[str, int, int], ...]:
    return (('system', 1, 1), ('net', 1, 1)) + ((('perception', 1, 1),) if camera else ())

  @property
  def peer_wifi(self) -> PeerWifi | None:
    return self._net.peer_wifi

  @peer_wifi.setter
  def peer_wifi(self, v: PeerWifi | None) -> None:
    self._net.peer_wifi = v

  @property
  def seal(self) -> NetSeal | None:
    return self._net.seal

  def can_join(self) -> str:
    return 'auto' if self.flag(FLAG_WIFI_SHARE) else 'none'

  def attach(self, session: PlpSession, link: str) -> None:
    session.on('net.wifi_state', self._on_wifi_state)
    session.on('net.wifi_ask', self._on_wifi_ask)
    if link == 'ble':
      self._net = _NetConn(session)        # a new BLE connection: new key, nothing offered or tried yet
      session.on('net.key', lambda m: self._on_key(session, m))
      session.on('net.wifi_offer', lambda m: self._on_wifi_offer(session, m))
      session.on('net.wifi_result', self._on_wifi_result)
    else:
      for name in ('net.key', 'net.wifi_offer', 'net.wifi_result'):
        session.on(name, self._refuse_insecure)
      if self.trip_dir is not None:
        session.on('system.trip_list', self._on_trip_list)
        session.on('system.trip_chunk', self._on_trip_chunk)
    if self.available_cameras and self._on_camera_request_cb is not None:
      session.on('perception.camera_request', self._on_camera_request)

  # ---- inbound ----
  def _on_wifi_state(self, m: Message) -> None:
    try:
      self._net.peer_wifi = parse_wifi_state(m.payload)
    except (ValueError, UnicodeDecodeError, json.JSONDecodeError):
      self._net.peer_wifi = None
    return None

  def _on_wifi_ask(self, m: Message) -> None:
    try:
      r = json.loads(m.payload.decode('utf-8')).get('reason')
    except (ValueError, UnicodeDecodeError, AttributeError):
      r = None
    self._net.ask = r if r in ('auto', 'driver') else 'auto'
    return None

  def _on_wifi_result(self, m: Message) -> None:
    try:
      st = json.loads(m.payload.decode('utf-8')).get('status')
    except (ValueError, UnicodeDecodeError, AttributeError):
      st = None
    self.last_offer_result = st if st in RESULTS else 'failed'
    return None

  @staticmethod
  def _refuse_insecure(m: Message) -> Message | None:
    if m.kind != registry.KIND_REQUEST:
      return None
    return dispatch.error_reply(m, dispatch.ERR_UNSUPPORTED, 'net secrets are accepted over BLE only')

  def _on_key(self, session: PlpSession, m: Message) -> Message | None:
    if m.kind not in (registry.KIND_REQUEST, registry.KIND_RESPONSE):
      return None
    net = self._net
    if net.session is not session:
      return None
    try:
      body = json.loads(m.payload.decode('utf-8'))
      seal, pub = NetSeal.derive(net.own, ROLE_DEVICE, body)
    except (SealError, ValueError, UnicodeDecodeError):
      return dispatch.error_reply(m, dispatch.ERR_BAD_PAYLOAD, 'net.key: bad key') if m.kind == registry.KIND_REQUEST else None
    if pub != net.peer_pub:                 # same pub: nothing changes; new pub: the peer restarted its session
      if net.peer_pub is not None:
        net.offered.clear()                 # a restarted NavPilot gets our offers again
        net.ask = None
      net.seal, net.peer_pub = seal, pub
    if m.kind == registry.KIND_REQUEST:
      return _reply(m, _NET_KEY, net.own.body(), CH_CONTROL)
    return None

  def _on_wifi_offer(self, session: PlpSession, m: Message) -> Message | None:
    if m.kind == registry.KIND_RESPONSE:          # the phone's answer to our own offer
      try:
        st = json.loads(m.payload.decode('utf-8')).get('status')
      except (ValueError, UnicodeDecodeError, AttributeError):
        st = None
      self.last_offer_result = st if st in RESULTS else 'failed'
      return None
    if m.kind != registry.KIND_REQUEST:
      return None
    if not self.flag(FLAG_WIFI_SHARE):
      return _reply(m, _WIFI_OFFER, {'status': 'declined'})
    net = self._net
    if net.session is not session or net.seal is None:
      return _reply(m, _WIFI_OFFER, {'status': 'failed'})       # no net.key on this connection yet
    try:
      body = json.loads(m.payload.decode('utf-8'))
      cred = parse_offer(net.seal.open('wifi_offer', body.get('secret') if isinstance(body, dict) else None))
    except (SealError, ValueError, UnicodeDecodeError) as e:
      logger.warning('%s', e)                                    # SealError/ValueError texts never hold a secret
      return _reply(m, _WIFI_OFFER, {'status': 'failed'})
    why = decide_join(self.backend.state(), cred, net.tried)
    if why is not None:
      logger.info('wifi_offer declined: %s', why)
      return _reply(m, _WIFI_OFFER, {'status': 'declined'})
    net.tried.add(cred.ssid)

    def work() -> None:
      status = 'failed'
      try:
        with self._join_lock:              # one join at a time; check again inside: an earlier join may have connected us
          if decide_join(self.backend.state(), cred, set()) is not None:
            status = 'declined'
          else:
            ok, _why = self.backend.join(cred)
            self.joins += int(ok)
            status = 'joined' if ok else 'failed'
      except Exception:
        logger.warning('wifi_offer: join failed')       # never the exception text: it may echo the command
      session.send(_reply(m, _WIFI_OFFER, {'status': status}))
    self._run_async(work)                          # nmcli can take 25 s; never hold the BLE dispatch
    return None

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

  def ensure_key(self, ble_session: PlpSession | None) -> bool:
    """Send our own `net.key` request once per BLE connection (NavPilot may send first; both orders agree)."""
    net = self._net
    if net.session is not ble_session or net.key_sent or net.seal is not None or not self._negotiated(ble_session, 'net'):
      return False
    assert ble_session is not None
    net.key_sent = True
    ble_session.send(Message(registry.KIND_REQUEST, _NET_KEY.service, _NET_KEY.message,
                             json.dumps(net.own.body(), separators=(',', ':')).encode(), CH_CONTROL, ENC_JSON,
                             secrets.randbelow(0xFFFF) + 1))
    return True

  def send_wifi_status(self, session: PlpSession | None, state: WifiState) -> bool:
    if not self._negotiated(session, 'net'):
      return False
    assert session is not None
    session.send(_notify(_WIFI_STATE, state.public(self.flag(FLAG_WIFI_SHARE), self.can_join())))
    return True

  def maybe_offer_share(self, ble_session: PlpSession | None, state: WifiState) -> bool:
    """Offer our network to NavPilot once per connection when it has none (or when it asks). BLE only, sealed."""
    net = self._net
    if not self.flag(FLAG_WIFI_SHARE) or net.session is not ble_session or net.seal is None or \
       not self._negotiated(ble_session, 'net'):
      return False
    reason = net.ask or 'auto'
    if net.ask:            # NavPilot asked us to offer now (once more, even if offered before)
      eligible = state.connected and not state.is_hotspot and bool(state.ssid) and state.security in SECURITY
    else:
      eligible = should_offer(state, net.peer_wifi, net.offered)
    if not eligible:
      return False
    net.ask = None
    net.offered.add(state.ssid)
    cred = self.backend.secret_for(state.ssid)
    if cred is None:
      return False
    body = WifiCredential(cred.ssid, cred.psk, cred.security, cred.hidden, metered=state.metered,
                          internet=state.internet, source='saved', reason=reason).sealed_body()
    assert ble_session is not None
    ble_session.send(Message(registry.KIND_REQUEST, _WIFI_OFFER.service, _WIFI_OFFER.message,
                             json.dumps({'secret': net.seal.seal('wifi_offer', body)}, separators=(',', ':')).encode(),
                             CH_INTERACTIVE, ENC_JSON, secrets.randbelow(0xFFFF) + 1))
    return True

  def send_lan_offer(self, ble_session: PlpSession | None, ip: str, token: bytes, *, video: bool,
                     cert_sha256: str, ttl_ms: int = LAN_TTL_MS) -> bool:
    net = self._net
    if net.session is not ble_session or net.seal is None or not self._negotiated(ble_session, 'net') or not ip or \
       len(cert_sha256) != 64:
      return False
    body = {'ip': ip, 'port': LAN_PORT, 'videoPort': VIDEO_PORT if video else 0, 'certSha256': cert_sha256,
            'cameras': list(self.available_cameras) if video else [], 'ttlMs': int(ttl_ms), 'token': token.hex()}
    assert ble_session is not None
    ble_session.send(_notify(_LAN_OFFER, {'secret': net.seal.seal('lan_offer', body)}))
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


def _reply(m: Message, d: registry.MessageDef, body: dict, channel: int | None = None) -> Message:
  return Message(registry.KIND_RESPONSE, d.service, d.message, json.dumps(body, separators=(',', ':')).encode(),
                 m.channel if channel is None else channel, ENC_JSON, m.request_id)
