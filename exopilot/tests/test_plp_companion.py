"""Unit tests for portable PLP v5 companion handlers (`device`, `vehicle`, `drive`, `perception`)."""
from __future__ import annotations

import json
import math

import pytest

from exopilot.system.plp import registry as R
from exopilot.system.plp.channel import Message
from exopilot.system.plp.companion import (
  CompanionHandlers,
  apply_profile_to_params,
  build_adas_state,
  build_vehicle_telemetry,
  parse_driving_profile,
  parse_radar_pair_control,
  parse_vehicle_data,
)
from exopilot.system.plp.frame import CH_INTERACTIVE, ENC_JSON
from exopilot.system.plp.hello import Hello
from exopilot.system.plp.session import PlpSession


def _wire_pair(device_companion: CompanionHandlers, phone_services: tuple[tuple[str, int, int], ...]):
  box: dict[str, PlpSession] = {}
  dev_services = (('core', 1, 1), ('locate', 1, 1)) + device_companion.advertised_services()
  phone = PlpSession(
    Hello(services=phone_services, max_payload=4096, link='usb', payload_crc=False),
    lambda b: box['device'].feed(b),
    role='phone',
  )
  device = PlpSession(
    Hello(services=dev_services, max_payload=4096, link='usb', payload_crc=False),
    lambda b: box['phone'].feed(b),
    role='device',
  )
  device_companion.attach(device)
  box['phone'], box['device'] = phone, device
  return phone, device


def test_advertised_services_only_lists_enabled_handlers():
  minimal = CompanionHandlers(enable_vehicle=False, enable_drive=False, enable_perception=False)
  assert minimal.advertised_services() == (('device', 1, 1),)
  assert minimal.device_info()['supportedServices'] == []

  base_set = CompanionHandlers(hardware='tici', enable_vehicle=True, enable_drive=True, enable_perception=False)
  assert base_set.advertised_services() == (('device', 1, 1), ('vehicle', 1, 1), ('drive', 1, 1))
  assert base_set.device_info()['supportedServices'] == ['telemetry', 'adaptiveDriving']

  full_set = CompanionHandlers(hardware='rk3588', enable_vehicle=True, enable_drive=True, enable_perception=True)
  assert full_set.advertised_services() == (('device', 1, 1), ('vehicle', 1, 1), ('drive', 1, 1), ('perception', 1, 1))


def test_device_capabilities_request_returns_device_info_with_matching_request_id():
  comp = CompanionHandlers(hardware='rk3588', requires_pairing=False, is_paired=True)
  phone, _ = _wire_pair(comp, (('core', 1, 1), ('device', 1, 1), ('vehicle', 1, 1), ('drive', 1, 1)))
  replies: list[Message] = []
  phone.on('device.info', replies.append)
  phone.hello_request()

  req_def = R.BY_NAME['device.capabilities']
  phone.send(Message(R.KIND_REQUEST, req_def.service, req_def.message, b'{}', CH_INTERACTIVE, ENC_JSON, request_id=7))
  assert len(replies) == 1
  msg = replies[0]
  assert msg.kind == R.KIND_RESPONSE and msg.request_id == 7
  info = json.loads(msg.payload)
  assert info['protocolVersion'] == '5.0.0'
  assert info['deviceType'] == 'openpilot'
  assert info['hardware'] == 'rk3588'
  assert info['isPaired'] is True
  assert 'telemetry' in info['supportedServices']
  assert 'adaptiveDriving' in info['supportedServices']
  assert comp.capabilities_requests == 1


