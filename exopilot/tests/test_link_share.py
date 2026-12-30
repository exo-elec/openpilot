"""Wi-Fi share, LAN link, camera view and scene stream to NavPilot (owner request 2026-12-30)."""
import base64
import json
import socket
import ssl
import time
from pathlib import Path
from types import SimpleNamespace as NS

import pytest

from exopilot.system.plp import registry as R
from exopilot.system.plp.channel import Message
from exopilot.system.plp.frame import CH_INTERACTIVE, ENC_JSON
from exopilot.system.plp.hello import Hello
from exopilot.system.plp.lan import LanPLP
from exopilot.system.plp.link_share import LinkShare, PeerWifi, WifiCredential, WifiState, parse_offer, should_offer
from exopilot.system.plp.net_seal import ROLE_DEVICE, ROLE_NAVPILOT, NetKeyPair, NetSeal, SealError, b64
from exopilot.system.plp.scene import build_scene
from exopilot.system.plp.session import PlpSession

SECRET = 'correct horse battery'
VECTOR = Path(__file__).with_name('fixtures') / 'net_seal_vector.json'   # copied from navpilot packages/plp/test/fixtures


class FakeWifi:
  def __init__(self, state=None, secret=None):
    state = state or WifiState()
    self._state, self._secret, self.joined = state, secret, []

  def state(self):
    return self._state

  def secret_for(self, ssid):
    return self._secret if self._secret and self._secret.ssid == ssid else None

  def join(self, cred):
    self.joined.append(cred)
    self._state = WifiState(connected=True, ssid=cred.ssid, ip='10.0.0.5', security=cred.security)
    return True, ''


SVCS = (('core', 1, 1), ('system', 1, 1), ('net', 1, 1), ('perception', 1, 1))


def _pair(share: LinkShare, link: str = 'ble'):
  box = {}
  phone = PlpSession(Hello(services=SVCS, max_payload=4096, link=link, payload_crc=False), lambda b: box['d'].feed(b), role='phone')
  dev = PlpSession(Hello(services=SVCS, max_payload=4096, link=link, payload_crc=False), lambda b: box['p'].feed(b), role='device')
  share.attach(dev, link)
  box['p'], box['d'] = phone, dev
  phone.hello_request()
  return phone, dev


def _req(name: str, body: dict, rid: int = 9) -> Message:
  d = R.BY_NAME[name]
  return Message(R.KIND_REQUEST, d.service, d.message, json.dumps(body).encode(), CH_INTERACTIVE, ENC_JSON, rid)


def _keyed(share: LinkShare, link: str = 'ble'):
  """Phone and device sessions with net.key exchanged the way NavPilot does it (phone asks first)."""
  phone, dev = _pair(share, link)
  nav = NetKeyPair()
  got = []
  phone.on('net.key', got.append)
  phone.send(_req('net.key', nav.body(), 1))
  seal, _ = NetSeal.derive(nav, ROLE_NAVPILOT, json.loads(got[-1].payload))
  return phone, dev, seal


def _offer(phone, seal, body: dict, rid: int = 9) -> dict:
  got = []
  phone.on('net.wifi_offer', got.append)
  phone.send(_req('net.wifi_offer', {'secret': seal.seal('wifi_offer', body)}, rid))
  return json.loads(got[-1].payload)


def test_seal_matches_navpilots_vector():
  v = json.loads(VECTOR.read_text())
  d = NetKeyPair(base64.b64decode(v['devicePrivate']), base64.b64decode(v['deviceNonce']))
  p = NetKeyPair(base64.b64decode(v['navpilotPrivate']), base64.b64decode(v['navpilotNonce']))
  assert b64(d.public) == v['devicePub'] and b64(p.public) == v['navpilotPub']
  sd, _ = NetSeal.derive(d, ROLE_DEVICE, p.body())
  sp, _ = NetSeal.derive(p, ROLE_NAVPILOT, d.body())
  assert b64(sd.key_bytes()) == v['key'] == b64(sp.key_bytes())
  for case in v['sealed']:
    sender, receiver = (sd, sp) if case['role'] == 'd' else (sp, sd)
    assert sender.seal(case['message'], case['plain'], base64.b64decode(case['box']['n'])) == case['box']
    assert receiver.open(case['message'], case['box']) == case['plain']
  with pytest.raises(SealError):                                       # AAD binds the message name and the sender
    sd.open('lan_offer', v['sealed'][1]['box'])
  with pytest.raises(SealError):
    NetSeal.derive(d, ROLE_DEVICE, {'pub': b64(bytes(32)), 'nonce': b64(bytes(16))})   # weak (all-zero) key


