"""Wi-Fi share, LAN link, camera view and scene stream to NavPilot (owner request 2026-12-30)."""
import json
import socket
import time
from types import SimpleNamespace as NS

import pytest

from exopilot.system.plp import registry as R
from exopilot.system.plp.channel import Message
from exopilot.system.plp.frame import CH_INTERACTIVE, ENC_JSON
from exopilot.system.plp.hello import Hello
from exopilot.system.plp.lan import LanPLP
from exopilot.system.plp.link_share import LinkShare, WifiCredential, WifiState, parse_wifi_share, should_offer
from exopilot.system.plp.scene import build_scene
from exopilot.system.plp.session import PlpSession

SECRET = 'correct horse battery'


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
    self._state = WifiState(connected=True, ssid=cred.ssid, ip='10.0.0.5')
    return True, ''


def _pair(share: LinkShare, link: str = 'ble'):
  box = {}
  svcs = (('core', 1, 1), ('system', 1, 1), ('perception', 1, 1))
  phone = PlpSession(Hello(services=svcs, max_payload=4096, link=link, payload_crc=False), lambda b: box['d'].feed(b), role='phone')
  dev = PlpSession(Hello(services=svcs, max_payload=4096, link=link, payload_crc=False), lambda b: box['p'].feed(b), role='device')
  share.attach(dev, link)
  box['p'], box['d'] = phone, dev
  phone.hello_request()
  return phone, dev


def _share_msg(body: dict, rid: int = 9) -> Message:
  d = R.BY_NAME['system.wifi_share']
  return Message(R.KIND_REQUEST, d.service, d.message, json.dumps(body).encode(), CH_INTERACTIVE, ENC_JSON, rid)


def test_parse_validates_and_never_shows_the_secret():
  c = parse_wifi_share(json.dumps({'ssid': 'Home', 'psk': SECRET}).encode())
  assert c.security == 'wpa2' and SECRET not in repr(c)
  for bad in ({'ssid': '', 'psk': SECRET}, {'ssid': 'x' * 33, 'psk': SECRET}, {'ssid': 'H', 'psk': 'short'},
              {'ssid': 'H', 'psk': SECRET, 'security': 'wep'}, {'ssid': 'H', 'psk': 'x', 'security': 'open'}):
    with pytest.raises(ValueError) as e:
      parse_wifi_share(json.dumps(bad).encode())
    assert SECRET not in str(e.value)


def test_ble_share_joins_only_when_disconnected_and_only_once():
  wifi = FakeWifi()
  share = LinkShare(wifi)
  phone, _ = _pair(share)
  got = []
  phone.on('system.wifi_share', got.append)
  phone.send(_share_msg({'ssid': 'Home', 'psk': SECRET}))
  assert json.loads(got[-1].payload) == {'ok': True, 'reason': ''} and wifi.joined[0].ssid == 'Home'
  phone.send(_share_msg({'ssid': 'Cafe', 'psk': SECRET}, 10))     # now connected: never replace a network
  assert json.loads(got[-1].payload) == {'ok': False, 'reason': 'already_connected'} and len(wifi.joined) == 1


def test_share_over_lan_is_refused():
  wifi = FakeWifi()
  phone, _ = _pair(LinkShare(wifi), link='tcp')
  errs = []
  phone.on('system.wifi_share', errs.append)
  phone.send(_share_msg({'ssid': 'Home', 'psk': SECRET}))
  assert not wifi.joined and errs and errs[-1].kind == R.KIND_ERROR


def test_offer_sends_our_network_once_when_phone_has_none():
  home = WifiState(connected=True, ssid='Home', ip='10.0.0.2')
  wifi = FakeWifi(home, WifiCredential('Home', SECRET))
  share = LinkShare(wifi)
  phone, dev = _pair(share)
  got = []
  phone.on('system.wifi_share', got.append)
  assert not share.maybe_offer_share(dev, home)                  # peer state unknown yet
  share.peer_wifi = WifiState(connected=False)
  assert share.maybe_offer_share(dev, home)
  assert json.loads(got[-1].payload)['psk'] == SECRET
  assert not share.maybe_offer_share(dev, home)                  # once per BLE session
  assert not should_offer(WifiState(connected=True, ssid='Hot', is_hotspot=True), WifiState(), set())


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


def test_lan_needs_the_token_before_any_plp_byte():
  token = b'\x11' * 16
  setups = []
  lan = LanPLP(Hello(services=(('core', 1, 1),), link='tcp', payload_crc=False), setups.append, lambda: token, port=0)
  lan.serve_on('127.0.0.1')
  try:
    port = lan.bound_port
    bad = socket.create_connection(('127.0.0.1', port), timeout=2)
    bad.sendall(b'\x00' * 16)
    bad.settimeout(2)
    assert bad.recv(10) == b''                                   # dropped
    good = socket.create_connection(('127.0.0.1', port), timeout=2)
    good.sendall(token)
    for _ in range(50):
      if setups:
        break
      time.sleep(0.02)
    assert len(setups) == 1
    good.close()
    bad.close()
  finally:
    lan.stop()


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


def test_link_runner_offers_lan_only_over_ble_and_rotates_token(monkeypatch):
  from openpilot.system.bluetoothd.link_runner import TOKEN_GRACE_S, LinkRunner
  wifi = FakeWifi(WifiState(connected=True, ssid='Home', ip='127.0.0.1'))
  share = LinkShare(wifi)
  phone, dev = _pair(share)
  offers = []
  phone.on('system.lan_offer', offers.append)
  ble = [dev]
  now = [100.0]
  files = {}
  r = LinkRunner(share, lambda: ble[0], lambda s: None, Hello(link='tcp', payload_crc=False),
                 write_link_file=lambda n, b: files.__setitem__(n, b), clock=lambda: now[0])
  r.lan.port = 0
  try:
    r.step()
    assert offers and json.loads(offers[-1].payload)['token'] == r.token().hex() and files['lan.json']['ip'] == '127.0.0.1'
    first = r.token()
    ble[0] = None
    r.step()
    assert r.token() == first                                     # grace after BLE drops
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