def test_drive_profile_validates_updates_params_and_rejects_bad_payload():
  stored: dict[str, str] = {}

  class FakeParams:
    def put_nonblocking(self, k: str, v: str) -> None:
      stored[k] = v

  comp = CompanionHandlers(on_profile=lambda cmd: apply_profile_to_params(FakeParams(), cmd), clock=lambda: 42.0)
  phone, _ = _wire_pair(comp, (('core', 1, 1), ('device', 1, 1), ('drive', 1, 1)))
  replies: list[Message] = []
  phone.on('drive.profile', replies.append)
  phone.hello_request()

  dp = R.BY_NAME['drive.profile']
  # Valid profile: sport -> personality 0, driveMode sport
  phone.send(Message(R.KIND_REQUEST, dp.service, dp.message, json.dumps({'profile': 'sport', 'accelLimit': 2.5}).encode(),
                     CH_INTERACTIVE, ENC_JSON, request_id=10))
  assert len(replies) == 1 and replies[0].kind == R.KIND_RESPONSE and replies[0].request_id == 10
  body = json.loads(replies[0].payload)
  assert body == {'ok': True, 'profile': 'sport', 'driveMode': 'sport', 'personality': 0}
  assert stored == {'LongitudinalPersonality': 0, 'DriveMode': 'sport'}
  assert comp.latest_profile is not None and comp.latest_profile.received_at == 42.0

  # SettingsScreen sends 'adaptive' -> personality 1, driveMode normal
  phone.send(Message(R.KIND_REQUEST, dp.service, dp.message, json.dumps({'profile': 'adaptive'}).encode(),
                     CH_INTERACTIVE, ENC_JSON, request_id=11))
  assert replies[-1].kind == R.KIND_RESPONSE
  assert stored == {'LongitudinalPersonality': 1, 'DriveMode': 'normal'}

  # Invalid profile -> KIND_ERROR bad_payload, state untouched, session stays alive
  phone.send(Message(R.KIND_REQUEST, dp.service, dp.message, json.dumps({'profile': 'hyperdrive'}).encode(),
                     CH_INTERACTIVE, ENC_JSON, request_id=12))
  assert replies[-1].kind == R.KIND_ERROR and replies[-1].request_id == 12
  assert json.loads(replies[-1].payload)['code'] == 'bad_payload'
  assert stored == {'LongitudinalPersonality': 1, 'DriveMode': 'normal'}

  # Non-finite or boolean numeric parameter -> bad_payload
  for bad in (b'{"profile":"eco","accelLimit":true}', b'{"profile":"eco","maxSpeed":-5}', b'not json', b'[]'):
    phone.send(Message(R.KIND_REQUEST, dp.service, dp.message, bad, CH_INTERACTIVE, ENC_JSON, request_id=13))
    assert replies[-1].kind == R.KIND_ERROR
    assert json.loads(replies[-1].payload)['code'] == 'bad_payload'


def test_parse_driving_profile_rejects_nan_and_inf():
  with pytest.raises(ValueError):
    parse_driving_profile(b'{"profile":"eco","accelLimit":NaN}')
  with pytest.raises(ValueError):
    parse_driving_profile(b'{"profile":"eco","followDistance":Infinity}')
  with pytest.raises(ValueError):
    parse_driving_profile(b'{"profile":"eco","jerkAcceleration":-1.0}')


def test_vehicle_adas_and_blind_spot_notifies_gate_on_negotiated_services():
  comp = CompanionHandlers(enable_vehicle=True, enable_drive=True, enable_perception=True)
  # Phone only negotiates core + vehicle (NOT drive or perception)
  phone, device = _wire_pair(comp, (('core', 1, 1), ('vehicle', 1, 1)))
  got_veh: list[Message] = []
  got_bs: list[Message] = []
  got_adas: list[Message] = []
  phone.on('vehicle.telemetry', got_veh.append)
  phone.on('perception.blind_spot', got_bs.append)
  phone.on('drive.adas_state', got_adas.append)

  # Before hello -> all outbound sends return False
  assert comp.send_vehicle_telemetry(device, build_vehicle_telemetry(speed_mps=15.0, steering_angle_deg=1.2, gear='drive')) is False

  phone.hello_request()
  assert comp.send_vehicle_telemetry(device, build_vehicle_telemetry(speed_mps=18.5, steering_angle_deg=-2.5, gear='drive', left_turn_signal=True)) is True
  assert comp.send_adas_state(device, build_adas_state(enabled=True, state='enabled', engaged=True, v_cruise=22.2, lat_active=True, long_active=True)) is False
  assert comp.send_blind_spot(device, {'valid': True}) is False

  assert len(got_veh) == 1 and len(got_adas) == 0 and len(got_bs) == 0
  veh = json.loads(got_veh[0].payload)
  assert veh['speedMps'] == 18.5 and veh['steeringAngleDeg'] == -2.5 and veh['gear'] == 'drive' and veh['leftTurnSignal'] is True