def test_registry_moves_wifi_to_net_and_retires_system_4_to_6():
  for i in (4, 5, 6):
    assert R.MESSAGES[(R.SERVICES['system'], i)].status == 'retired'
  names = {d.name: (d.message, d.direction) for d in R.MESSAGES.values() if d.service_name == 'net'}
  assert R.SERVICES['net'] == 10 and names == {'wifi_state': (1, 'both'), 'key': (2, 'both'), 'wifi_offer': (3, 'both'),
                                               'wifi_result': (4, 'both'), 'wifi_ask': (5, 'both'), 'lan_offer': (6, 'd2p')}


def test_parse_offer_validates_and_never_shows_the_secret():
  c = parse_offer({'ssid': 'Home', 'psk': SECRET})
  assert c.security == 'wpa2' and SECRET not in repr(c)
  assert parse_offer({'ssid': 'Open', 'psk': None, 'security': 'open'}).psk == ''
  for bad in ({'ssid': '', 'psk': SECRET}, {'ssid': 'x' * 33, 'psk': SECRET}, {'ssid': 'H', 'psk': 'short'},
              {'ssid': 'H', 'psk': SECRET, 'security': 'wep'}, {'ssid': 'H', 'psk': 'x', 'security': 'open'}):
    with pytest.raises(ValueError) as e:
      parse_offer(bad)
    assert SECRET not in str(e.value)


def test_key_exchange_both_orders_and_rekey_on_a_new_pub():
  share = LinkShare(FakeWifi())
  phone, dev, seal = _keyed(share)
  assert share.seal.key_bytes() == seal.key_bytes()
  first = share.seal
  nav2 = NetKeyPair()                                                  # NavPilot restarted its PLP session
  got = []
  phone.on('net.key', got.append)
  phone.send(_req('net.key', nav2.body(), 2))
  assert share.seal is not first and NetSeal.derive(nav2, ROLE_NAVPILOT, json.loads(got[-1].payload))[0].key_bytes() == \
    share.seal.key_bytes()
  # device asks first: NavPilot answers with its key, both derive the same key
  share2 = LinkShare(FakeWifi())
  phone2, dev2 = _pair(share2)
  nav = NetKeyPair()
  asked = []
  def answer(m):
    asked.append(json.loads(m.payload))
    phone2.send(Message(R.KIND_RESPONSE, m.service, m.message, json.dumps(nav.body()).encode(), m.channel, ENC_JSON, m.request_id))
  phone2.on('net.key', answer)
  assert share2.ensure_key(dev2) and not share2.ensure_key(dev2)       # once per connection
  assert share2.seal.key_bytes() == NetSeal.derive(nav, ROLE_NAVPILOT, asked[0])[0].key_bytes()


def test_offer_joins_only_when_disconnected_and_only_once(caplog):
  wifi = FakeWifi()
  share = LinkShare(wifi, run_async=lambda f: f())
  phone, _, seal = _keyed(share)
  assert _offer(phone, seal, {'ssid': 'Home', 'psk': SECRET, 'security': 'wpa2', 'metered': True}) == {'status': 'joined'}
  assert wifi.joined[0].ssid == 'Home' and wifi.joined[0].metered
  assert _offer(phone, seal, {'ssid': 'Cafe', 'psk': SECRET}, 10) == {'status': 'declined'}   # never replace a network
  assert len(wifi.joined) == 1
  assert _offer(phone, NetSeal(bytes(32), ROLE_NAVPILOT), {'ssid': 'X', 'psk': SECRET}, 11) == {'status': 'failed'}
  assert SECRET not in caplog.text


def test_offer_refused_when_turned_off_or_before_the_key():
  wifi = FakeWifi()
  share = LinkShare(wifi, flag=lambda n: n != 'NavPilotWifiShare', run_async=lambda f: f())
  phone, _, seal = _keyed(share)
  assert _offer(phone, seal, {'ssid': 'Home', 'psk': SECRET}) == {'status': 'declined'} and not wifi.joined
  share2 = LinkShare(wifi, run_async=lambda f: f())
  phone2, _ = _pair(share2)
  assert _offer(phone2, seal, {'ssid': 'Home', 'psk': SECRET}) == {'status': 'failed'} and not wifi.joined


