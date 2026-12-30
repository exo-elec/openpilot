"""openpilot's rows of the NavPilot feature x state matrix (docs/eop/NAVPILOT_STATE_MATRIX.md, owner 2026-12-30).

Driving stays fully normal in every row: the link never publishes what a driving process reads, and every
NavPilot input that does reach driving expires on its own.
"""
import ast
import json
from pathlib import Path

import pytest

from exopilot.system.plp import registry as R
from exopilot.system.plp.channel import Message
from exopilot.system.plp.frame import CH_INTERACTIVE, ENC_JSON
from exopilot.system.plp.hello import Hello
from exopilot.system.plp.link_share import (FLAG_CAMERA_VIEW, FLAG_LAN_LINK, FLAG_TRIP_LOG, FLAG_WIFI_SHARE, LinkShare,
                                            WifiCredential, WifiState)
from exopilot.system.plp.net_seal import ROLE_NAVPILOT, NetKeyPair, NetSeal
from exopilot.system.plp.session import PlpSession

ROOT = Path(__file__).resolve().parents[2]
SECRET = 'correct horse battery'
SVCS = (('core', 1, 1), ('system', 1, 1), ('net', 1, 1), ('perception', 1, 1))
HOME = WifiState(connected=True, ssid='Home', ip='127.0.0.1', security='wpa2', internet=True)


class Wifi:
  def __init__(self, state=None):
    self._state, self.joined = state or WifiState(), []

  def state(self):
    return self._state

  def secret_for(self, ssid):
    return WifiCredential(ssid, SECRET) if ssid == self._state.ssid else None

  def join(self, cred):
    self.joined.append(cred.ssid)
    return True, ''


def _pair(share, link='ble'):
  box = {}
  phone = PlpSession(Hello(services=SVCS, max_payload=4096, link=link, payload_crc=False), lambda b: box['d'].feed(b), role='phone')
  dev = PlpSession(Hello(services=SVCS, max_payload=4096, link=link, payload_crc=False), lambda b: box['p'].feed(b), role='device')
  share.attach(dev, link)
  box['p'], box['d'] = phone, dev
  phone.hello_request()
  return phone, dev


def _req(name, body, rid=7):
  d = R.BY_NAME[name]
  return Message(R.KIND_REQUEST, d.service, d.message, json.dumps(body).encode(), CH_INTERACTIVE, ENC_JSON, rid)


def _notify(name, body):
  d = R.BY_NAME[name]
  return Message(R.KIND_NOTIFY, d.service, d.message, json.dumps(body).encode(), CH_INTERACTIVE, ENC_JSON)


def _key(phone, share):
  nav = NetKeyPair()
  got = []
  phone.on('net.key', got.append)
  phone.send(_req('net.key', nav.body(), 1))
  return NetSeal.derive(nav, ROLE_NAVPILOT, json.loads(got[-1].payload))[0]


def _runner(share, ble, tmp_path, files=None):
  from openpilot.system.bluetoothd.link_runner import LinkRunner
  r = LinkRunner(share, lambda: ble[0], lambda s: None, Hello(link='tcp', payload_crc=False),
                 write_link_file=(lambda n, b: files.__setitem__(n, b)) if files is not None else None,
                 clock=lambda: 0.0, cert_dir=str(tmp_path))
  r.lan.port = 0
  return r


# ---- M-iso: the link never publishes what driving reads -------------------------------------------------
LINK_MODULES = ['exopilot/system/plp/link_share.py', 'exopilot/system/plp/net_seal.py', 'exopilot/system/plp/lan.py',
                'exopilot/system/plp/lan_tls.py', 'exopilot/system/plp/wifi_nm.py', 'exopilot/system/plp/trip_log.py',
                'exopilot/system/plp/scene.py', 'exopilot/system/plp/scene_tracks.py', 'system/bluetoothd/link_runner.py',
                'system/camstreamd/camstreamd.py']


@pytest.mark.parametrize('path', LINK_MODULES)
def test_link_modules_publish_nothing_and_write_no_params(path):
  tree = ast.parse((ROOT / path).read_text())
  for node in ast.walk(tree):
    if isinstance(node, ast.Call):
      f = node.func
      name = f.attr if isinstance(f, ast.Attribute) else getattr(f, 'id', '')
      assert name not in ('PubMaster', 'pub_sock', 'put', 'put_bool', 'put_nonblocking', 'put_bool_nonblocking'), \
        f'{path}:{node.lineno} {name}: the NavPilot link must not publish or write Params'