def test_perception_blind_spot_and_radar_pair_control_roundtrip():
  toggled: list[bool] = []
  comp = CompanionHandlers(enable_perception=True, on_radar_pair_control=toggled.append)
  phone, device = _wire_pair(comp, (('core', 1, 1), ('perception', 1, 1)))
  got_bs: list[Message] = []
  got_pair_resp: list[Message] = []
  got_pair_status: list[Message] = []
  phone.on('perception.blind_spot', got_bs.append)
  phone.on('perception.radar_pair_control', got_pair_resp.append)
  phone.on('perception.radar_pair_status', got_pair_status.append)
  phone.hello_request()

  bs_payload = {
    'valid': True,
    'left': {'alertLevel': 2, 'detected': True, 'distanceM': 4.1, 'relativeSpeedMps': 3.2},
    'right': {'alertLevel': 0, 'detected': False, 'distanceM': None, 'relativeSpeedMps': None},
    'rearCrossTraffic': {'left': False, 'right': False},
    'lcaBlocked': {'left': True, 'right': False},
    'radarPresence': {'frontLeft': False, 'frontRight': False, 'rearLeft': True, 'rearRight': False},
    'radarUnknown': {'frontLeft': False, 'frontRight': True, 'rearLeft': False, 'rearRight': False},
  }
  assert comp.send_blind_spot(device, bs_payload) is True
  assert json.loads(got_bs[0].payload) == bs_payload

  rpc = R.BY_NAME['perception.radar_pair_control']
  phone.send(Message(R.KIND_REQUEST, rpc.service, rpc.message, b'{"open":true}', CH_INTERACTIVE, ENC_JSON, request_id=20))
  assert toggled == [True]
  assert got_pair_resp[-1].kind == R.KIND_RESPONSE and json.loads(got_pair_resp[-1].payload) == {'ok': True, 'open': True}

  # Non-bool 'open' rejected with bad_payload
  phone.send(Message(R.KIND_REQUEST, rpc.service, rpc.message, b'{"open":"yes"}', CH_INTERACTIVE, ENC_JSON, request_id=21))
  assert got_pair_resp[-1].kind == R.KIND_ERROR and json.loads(got_pair_resp[-1].payload)['code'] == 'bad_payload'
  assert parse_radar_pair_control(b'{"open":false}') is False

  status_payload = {'windowOpen': True, 'pairs': [], 'candidates': []}
  assert comp.send_radar_pair_status(device, status_payload) is True
  assert json.loads(got_pair_status[0].payload) == status_payload


def test_vehicle_data_notify_invokes_callback_and_tracks_latest():
  """PLP v5 path for interpreted-OBD telemetry — the same field set
  plp_session.py's publish_vehicle_data() builds."""
  received: list[dict] = []
  comp = CompanionHandlers(enable_vehicle=True, on_vehicle_data=received.append)
  phone, device = _wire_pair(comp, (('core', 1, 1), ('vehicle', 1, 1)))
  phone.hello_request()

  vd = R.BY_NAME['vehicle.data']
  payload = {'valid': True, 'batterySoc': 71.5, 'vehicleSpeed': 18.2, 'vin': 'TESTVIN123'}
  phone.send(Message(R.KIND_NOTIFY, vd.service, vd.message, json.dumps(payload).encode(), CH_INTERACTIVE, ENC_JSON, request_id=0))

  assert received == [payload]
  assert comp.latest_vehicle_data == payload
  assert comp.vehicle_data_updates == 1
  assert parse_vehicle_data(json.dumps(payload).encode()) == payload


def test_vehicle_data_ignored_when_vehicle_service_not_enabled():
  received: list[dict] = []
  comp = CompanionHandlers(enable_vehicle=False, on_vehicle_data=received.append)
  phone, _ = _wire_pair(comp, (('core', 1, 1),))
  phone.hello_request()

  vd = R.BY_NAME['vehicle.data']
  phone.send(Message(R.KIND_NOTIFY, vd.service, vd.message, b'{"valid":true}', CH_INTERACTIVE, ENC_JSON, request_id=0))

  assert received == []
  assert comp.latest_vehicle_data is None
  assert comp.vehicle_data_updates == 0


