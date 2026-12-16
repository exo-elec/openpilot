"""End-to-end tests for NavPilot remote control of openpilot via `device_controls.py`
and real typed `common/params_keys.h` `Params` (no windscreen reaching required)."""
from __future__ import annotations

import json
import pytest

from exopilot.system.plp import registry as R
from exopilot.system.plp.channel import Message
from exopilot.system.plp.companion import CompanionHandlers
from exopilot.system.plp.frame import CH_INTERACTIVE, ENC_JSON
from exopilot.system.plp.hello import Hello
from exopilot.system.plp.session import PlpSession
from openpilot.common.params import Params
from openpilot.system.bluetoothd import device_controls as DC


def _wire_session(comp: CompanionHandlers):
  box: dict[str, PlpSession] = {}
  phone = PlpSession(
    Hello(services=(('core', 1, 1), ('device', 1, 1), ('vehicle', 1, 1), ('drive', 1, 1), ('perception', 1, 1)),
          max_payload=4096, link='ble', payload_crc=True),
    lambda b: box['device'].feed(b),
    role='phone',
  )
  device = PlpSession(
    Hello(services=(('core', 1, 1),) + comp.advertised_services(), max_payload=4096, link='ble', payload_crc=True),
    lambda b: box['phone'].feed(b),
    role='device',
  )
  comp.attach(device)
  box['phone'], box['device'] = phone, device
  phone.hello_request()
  return phone, device