def test_secrets_over_lan_are_refused():
  wifi = FakeWifi()
  phone, _ = _pair(LinkShare(wifi), link='tcp')
  for name, body in (('net.key', NetKeyPair().body()), ('net.wifi_offer', {'secret': {'n': '', 'c': ''}})):
    errs = []
    phone.on(name, errs.append)
    phone.send(_req(name, body))
    assert errs and errs[-1].kind == R.KIND_ERROR and b'unsupported' in errs[-1].payload
  assert not wifi.joined


def test_we_offer_our_network_sealed_once_unless_asked():
  home = WifiState(connected=True, ssid='Home', ip='10.0.0.2', security='wpa2', metered=True, internet=True)
  wifi = FakeWifi(home, WifiCredential('Home', SECRET))
  share = LinkShare(wifi)
  phone, dev = _pair(share)
  got = []
  phone.on('net.wifi_offer', got.append)
  share.peer_wifi = PeerWifi(connected=False, can_join='auto')
  assert not share.maybe_offer_share(dev, home)                  # no key yet: nothing goes out in clear
  phone2, dev2, seal = _keyed(share)
  phone2.on('net.wifi_offer', got.append)
  assert not share.maybe_offer_share(dev2, home)                  # peer state unknown on this connection
  share.peer_wifi = PeerWifi(connected=False, can_join='none')
  assert not share.maybe_offer_share(dev2, home)                  # peer cannot join
  share.peer_wifi = PeerWifi(connected=False, can_join='auto')
  assert share.maybe_offer_share(dev2, home)
  body = json.loads(got[-1].payload)
  assert set(body) == {'secret'} and SECRET.encode() not in got[-1].payload
  opened = seal.open('wifi_offer', body['secret'])
  assert opened['psk'] == SECRET and opened['metered'] and opened['source'] == 'saved' and opened['reason'] == 'auto'
  assert not share.maybe_offer_share(dev2, home)                  # once per BLE connection
  phone2.send(Message(R.KIND_NOTIFY, 10, 5, b'{"reason":"driver"}', CH_INTERACTIVE, ENC_JSON))    # net.wifi_ask
  assert share.maybe_offer_share(dev2, home)
  assert seal.open('wifi_offer', json.loads(got[-1].payload)['secret'])['reason'] == 'driver'
  assert not should_offer(WifiState(connected=True, ssid='Hot', is_hotspot=True, security='wpa2'),
                          PeerWifi(can_join='auto'), set())        # never our own hotspot


def test_wifi_state_has_every_contract_field():
  st = WifiState(connected=True, ssid='Home', band='5', ip='10.0.0.2', security='wpa3', metered=True, internet=True)
  body = st.public(share_enabled=True, can_join='auto')
  assert set(body) == {'connected', 'ssid', 'bssid', 'band', 'security', 'metered', 'internet', 'hotspot', 'ipv4',
                       'canShare', 'canJoin', 'shareEnabled'}
  assert body['canShare'] and body['ipv4'] == '10.0.0.2' and body['bssid'] is None
  off = WifiState().public(share_enabled=False, can_join='none')
  assert off['ssid'] is None and not off['canShare'] and off['canJoin'] == 'none'


def test_camera_request_side_is_parked_only_and_unknown_camera_refused():
  calls = []
  parked = [False]
  share = LinkShare(FakeWifi(), available_cameras=('side_left', 'side_right'),
                    on_camera_request=lambda c, on, p: (calls.append((c, on)) or {'ok': True, 'reason': ''}),
                    is_parked=lambda: parked[0])
  phone, _ = _pair(share)
  got = []
  phone.on('perception.camera_request', got.append)
  d = R.BY_NAME['perception.camera_request']
  def ask(body, rid):
    phone.send(Message(R.KIND_REQUEST, d.service, d.message, json.dumps(body).encode(), CH_INTERACTIVE, ENC_JSON, rid))
    return json.loads(got[-1].payload)
  assert ask({'camera': 'side_left', 'on': True}, 1)['reason'] == 'parked_only'
  assert ask({'camera': 'rear', 'on': True}, 2)['reason'] == 'no_such_camera'
  parked[0] = True
  assert ask({'camera': 'side_left', 'on': True}, 3)['ok'] and calls == [('side_left', True)]


def _client_ctx(sha: str) -> ssl.SSLContext:
  ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
  ctx.check_hostname = False
  ctx.verify_mode = ssl.CERT_NONE          # NavPilot pins the hash instead; checked below
  return ctx