def test_builders_reject_non_finite_floats():
  with pytest.raises(ValueError):
    build_vehicle_telemetry(speed_mps=math.nan, steering_angle_deg=0.0)
  with pytest.raises(ValueError):
    build_vehicle_telemetry(speed_mps=10.0, steering_angle_deg=math.inf)
  with pytest.raises(ValueError):
    build_vehicle_telemetry(speed_mps=10.0, steering_angle_deg=0.0, extra={'batterySoc': math.nan})
  with pytest.raises(ValueError):
    build_adas_state(enabled=True, state='enabled', engaged=True, v_cruise=math.nan, lat_active=True, long_active=True)


def test_callback_runtime_error_returns_internal_error_without_killing_session():
  def broken_profile(_cmd):
    raise OSError('params disk busy')

  comp = CompanionHandlers(on_profile=broken_profile)
  phone, _ = _wire_pair(comp, (('core', 1, 1), ('device', 1, 1), ('drive', 1, 1)))
  replies: list[Message] = []
  phone.on('drive.profile', replies.append)
  phone.hello_request()

  dp = R.BY_NAME['drive.profile']
  phone.send(Message(R.KIND_REQUEST, dp.service, dp.message, b'{"profile":"eco"}', CH_INTERACTIVE, ENC_JSON, request_id=30))
  assert len(replies) == 1
  assert replies[0].kind == R.KIND_ERROR and replies[0].request_id == 30
  assert json.loads(replies[0].payload)['code'] == 'internal_error'
  assert comp.latest_profile is None and comp.profile_updates == 0

  # Session stays alive for subsequent device.capabilities request.
  info_replies: list[Message] = []
  phone.on('device.info', info_replies.append)
  dc = R.BY_NAME['device.capabilities']
  phone.send(Message(R.KIND_REQUEST, dc.service, dc.message, b'{}', CH_INTERACTIVE, ENC_JSON, request_id=31))
  assert len(info_replies) == 1 and info_replies[0].kind == R.KIND_RESPONSE