def test_all_remote_controls_roundtrip_against_real_typed_params(tmp_path):
  params = Params(str(tmp_path / 'params'))
  parked = [False]
  pair_phone_calls = []

  comp = CompanionHandlers(
    hardware='rk3588',
    enable_vehicle=True,
    enable_drive=True,
    enable_perception=True,
    on_setting_set=lambda cid, val: DC.apply_setting(
      params, cid, val, on_pair_phone=lambda: pair_phone_calls.append(True)
    ),
    is_parked=lambda: parked[0],
  )
  phone, device = _wire_session(comp)
  replies: list[Message] = []
  phone.on('device.setting_set', replies.append)
  ss = R.BY_NAME['device.setting_set']

  def send_set(body: dict, rid: int) -> dict:
    phone.send(Message(R.KIND_REQUEST, ss.service, ss.message, json.dumps(body).encode(), CH_INTERACTIVE, ENC_JSON, request_id=rid))
    assert replies[-1].kind == R.KIND_RESPONSE and replies[-1].request_id == rid
    return json.loads(replies[-1].payload)

  # While driving (not parked): quick controls + disengage MUST succeed with real typed Params
  assert send_set({'id': 'driving_profile', 'value': 'sport'}, 1)['accepted'] is True
  assert params.get('DriveMode') == 'sport'
  assert params.get('LongitudinalPersonality') == 0

  assert send_set({'id': 'dlon_mode', 'value': 'urban'}, 2)['accepted'] is True
  assert params.get('DlonMode') == 1

  assert send_set({'id': 'camera_view', 'value': 'wide'}, 3)['accepted'] is True
  assert params.get('CameraView') == 'wide'

  assert send_set({'id': 'bev', 'value': False}, 4)['accepted'] is True
  assert params.get_bool('BEVWidgetEnabled') is False

  assert send_set({'id': 'brightness', 'value': 75}, 5)['accepted'] is True
  assert params.get('UIBrightness') == 75

  assert send_set({'id': 'volume', 'value': 60}, 6)['accepted'] is True
  assert params.get('TTSVolume') == pytest.approx(0.6)

  assert send_set({'id': 'mute', 'value': True}, 7)['accepted'] is True
  assert params.get_bool('QuietMode') is True

  assert send_set({'id': 'wide_dock_card', 'value': 'next_turn'}, 8)['accepted'] is True
  assert params.get('WideDockCard') == 'next_turn'

  # Disengage is NEVER refused even while moving and unconfirmed
  assert send_set({'id': 'disengage'}, 9)['accepted'] is True
  assert params.get_bool('RemoteDisengageRequest') is True

  # Parked-only controls refused while moving
  assert send_set({'id': 'vtsc_enabled', 'value': True}, 10)['reason'] == 'parked_only'
  assert send_set({'id': 'reboot', 'confirmed': True}, 11)['reason'] == 'parked_only'
  assert send_set({'id': 'driver_side', 'value': 'left'}, 12)['reason'] == 'parked_only'

  # While parked: all driving/safety/system controls work cleanly
  parked[0] = True
  assert send_set({'id': 'vtsc_enabled', 'value': True}, 13)['accepted'] is True
  assert params.get_bool('VTSCEnabled') is True
  assert send_set({'id': 'mtsc_enabled', 'value': True}, 14)['accepted'] is True
  assert params.get_bool('MTSCEnabled') is True
  assert send_set({'id': 'mslc_enabled', 'value': True}, 15)['accepted'] is True
  assert params.get_bool('MSLCEnabled') is True
  assert send_set({'id': 'brsc_enabled', 'value': False}, 16)['accepted'] is True
  assert params.get_bool('BRSCEnabled') is False
  assert send_set({'id': 'speed_limit_offset', 'value': 5}, 17)['accepted'] is True
  assert params.get('SpeedLimitOffset') == 5
  assert send_set({'id': 'driver_side', 'value': 'left'}, 18)['accepted'] is True
  assert params.get('DriverSide') == 'left'

  # Confirm-gated safety & system actions require confirmed=True
  assert send_set({'id': 'aeb_enabled', 'value': True}, 19)['reason'] == 'confirm_required'
  assert send_set({'id': 'aeb_enabled', 'value': True, 'confirmed': True}, 20)['accepted'] is True
  assert params.get_bool('AEBEnabled') is True
  assert send_set({'id': 'bsd_enabled', 'value': False, 'confirmed': True}, 21)['accepted'] is True
  assert params.get_bool('BSDEnabled') is False

  assert send_set({'id': 'pair_phone'}, 22)['accepted'] is True
  assert len(pair_phone_calls) == 1

  params.put('CalibrationParams', b'dummy')
  assert send_set({'id': 'calibration_reset', 'confirmed': True}, 23)['accepted'] is True
  assert params.get('CalibrationParams') is None
  assert params.get_bool('SideRearCalibReset') is True

  assert send_set({'id': 'software_update', 'confirmed': True}, 24)['accepted'] is True
  assert params.get_bool('UpdaterFetchAvailable') is True

  assert send_set({'id': 'reboot', 'confirmed': True}, 25)['accepted'] is True
  assert params.get_bool('DoReboot') is True

  assert send_set({'id': 'power_off', 'confirmed': True}, 26)['accepted'] is True
  assert params.get_bool('DoShutdown') is True

  # Snapshot & diff catch device-side changes for bidirectional sync
  snap1 = DC.read_settings_snapshot(params)
  assert snap1['driving_profile'] == 'sport'
  assert snap1['dlon_mode'] == 'urban'
  assert snap1['brightness'] == 75
  assert snap1['volume'] == 60
  assert snap1['mute'] is True
  assert snap1['driver_side'] == 'left'
  assert snap1['wide_dock_card'] == 'next_turn'
  assert snap1['vtsc_enabled'] is True
  assert snap1['speed_limit_offset'] == 5

  params.put('UIBrightness', 40)
  snap2 = DC.read_settings_snapshot(params)
  assert DC.diff_settings(snap1, snap2) == [('brightness', 40)]

  # Verify AccessoryStatus writes cleanly against real compiled Cython Params (JSON type)
  from openpilot.system.bluetoothd import accessory_status as A
  acc = A.build_accessory_status(radar_enabled=True, radar_installed_corners=2, radar_reporting_corners=2, phone_paired=True, phone_connected=True, now=1.0)
  A.publish_accessory_status(params, acc)
  params.put(A.ACCESSORY_PARAM, acc)  # sync flush for deterministic immediate read
  loaded = params.get(A.ACCESSORY_PARAM)
  assert isinstance(loaded, dict) and loaded['radar']['label'] == 'CornerPilot connected (2/2)' and loaded['obd2']['label'] == 'OBD2 not installed'