def _tls_connect(port: int, sha: str) -> ssl.SSLSocket:
  c = _client_ctx(sha).wrap_socket(socket.create_connection(('127.0.0.1', port), timeout=2))
  import hashlib
  assert hashlib.sha256(c.getpeercert(binary_form=True)).hexdigest() == sha
  return c


def test_lan_is_tls_and_needs_the_token_before_any_plp_byte(tmp_path):
  from exopilot.system.plp import lan_tls
  ctx, sha = lan_tls.ensure_cert(str(tmp_path))
  token = b'\x11' * 16
  setups = []
  lan = LanPLP(Hello(services=(('core', 1, 1),), link='tcp', payload_crc=False), setups.append, lambda: token, port=0,
               tls=lambda: ctx)
  lan.serve_on('127.0.0.1')
  try:
    port = lan.bound_port
    plain = socket.create_connection(('127.0.0.1', port), timeout=2)    # no TLS: never served
    plain.sendall(token + b'\x00' * 64)
    plain.settimeout(2)
    try:
      reply = plain.recv(64)
    except OSError:
      reply = b''
    assert reply == b'' or reply[0] == 0x15                       # closed, at most a TLS alert; never PLP
    bad = _tls_connect(port, sha)
    bad.sendall(b'\x00' * 16)
    bad.settimeout(2)
    try:
      assert bad.recv(10) == b''                                  # dropped
    except OSError:
      pass
    assert not setups
    good = _tls_connect(port, sha)
    good.sendall(token)
    for _ in range(100):
      if setups:
        break
      time.sleep(0.02)
    assert len(setups) == 1
    good.sendall(b'\x00')                                         # reads and writes share the SSL object safely
    good.close()
    bad.close()
    plain.close()
  finally:
    lan.stop()


def test_lan_cert_is_kept_and_remade_when_broken(tmp_path):
  import os
  from exopilot.system.plp import lan_tls
  _, sha = lan_tls.ensure_cert(str(tmp_path))
  assert lan_tls.ensure_cert(str(tmp_path))[1] == sha == lan_tls.load_context(str(tmp_path))[1]
  assert oct(os.stat(tmp_path / lan_tls.KEY_FILE).st_mode & 0o777) == '0o600'
  (tmp_path / lan_tls.CERT_FILE).write_bytes(b'-----BEGIN CERT')       # half-written by a power cut
  _, sha2 = lan_tls.ensure_cert(str(tmp_path))
  assert len(sha2) == 64 and sha2 != sha


def test_scene_flips_left_frames_to_right_once():
  lane = NS(x=[float(i) for i in range(33)], y=[0.5] * 33)
  model = NS(laneLines=[lane] * 4, laneLineProbs=[0.1, 0.9, 0.8, 0.1], roadEdges=[lane] * 2, position=lane,
             action=NS(desiredCurvature=0.01))
  lead = NS(status=True, dRel=30.0, yRel=1.5, vRel=-2.0)
  rs = NS(leadOne=lead, leadTwo=NS(status=False))
  side = NS(detections=[NS(x=-5.0, y=3.0, trackId=4, className='car', vx=1.0)])
  r4 = NS(objects=[NS(isStatic=False, rangM=10.0, azimuth=90.0, trackId=7, vRel=0.0)])
  s = build_scene(model=model, radar_state=rs, side=side, radar4d=r4, car_state=NS(vEgo=20.0, steeringAngleDeg=-3.0))
  by_id = {a['id']: a for a in s['actors']}
  assert by_id['leadOne']['y'] == -1.5 and by_id['leadOne']['isLead'] and s['leadDistanceM'] == 30.0
  assert 's4' not in by_id                                        # side cameras never place a car
  assert by_id['r7']['y'] == -10.0                                # azimuth +90 = left
  assert s['laneLines'][0][0] == [0.0, 0.5] and s['pathCurvature'] == 0.5 and s['rightLaneProb'] == 0.8
  compact = build_scene(model=model, radar_state=rs, compact=True)
  assert 'laneLines' not in compact and 'path' not in compact and compact['actors']