def test_setting_set_obd_setup_and_radar_roster_commission_roundtrip():
  from exopilot.system.plp.companion import apply_radar_commission_to_params, apply_radar_roster_to_params
  from openpilot.system.bluetoothd.obd_ble import ObdBleManager

  store: dict[str, str] = {}

  class _FakeParams:
    def get(self, k):
      return store.get(k)

    def put_nonblocking(self, k, v):
      store[k] = v

  params = _FakeParams()
  obd = ObdBleManager(params=params)
  parked = [False]
  applied: list[tuple[str, object]] = []

  comp = CompanionHandlers(
    hardware='rk3588',
    enable_vehicle=True,
    enable_drive=True,
    enable_perception=True,
    on_setting_set=lambda cid, val: (applied.append((cid, val)) or val),
    on_obd_setup=lambda payload, is_parked: obd.handle_setup(payload, parked=is_parked),
    on_radar_roster=lambda cmd: apply_radar_roster_to_params(params, cmd),
    on_radar_commission=lambda cmd, is_parked: apply_radar_commission_to_params(params, cmd, parked=is_parked),
    is_parked=lambda: parked[0],
  )
  phone, device = _wire_pair(
    comp,
    (('core', 1, 1), ('device', 1, 1), ('vehicle', 1, 1), ('drive', 1, 1), ('perception', 1, 1)),
  )
  got_set, got_chg, got_obd, got_obd_st, got_roster, got_comm, got_scene = [], [], [], [], [], [], []
  phone.on('device.setting_set', got_set.append)
  phone.on('device.setting_changed', got_chg.append)
  phone.on('vehicle.obd_setup', got_obd.append)
  phone.on('vehicle.obd_status', got_obd_st.append)
  phone.on('perception.radar_roster', got_roster.append)
  phone.on('perception.radar_commission', got_comm.append)
  phone.on('perception.scene', got_scene.append)
  phone.hello_request()

  # While driving: disengage accepted, parked-only driver_side refused
  ss = R.BY_NAME['device.setting_set']
  phone.send(Message(R.KIND_REQUEST, ss.service, ss.message, b'{"id":"disengage"}', CH_INTERACTIVE, ENC_JSON, request_id=40))
  assert json.loads(got_set[-1].payload)['accepted'] is True
  phone.send(Message(R.KIND_REQUEST, ss.service, ss.message, b'{"id":"driver_side","value":"left"}', CH_INTERACTIVE, ENC_JSON, request_id=41))
  assert json.loads(got_set[-1].payload)['reason'] == 'parked_only'

  # While parked: driver_side accepted, OBD pair accepted, radar commission accepted
  parked[0] = True
  phone.send(Message(R.KIND_REQUEST, ss.service, ss.message, b'{"id":"driver_side","value":"left"}', CH_INTERACTIVE, ENC_JSON, request_id=42))
  assert json.loads(got_set[-1].payload)['accepted'] is True
  assert comp.send_setting_changed(device, 'driver_side', 'left') is True
  assert json.loads(got_chg[-1].payload) == {'id': 'driver_side', 'value': 'left', 'source': 'device'}

  obd_req = R.BY_NAME['vehicle.obd_setup']
  phone.send(Message(R.KIND_REQUEST, obd_req.service, obd_req.message, b'{"action":"pair","address":"AA:BB:CC:DD:EE:11"}', CH_INTERACTIVE, ENC_JSON, request_id=43))
  assert json.loads(got_obd[-1].payload)['ok'] is True
  assert comp.send_obd_status(device, obd.status_payload()) is True
  assert json.loads(got_obd_st[-1].payload)['address'] == 'AA:BB:CC:DD:EE:11'

  rr = R.BY_NAME['perception.radar_roster']
  phone.send(Message(R.KIND_REQUEST, rr.service, rr.message, b'{"action":"add","address":"B4:35:22:AA:BB:CC"}', CH_INTERACTIVE, ENC_JSON, request_id=44))
  assert json.loads(got_roster[-1].payload)['roster'] == ['B4:35:22:AA:BB:CC']

  rc = R.BY_NAME['perception.radar_commission']
  phone.send(Message(R.KIND_REQUEST, rc.service, rc.message, b'{"address":"B4:35:22:AA:BB:CC","side":"left","yawOffsetDeg":1.5}', CH_INTERACTIVE, ENC_JSON, request_id=45))
  assert json.loads(got_comm[-1].payload)['ok'] is True
  assert 'BLERadarCommissionReq' in store

  assert comp.send_perception_scene(device, {'lanes': 2, 'objects': []}) is True
  assert json.loads(got_scene[-1].payload)['lanes'] == 2


def test_plp_horizon_fallback_proxy_feeds_map_speed_when_mapd_absent():
  from exopilot.selfdrive.locationd.map_horizon import MapHorizon
  from exopilot.system.plp.locate import PlpHorizonFallbackProxy, publish_horizon_to_params

  store: dict[str, str] = {}

  class _FakeParams:
    def get(self, k):
      return store.get(k)

    def put_nonblocking(self, k, v):
      store[k] = v

  class _DummySm:
    def __init__(self, mapd_valid: bool = False):
      self.valid = {'mapdOut': mapd_valid, 'mapdExtendedOut': mapd_valid, 'liveLocationKalman': False}
      self.updated = {'mapdOut': False, 'mapdExtendedOut': False}
      self.alive = {'mapdOut': mapd_valid, 'mapdExtendedOut': mapd_valid}

    def __getitem__(self, k):
      raise KeyError(k)

    def __contains__(self, k):
      return False

  now = [50.0]
  h = MapHorizon(
    horizon_id=1,
    route_id='r1',
    map_version='v1',
    source='navpilot',
    start_s=0.0,
    length_m=300.0,
    points=((13.7563, 100.5018), (13.7573, 100.5019), (13.7582, 100.5025), (13.7590, 100.5035)),
    arc=(0.0, 111.0, 210.0, 300.0),
    lanes=(),
    maneuvers=(),
    speed_limits=((0.0, 60.0), (150.0, 40.0)),
    ttl_s=15.0,
    end_of_route=False,
    received_at=now[0],
  )
  p = _FakeParams()
  publish_horizon_to_params(p, h)

  proxy = PlpHorizonFallbackProxy(p.get, clock=lambda: now[0])
  wrapped = proxy.wrap(_DummySm(mapd_valid=False))
  assert wrapped.valid['mapdOut'] is True and wrapped.valid['mapdExtendedOut'] is True
  assert wrapped['mapdOut'].speedLimit == pytest.approx(60.0 / 3.6)
  assert wrapped['mapdOut'].nextSpeedLimit == pytest.approx(40.0 / 3.6)
  assert len(wrapped['mapdExtendedOut'].path) == 4
  assert any(pt.curvature > 0.0 for pt in wrapped['mapdExtendedOut'].path)

  # When offline mapd is live, proxy stays completely transparent
  live_sm = _DummySm(mapd_valid=True)
  assert proxy.wrap(live_sm) is live_sm

  # After TTL expiry, proxy stops synthesizing
  now[0] += 20.0
  stale_sm = _DummySm(mapd_valid=False)
  assert proxy.wrap(stale_sm) is stale_sm



