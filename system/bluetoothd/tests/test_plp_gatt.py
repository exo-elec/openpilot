import time

from exopilot.system.plp import frame as F
from exopilot.system.plp import registry as R
from exopilot.system.plp.hello import Hello
from openpilot.system.bluetoothd import plp_gatt


class FakeTx:
  def __init__(self):
    self.sent = []

  def notify_chunk(self, chunk):
    self.sent.append(chunk)
    return True


def connect():
  p = plp_gatt.PlpGATT()
  p._tx = FakeTx()
  p._on_phone_connect()
  return p


def wait(cond):
  for _ in range(200):
    if cond():
      return
    time.sleep(0.01)


def test_hello_over_the_characteristics_and_disconnect_drops_the_session():
  p = connect()
  hello = Hello(services=plp_gatt.SERVICES, link='ble').to_json()
  p._on_write(F.Frame(R.KIND_REQUEST, 0, 1, hello, 0, F.ENC_JSON, 1).encode(), 185)
  wait(lambda: p._tx.sent)
  d = F.FrameDecoder()
  frames = [f for c in p._tx.sent for f in d.feed(c)]
  assert frames[0].kind == R.KIND_RESPONSE and Hello.parse(frames[0].payload).link == 'ble'
  assert p.session.agreed is not None
  p._on_phone_disconnect()
  assert p.session is None


def test_uuids_differ_from_the_ncp_service_and_a_write_before_subscribe_is_ignored():
  from openpilot.system.bluetoothd import ble_gatt
  assert plp_gatt.PLP_SERVICE_UUID != ble_gatt.NUS_SERVICE_UUID
  assert plp_gatt.PLP_APP_PATH != ble_gatt.GATT_APP_PATH
  p = plp_gatt.PlpGATT()
  p._on_write(b'junk', 185)           # no session yet: nothing happens
  assert p.session is None


def test_a_new_subscription_replaces_the_old_session():
  p = connect()
  first = p.session
  p._on_phone_connect()
  assert p.session is not first
  p._on_phone_disconnect()


def test_ble_gatt_companion_handlers_parity_and_usb_superset():
  import json
  from exopilot.system.plp import plpd
  from exopilot.system.plp.channel import Reassembler
  from exopilot.system.plp.companion import CompanionHandlers, build_vehicle_telemetry

  profiles = []
  pair_cmds = []
  comp = CompanionHandlers(
    hardware='rk3588',
    requires_pairing=True,
    is_paired=True,
    enable_vehicle=True,
    enable_drive=True,
    enable_perception=True,
    on_profile=lambda cmd: profiles.append(cmd.drive_mode),
    on_radar_pair_control=pair_cmds.append,
  )

  # USB plpd must advertise at least every service BLE plp_gatt advertises, with higher max_payload.
  usb_hello = plpd.device_hello(comp)
  ble_hello = plp_gatt.device_hello(comp)
  usb_svcs = {n for n, _, _ in usb_hello.services}
  ble_svcs = {n for n, _, _ in ble_hello.services}
  assert ble_svcs <= usb_svcs
  assert ble_svcs == {'core', 'locate', 'device', 'vehicle', 'drive', 'perception'}
  assert usb_hello.max_payload > ble_hello.max_payload

  p = plp_gatt.PlpGATT(companion=comp)
  p._tx = FakeTx()
  p._on_phone_connect()
  try:
    phone_hello = Hello(services=ble_hello.services, max_payload=512, link='ble', payload_crc=True).to_json()
    p._on_write(F.Frame(R.KIND_REQUEST, 0, 1, phone_hello, 0, F.ENC_JSON, 1).encode(), 185)
    wait(lambda: p.is_connected())
    assert p.is_connected()

    # 1. device.capabilities -> device.info over BLE ATT chunks
    dc = R.BY_NAME['device.capabilities']
    p._on_write(F.Frame(R.KIND_REQUEST, dc.service, dc.message, b'{}', F.CH_INTERACTIVE, F.ENC_JSON, 2).encode(), 185)
    # 2. drive.profile valid + bad_payload
    dp = R.BY_NAME['drive.profile']
    p._on_write(F.Frame(R.KIND_REQUEST, dp.service, dp.message, b'{"profile":"sport"}', F.CH_INTERACTIVE, F.ENC_JSON, 3).encode(), 185)
    p._on_write(F.Frame(R.KIND_REQUEST, dp.service, dp.message, b'{"profile":"bogus"}', F.CH_INTERACTIVE, F.ENC_JSON, 4).encode(), 185)
    # 3. perception.radar_pair_control
    rpc = R.BY_NAME['perception.radar_pair_control']
    p._on_write(F.Frame(R.KIND_REQUEST, rpc.service, rpc.message, b'{"open":true}', F.CH_INTERACTIVE, F.ENC_JSON, 5).encode(), 185)
    # 4. Outbound vehicle.telemetry & perception.blind_spot (with radarUnknown)
    assert p.send_vehicle_telemetry(build_vehicle_telemetry(speed_mps=14.2, steering_angle_deg=-1.1, gear='drive')) is True
    assert p.send_blind_spot({
      'valid': True,
      'left': {'alertLevel': 0, 'detected': False, 'distanceM': None, 'relativeSpeedMps': None},
      'right': {'alertLevel': 0, 'detected': False, 'distanceM': None, 'relativeSpeedMps': None},
      'rearCrossTraffic': {'left': False, 'right': False},
      'lcaBlocked': {'left': False, 'right': False},
      'radarPresence': {'frontLeft': False, 'frontRight': False, 'rearLeft': False, 'rearRight': False},
      'radarUnknown': {'frontLeft': False, 'frontRight': True, 'rearLeft': False, 'rearRight': False},
    }) is True

    def decode_all():
      dec, reasm = F.FrameDecoder(), Reassembler()
      msgs = []
      for c in list(p._tx.sent):
        for fr in dec.feed(c):
          m = reasm.push(fr)
          if m is not None:
            msgs.append(m)
      return msgs

    wait(lambda: len(decode_all()) >= 7)
    msgs = decode_all()
    by_req = {m.request_id: m for m in msgs if m.request_id}
    assert json.loads(by_req[2].payload)['hardware'] == 'rk3588'
    assert by_req[3].kind == R.KIND_RESPONSE and json.loads(by_req[3].payload)['driveMode'] == 'sport'
    assert by_req[4].kind == R.KIND_ERROR and json.loads(by_req[4].payload)['code'] == 'bad_payload'
    assert by_req[5].kind == R.KIND_RESPONSE and json.loads(by_req[5].payload) == {'ok': True, 'open': True}
    assert profiles == ['sport'] and pair_cmds == [True]

    notifies = {(m.service, m.message): json.loads(m.payload) for m in msgs if m.kind == R.KIND_NOTIFY}
    assert notifies[R.BY_NAME['vehicle.telemetry'].key]['speedMps'] == 14.2
    assert notifies[R.BY_NAME['perception.blind_spot'].key]['radarUnknown']['frontRight'] is True
  finally:
    p._on_phone_disconnect()