def test_camstream_trigger_and_frame_header():
  from openpilot.system.camstreamd.camstreamd import HOLD_S, Trigger, pack_frame, unpack_header
  t = Trigger(('side_left', 'side_right', 'rear'))
  assert t.update(0.0, True, False, False, None) == ('side_left', 'blinker')
  assert t.update(0.0 + HOLD_S / 2, False, False, False, None) == ('side_left', 'blinker')   # held
  assert t.update(0.0 + HOLD_S + 0.1, False, False, False, None) == (None, '')
  assert t.update(5.0, True, False, True, None) == ('rear', 'reverse')                      # reverse wins
  nside = Trigger(('rear',))
  assert nside.update(0.0, True, False, False, None) == (None, '')                          # no side camera here
  from openpilot.system.camstreamd.camstreamd import front_order
  s = Trigger(('side_left', 'rear', 'road', 'stereo_left'))
  assert s.update(0.0, False, False, False, ('front', True, 0.0)) == ('front', 'request')
  assert [front_order(s.available, i) for i in range(3)] == ['road', 'stereo_left', 'road']   # never side or rear
  assert front_order(('side_left', 'rear'), 0) is None
  raw = pack_frame('rear', 1234, b'jpeg')
  assert unpack_header(raw) == ('rear', True, 1234, 4) and raw[16:] == b'jpeg'


def test_link_runner_offers_lan_sealed_only_over_ble_and_rotates_token(tmp_path):
  from openpilot.system.bluetoothd.link_runner import OFFER_RESEND_S, TOKEN_GRACE_S, LinkRunner
  wifi = FakeWifi(WifiState(connected=True, ssid='Home', ip='127.0.0.1', security='wpa2'))
  share = LinkShare(wifi, available_cameras=('rear',), on_camera_request=lambda c, on, p: {'ok': True, 'reason': ''})
  phone, dev = _pair(share)
  offers = []
  phone.on('net.lan_offer', offers.append)
  ble = [dev]
  now = [100.0]
  files = {}
  r = LinkRunner(share, lambda: ble[0], lambda s: None, Hello(link='tcp', payload_crc=False),
                 write_link_file=lambda n, b: files.__setitem__(n, b), clock=lambda: now[0], cert_dir=str(tmp_path))
  r.lan.port = 0
  try:
    r.step()
    assert not offers                                              # no net.key yet: the offer waits
    nav = NetKeyPair()
    phone.send(_req('net.key', nav.body(), 3))
    seal, _ = NetSeal.derive(nav, ROLE_NAVPILOT, share._net.own.body())
    r.step()
    o = seal.open('lan_offer', json.loads(offers[-1].payload)['secret'])
    assert o['token'] == r.token().hex() and o['ip'] == '127.0.0.1' and o['port'] == 5601 and o['videoPort'] == 5602
    assert o['certSha256'] == files['lan.json']['certSha256'] and len(o['certSha256']) == 64
    assert o['cameras'] == ['rear'] and o['ttlMs'] == 600_000
    n = len(offers)
    r.step()
    assert len(offers) == n                                        # unchanged: not resent at once
    now[0] += OFFER_RESEND_S + 1
    r.step()
    assert len(offers) == n + 1                                    # fresh ttlMs well before it runs out
    first = r.token()
    ble[0] = None
    r.step()
    assert r.token() == first                                      # grace after BLE drops
    now[0] += TOKEN_GRACE_S + 1
    assert r.token() is None
  finally:
    r.stop()


def test_tracks_keep_one_id_from_front_to_beside_and_side_camera_only_confirms():
  from exopilot.system.plp.scene_tracks import STALE_S, Measurement, SceneTracker
  tr = SceneTracker()
  tr.update(0.0, [Measurement(8.0, -3.2, -2.0, source='lead')], front_dets=[(8.0, -3.2, 'truck', (0.3, 0.5, 0.1, 0.1))])
  first = tr.actors(0.0)[0]
  assert first['class'] == 'truck' and first['kind'] == 'truck' and tr.colour_wanted()
  tr.set_colour(tr.tracks[0].id, 'red')
  # the car slows relative to us and moves beside us: now only CornerPilot radar sees it
  tr.update(0.5, [Measurement(7.2, -3.3, -2.0, source='radar')], side_confirm=[(6.0, -3.0)])
  a = tr.actors(0.5)[0]
  assert a['id'] == first['id'] and a['source'] == 'radar' and a['class'] == 'truck' and a['colour'] == 'red'
  assert a['cameraConfirmed'] and a['confidence'] > first['confidence']
  tr.update(0.6, [], side_confirm=[(0.0, 3.0)])                   # a side-camera hit alone makes no track
  assert len(tr.tracks) == 1
  tr.update(0.5 + STALE_S + 0.1, [])
  assert tr.tracks == []                                          # stale: dropped, never kept as clear