def test_plp_horizon_speed_limit_follows_the_car_and_is_dropped_off_the_window():
  from types import SimpleNamespace as NS

  from exopilot.selfdrive.locationd.map_horizon import MapHorizon
  from exopilot.system.plp.locate import PlpHorizonFallbackProxy, publish_horizon_to_params

  store: dict[str, str] = {}

  class _FakeParams:
    def get(self, k):
      return store.get(k)

    def put_nonblocking(self, k, v):
      store[k] = v

  class _Sm:
    def __init__(self, lat, lon):
      self.valid = {'mapdOut': False, 'mapdExtendedOut': False, 'liveLocationKalman': True}
      self.updated = {'mapdOut': False, 'mapdExtendedOut': False}
      self.alive = {'mapdOut': False, 'mapdExtendedOut': False}
      self._llk = NS(positionGeodetic=NS(value=[lat, lon, 0.0]))

    def __getitem__(self, k):
      if k == 'liveLocationKalman':
        return self._llk
      raise KeyError(k)

    def __contains__(self, k):
      return k == 'liveLocationKalman'

  pts = ((13.7563, 100.5018), (13.7573, 100.5019), (13.7582, 100.5025), (13.7590, 100.5035))
  h = MapHorizon(horizon_id=1, route_id='r1', map_version='v1', source='navpilot', start_s=1000.0, length_m=300.0, points=pts,
                 arc=(1000.0, 1111.0, 1210.0, 1300.0), lanes=(), maneuvers=(), speed_limits=((1000.0, 60.0), (1150.0, 40.0)),
                 ttl_s=15.0, end_of_route=False, received_at=50.0)
  publish_horizon_to_params(_FakeParams(), h)
  proxy = PlpHorizonFallbackProxy(_FakeParams().get, clock=lambda: 50.0)

  at_start = proxy.wrap(_Sm(*pts[0]))['mapdOut']
  assert at_start.speedLimit == pytest.approx(60.0 / 3.6)
  assert at_start.nextSpeedLimit == pytest.approx(40.0 / 3.6) and at_start.nextSpeedLimitDistance == pytest.approx(150.0, abs=1.0)

  past_change = proxy.wrap(_Sm(*pts[2]))['mapdOut']        # the car has driven past the change since the window arrived
  assert past_change.speedLimit == pytest.approx(40.0 / 3.6) and past_change.nextSpeedLimit == 0.0

  off_window = proxy.wrap(_Sm(13.80, 100.60))               # far from the window: no limit from it
  assert not off_window.valid['mapdOut']


def test_motion_fields_for_navpilots_position_filter():
  from exopilot.system.plp.companion import build_vehicle_telemetry, motion_fields

  m = motion_fields(standstill=False, monotonic_ms=123456, yaw_rate_radps=0.12345, yaw_rate_std=0.01)
  assert m == {'standstill': False, 'monotonicMs': 123456, 'yawRateRadps': 0.1235, 'yawRateStd': 0.01}
  # no valid yaw estimate: the field is left out (unknown), never sent as 0
  assert 'yawRateRadps' not in motion_fields(standstill=True, monotonic_ms=1)
  assert 'yawRateRadps' not in motion_fields(standstill=True, monotonic_ms=1, yaw_rate_radps=float('nan'))
  body = build_vehicle_telemetry(speed_mps=12.0, steering_angle_deg=0.0, extra=m)
  assert body['speedMps'] == 12.0 and body['yawRateRadps'] == 0.1235 and body['monotonicMs'] == 123456