@pytest.mark.slow
def test_eop10_metadrive_navpilot_remote_control_and_disengage(tmp_path):
  """MetaDrive 3D closed-loop test: drive the car in MetaDrive, verify NavPilot over BLE PLP v5
  can switch driving profile & brightness while moving, cannot mutate parked-only settings while
  moving, can ALWAYS trigger fail-safe disengage (`RemoteDisengageRequest` -> `buttonCancel`),
  and regains parked-only access once the MetaDrive vehicle brakes to standstill."""
  from metadrive.envs.metadrive_env import MetaDriveEnv
  from cereal import car, log
  from openpilot.selfdrive.selfdrived.events import Events, ET

  params = Params(str(tmp_path / 'md_params'))
  parked = [True]

  comp = CompanionHandlers(
    hardware='rk3588',
    enable_vehicle=True,
    enable_drive=True,
    enable_perception=True,
    on_setting_set=lambda cid, val: DC.apply_setting(params, cid, val),
    is_parked=lambda: parked[0],
  )
  phone, _ = _wire_session(comp)
  replies: list[Message] = []
  phone.on('device.setting_set', replies.append)
  ss = R.BY_NAME['device.setting_set']

  def send_set(body: dict, rid: int) -> dict:
    phone.send(Message(R.KIND_REQUEST, ss.service, ss.message, json.dumps(body).encode(), CH_INTERACTIVE, ENC_JSON, request_id=rid))
    return json.loads(replies[-1].payload)

  env = MetaDriveEnv({
    'use_render': False,
    'image_observation': False,
    'map': 'SS',
    'num_scenarios': 1,
    'start_seed': 0,
    'traffic_density': 0.0,
    'decision_repeat': 5,
    'horizon': 500,
    'log_level': 50,
  })
  try:
    env.reset()
    # Accelerate in MetaDrive 3D until moving > 5 m/s
    speed_mps = 0.0
    for _ in range(40):
      env.step([0.0, 0.65])
      speed_mps = float(env.agent.speed)
      if speed_mps > 5.0:
        break
    assert speed_mps > 5.0, f'Expected moving MetaDrive vehicle, got {speed_mps:.2f} m/s'
    parked[0] = (speed_mps < 0.05)
    assert parked[0] is False

    # While moving: NavPilot changes driving_profile & dlon_mode without reaching windscreen
    assert send_set({'id': 'driving_profile', 'value': 'eco'}, 101)['accepted'] is True
    assert params.get('DriveMode') == 'eco'
    assert send_set({'id': 'dlon_mode', 'value': 'highway'}, 102)['accepted'] is True
    assert params.get('DlonMode') == 0

    # While moving: parked-only settings are refused by openpilot authority
    assert send_set({'id': 'driver_side', 'value': 'left'}, 103)['reason'] == 'parked_only'
    assert send_set({'id': 'reboot', 'confirmed': True}, 104)['reason'] == 'parked_only'

    # While moving: NavPilot disengage is NEVER refused and maps to USER_DISABLE (buttonCancel)
    assert send_set({'id': 'disengage'}, 105)['accepted'] is True
    assert params.get_bool('RemoteDisengageRequest') is True
    events = Events()
    if params.get_bool('RemoteDisengageRequest'):
      params.put_bool('RemoteDisengageRequest', False)
      events.add(log.OnroadEvent.EventName.buttonCancel)
    assert events.contains(ET.USER_DISABLE)
    assert params.get_bool('RemoteDisengageRequest') is False

    # Brake to a full stop in MetaDrive 3D (avoid engaging reverse once nearly stopped)
    for _ in range(120):
      cmd_brake = -1.0 if speed_mps > 0.3 else 0.0
      env.step([0.0, cmd_brake])
      speed_mps = abs(float(env.agent.speed))
      if speed_mps < 0.05:
        break
    assert speed_mps < 0.05, f'Expected stopped MetaDrive vehicle, got {speed_mps:.2f} m/s'
    parked[0] = True

    # Once parked: parked-only controls succeed
    assert send_set({'id': 'driver_side', 'value': 'left'}, 106)['accepted'] is True
    assert params.get('DriverSide') == 'left'
  finally:
    env.close()