def test_side_unknown_when_cornerpilot_side_is_silent():
  from exopilot.system.plp.scene import side_unknown
  assert side_unknown(None) == ['left', 'right']
  assert side_unknown(NS(bleCorners=[1, 3])) == ['left']


def test_dominant_colour():
  import numpy as np
  from exopilot.system.plp.scene_tracks import dominant_colour
  red = np.zeros((20, 20, 3), np.uint8)
  red[..., 2] = 200
  white = np.full((20, 20, 3), 235, np.uint8)
  blue = np.zeros((20, 20, 3), np.uint8)
  blue[..., 0] = 180
  assert dominant_colour(red) == 'red' and dominant_colour(white) == 'white' and dominant_colour(blue) == 'blue'
  assert dominant_colour(np.full((20, 20, 3), 20, np.uint8)) == 'black'


def test_trip_log_survives_a_cut_and_serves_chunks(tmp_path):
  import gzip
  import zlib
  from exopilot.system.plp.trip_log import TripLog, list_trips, read_chunk
  now = [0.0]
  log = TripLog(str(tmp_path), clock=lambda: now[0])
  for i in range(20):
    now[0] = i * 0.3
    log.add({'vEgo': i})
  log._f.flush()            # what a periodic flush leaves on disk; then the power goes (no close)
  name = list_trips(str(tmp_path))[0]['name']
  raw = (tmp_path / name).read_bytes()
  text = zlib.decompressobj(31).decompress(raw).decode()
  lines = [json.loads(x) for x in text.splitlines() if x]
  assert lines[0]['format'] == 'eop-scene-log' and lines[-1]['scene']['vEgo'] == 19
  first = read_chunk(name, 0, str(tmp_path))
  assert first['offset'] == 0 and first['data']
  with pytest.raises(ValueError):
    read_chunk('../etc/passwd', 0, str(tmp_path))
  log.close()
  with gzip.open(tmp_path / name, 'rt') as f:
    assert sum(1 for _ in f) == 21


def test_two_offers_in_flight_never_replace_the_first_join():
  wifi = FakeWifi()
  pending = []
  share = LinkShare(wifi, run_async=pending.append)          # both offers pass the first check before either joins
  phone, _, seal = _keyed(share)
  got = []
  phone.on('net.wifi_offer', got.append)
  for rid, ssid in ((20, 'Home'), (21, 'Cafe')):
    phone.send(_req('net.wifi_offer', {'secret': seal.seal('wifi_offer', {'ssid': ssid, 'psk': SECRET})}, rid))
  for f in pending:
    f()
  assert [json.loads(m.payload)['status'] for m in got] == ['joined', 'declined'] and len(wifi.joined) == 1


def test_lan_offer_follows_a_new_navpilot_key_and_the_camera_toggle(tmp_path):
  from openpilot.system.bluetoothd.link_runner import LinkRunner
  wifi = FakeWifi(WifiState(connected=True, ssid='Home', ip='127.0.0.1', security='wpa2'))
  flags = {'NavPilotCameraView': False}
  share = LinkShare(wifi, available_cameras=('rear',), on_camera_request=lambda c, on, p: {'ok': True, 'reason': ''},
                    flag=lambda n: flags.get(n, True))
  phone, dev, seal = _keyed(share)
  offers = []
  phone.on('net.lan_offer', offers.append)
  r = LinkRunner(share, lambda: dev, lambda s: None, Hello(link='tcp', payload_crc=False), clock=lambda: 0.0,
                 cert_dir=str(tmp_path))
  r.lan.port = 0
  try:
    r.step()
    o = seal.open('lan_offer', json.loads(offers[-1].payload)['secret'])
    assert o['videoPort'] == 0 and o['cameras'] == []           # camera view off: no video port advertised
    nav2 = NetKeyPair()                                          # NavPilot restarted its session on the same BLE link
    got = []
    phone.on('net.key', got.append)
    phone.send(_req('net.key', nav2.body(), 4))
    seal2, _ = NetSeal.derive(nav2, ROLE_NAVPILOT, json.loads(got[-1].payload))
    r.step()
    assert seal2.open('lan_offer', json.loads(offers[-1].payload)['secret'])['token'] == o['token']
  finally:
    r.stop()