# ---- M-absent / boot order: no phone ---------------------------------------------------------------------
def test_navpilot_absent_or_not_yet_booted_does_nothing(tmp_path):
  wifi = Wifi(HOME)
  share = LinkShare(wifi)
  files = {}
  r = _runner(share, [None], tmp_path, files)
  try:
    for _ in range(3):
      r.step()
    assert r.token() is None and not wifi.joined
    assert files['lan.json']['token'] == ''          # the port (if open) has no token: every connection is dropped
  finally:
    r.stop()


def test_boot_order_phone_after_openpilot_gets_the_full_flow(tmp_path):
  share = LinkShare(Wifi(HOME))
  ble = [None]
  r = _runner(share, ble, tmp_path)
  try:
    r.step()                                         # openpilot first, nobody there
    phone, dev = _pair(share)                        # T-Box boots later and connects
    offers = []
    phone.on('net.lan_offer', offers.append)
    ble[0] = dev
    seal = _key(phone, share)
    r.step()
    assert seal.open('lan_offer', json.loads(offers[-1].payload)['secret'])['token'] == r.token().hex()
  finally:
    r.stop()


# ---- M-ble-only / M-lan-down -----------------------------------------------------------------------------
def test_ble_only_keeps_the_lan_closed_and_sends_no_offer(tmp_path):
  wifi = Wifi(WifiState())                           # no Wi-Fi on openpilot
  share = LinkShare(wifi)
  phone, dev = _pair(share)
  states, offers = [], []
  phone.on('net.wifi_state', states.append)
  phone.on('net.lan_offer', offers.append)
  _key(phone, share)
  r = _runner(share, [dev], tmp_path)
  try:
    r.step()
    assert json.loads(states[-1].payload)['connected'] is False and not offers and r.lan.bind_addr == ''
  finally:
    r.stop()


def test_lan_down_mid_drive_closes_the_port_and_keeps_ble(tmp_path):
  wifi = Wifi(HOME)
  share = LinkShare(wifi)
  phone, dev = _pair(share)
  _key(phone, share)
  r = _runner(share, [dev], tmp_path)
  try:
    r.step()
    assert r.lan.bind_addr == '127.0.0.1'
    wifi._state = WifiState()                        # hotspot gone
    r.step()
    assert r.lan.bind_addr == '' and r.token() is not None     # BLE still up: same token for when the LAN returns
  finally:
    r.stop()


def test_scene_goes_lan_first_then_ble_and_the_trip_log_has_its_own_toggle():
  from openpilot.system.bluetoothd.link_runner import scene_route
  lan, ble = object(), object()
  assert scene_route(lan, ble, True, True, True) == (lan, None, True)
  assert scene_route(None, ble, True, True, True) == (None, ble, True)       # LAN down: BLE compact
  assert scene_route(lan, ble, False, True, True) == (None, None, True)      # reality view off: still record
  assert scene_route(None, None, True, False, True) == (None, None, False)   # NavPilot absent, trip log off


# ---- M-toggles -------------------------------------------------------------------------------------------
def test_openpilot_toggles_off_turn_each_feature_off(tmp_path):
  flags = {FLAG_WIFI_SHARE: False, FLAG_LAN_LINK: False, FLAG_CAMERA_VIEW: False, FLAG_TRIP_LOG: False}
  wifi = Wifi(WifiState())
  share = LinkShare(wifi, flag=lambda n: flags.get(n, True), trip_dir=str(tmp_path), run_async=lambda f: f())
  phone, dev = _pair(share)
  seal = _key(phone, share)
  got = []
  phone.on('net.wifi_offer', got.append)
  phone.send(_req('net.wifi_offer', {'secret': seal.seal('wifi_offer', {'ssid': 'Box', 'psk': SECRET})}, 3))
  assert json.loads(got[-1].payload) == {'status': 'declined'} and not wifi.joined
  wifi._state = HOME
  phone.send(_notify('net.wifi_state', {'connected': False, 'canJoin': 'auto'}))
  assert not share.maybe_offer_share(dev, HOME)       # share off: we never offer either
  states = []
  phone.on('net.wifi_state', states.append)
  share.send_wifi_status(dev, HOME)
  assert json.loads(states[-1].payload)['canJoin'] == 'none' and json.loads(states[-1].payload)['shareEnabled'] is False
  r = _runner(share, [dev], tmp_path)
  try:
    r.step()
    assert r.lan.bind_addr == ''                       # LAN link off: no port
  finally:
    r.stop()
  lan_phone, _ = _pair(share, 'tcp')
  trips = []
  lan_phone.on('system.trip_list', trips.append)
  lan_phone.send(_req('system.trip_list', {}, 4))
  assert json.loads(trips[-1].payload) == {'trips': []}


def test_navpilot_side_switch_off_means_we_do_not_offer():
  share = LinkShare(Wifi(HOME))
  phone, dev = _pair(share)
  _key(phone, share)
  phone.send(_notify('net.wifi_state', {'connected': False, 'canJoin': 'none', 'shareEnabled': False}))
  assert not share.maybe_offer_share(dev, HOME)


def test_navpilot_restart_gets_a_new_key_and_offers_again():
  share = LinkShare(Wifi(HOME))
  phone, dev = _pair(share)
  _key(phone, share)
  phone.send(_notify('net.wifi_state', {'connected': False, 'canJoin': 'auto'}))
  assert share.maybe_offer_share(dev, HOME) and not share.maybe_offer_share(dev, HOME)
  _key(phone, share)                                 # new pub on the same link
  phone.send(_notify('net.wifi_state', {'connected': False, 'canJoin': 'auto'}))
  assert share.maybe_offer_share(dev, HOME)
  phone2, dev2 = _pair(share)                        # BLE reconnect: a fresh connection
  assert not share.maybe_offer_share(dev2, HOME)     # nothing before its own key


# ---- M-adaptd: vehicle data from NavPilot expires to the default profile ---------------------------------
def test_adaptd_without_navpilot_uses_the_default_profile(monkeypatch):
  from types import SimpleNamespace as NS
  import exopilot.selfdrive.adaptd.adaptd as A
  published = []
  d = A.AdaptD.__new__(A.AdaptD)
  d.sm = NS(update=lambda t: None, updated={'vehicleData': False})
  d._enabled, d._last_profile, d._last_data_time, d._data_timeout_sec = True, None, 0.0, 5.0
  d.computer = None
  monkeypatch.setattr(d, '_refresh_params', lambda: None, raising=False)
  monkeypatch.setattr(d, '_publish_profile', published.append, raising=False)
  d.update()
  assert published[-1].reason_code == 'waiting'
  d._last_profile = published[-1]
  d._last_data_time = -1e9                           # NavPilot went away long ago
  d.update()
  assert published[-1].reason_code == 'data_timeout'


# ---- M-uplink: the T-Box SIM hotspot as openpilot's internet, no modem needed ----------------------------
def test_uplink_prefers_the_lowest_metric_and_treats_hotspots_and_cellular_as_metered():
  from openpilot.system.hardware.uplink import default_route_iface, metered_from
  routes = '\n'.join(('default via 192.168.43.1 dev wlan0 proto dhcp metric 600',
                      'default via 10.64.0.1 dev wwan0 proto static metric 700'))
  assert default_route_iface(routes) == 'wlan0'                 # T-Box Wi-Fi wins over our own modem
  assert default_route_iface('default via 10.64.0.1 dev wwan0 metric 700\n') == 'wwan0'
  assert default_route_iface('') == ''                          # no uplink at all (no modem, no Wi-Fi)
  assert metered_from('wlan0', 'yes (guessed)')                  # Android / T-Box hotspot
  assert metered_from('wlan0', 'yes')                            # NavPilot offered it as metered
  assert not metered_from('wlan0', 'no')                         # home Wi-Fi
  assert metered_from('wlan0', 'unknown') and metered_from('wlan0', '')   # unknown is metered
  assert metered_from('wwan0', 'no') and metered_from('', 'no')  # our modem, or no uplink


def test_a_metered_offer_is_saved_metered_and_no_modem_is_fine(monkeypatch):
  from exopilot.system.plp import wifi_nm
  calls = []
  def fake_run(args, stdin=None, timeout=5.0):
    calls.append(args)
    if args[:4] == ['-t', '-f', 'NAME,TYPE,DEVICE', 'connection']:
      return 0, 'TBox-5G:802-11-wireless:wlan0\n'
    return 0, ''
  monkeypatch.setattr(wifi_nm, '_run', fake_run)
  ok, _ = wifi_nm.NmWifi().join(WifiCredential('TBox-5G', SECRET, metered=True))
  assert ok and ['connection', 'modify', 'id', 'TBox-5G', 'connection.metered', 'yes'] in calls
  assert not any(SECRET in ' '.join(a) for a in calls)           # the password goes on stdin only
  from openpilot.system.hardware.rockchip_base import RockchipHardware
  assert RockchipHardware.get_modem_type() in ('unknown', 'quectel_ec25', 'quectel_usb')   # never raises without a modem
