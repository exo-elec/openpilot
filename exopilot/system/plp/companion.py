"""Device-side BLE PLP v5 companion service handlers (`device`, `vehicle`, `drive`, `perception`).

Pure standard library plus `exopilot.system.plp`: no cereal, BlueZ or Params hard dependency,
so the exact same module runs on ExoPilot boards (`plp_gatt`, BLE-only) and host-side tests.
Every advertised service is backed by live handlers; unenabled services are never included in
`advertised_services()` and outbound sends are gated on negotiated capabilities.
"""
from __future__ import annotations

import json
import math
import re
import time
from collections.abc import Callable
from dataclasses import dataclass

from exopilot.system.plp import controls
from exopilot.system.plp import dispatch
from exopilot.system.plp import registry
from exopilot.system.plp.channel import Message
from exopilot.system.plp.frame import CH_INTERACTIVE, CH_REALTIME, ENC_JSON
from exopilot.system.plp.session import PlpSession

PROTOCOL_VERSION = '5.0.0'
_BLE_MAC_RE = re.compile(r'^[0-9A-F]{2}(:[0-9A-F]{2}){5}$')

# Canonical profile string -> (LongitudinalPersonality enum int, DriveMode preset name).
PROFILE_MAP: dict[str, tuple[int, str]] = {
  'aggressive': (0, 'sport'),
  'sport': (0, 'sport'),
  'standard': (1, 'normal'),
  'normal': (1, 'normal'),
  'adaptive': (1, 'normal'),
  'relaxed': (2, 'eco'),
  'eco': (2, 'eco'),
  'traffic': (3, 'eco'),
  'range_saver': (3, 'eco'),
}

_DEVICE_INFO = registry.BY_NAME['device.info']
_DEVICE_SETTING_SET = registry.BY_NAME['device.setting_set']
_DEVICE_SETTING_CHANGED = registry.BY_NAME['device.setting_changed']
_VEHICLE_TELEMETRY = registry.BY_NAME['vehicle.telemetry']
_VEHICLE_DATA = registry.BY_NAME['vehicle.data']
_VEHICLE_OBD_SETUP = registry.BY_NAME['vehicle.obd_setup']
_VEHICLE_OBD_STATUS = registry.BY_NAME['vehicle.obd_status']
_DRIVE_PROFILE = registry.BY_NAME['drive.profile']
_DRIVE_ADAS_STATE = registry.BY_NAME['drive.adas_state']
_PERCEPTION_BLIND_SPOT = registry.BY_NAME['perception.blind_spot']
_PERCEPTION_RADAR_PAIR_CONTROL = registry.BY_NAME['perception.radar_pair_control']
_PERCEPTION_RADAR_PAIR_STATUS = registry.BY_NAME['perception.radar_pair_status']
_PERCEPTION_SCENE = registry.BY_NAME['perception.scene']
_PERCEPTION_RADAR_ROSTER = registry.BY_NAME['perception.radar_roster']
_PERCEPTION_RADAR_COMMISSION = registry.BY_NAME['perception.radar_commission']


@dataclass(frozen=True)
class RadarRosterCommand:
  action: str  # 'add' | 'remove' | 'clear' | 'list'
  address: str | None = None


@dataclass(frozen=True)
class RadarCommissionCommand:
  address: str
  side: str | None = None
  corners: tuple[int, ...] = ()
  yaw_offset_deg: float = 0.0
  calibrated: bool = True
  upside_down: bool = False
  raw_blob_b64: str | None = None


def normalize_ble_mac(raw: object) -> str:
  if not isinstance(raw, str):
    raise ValueError('address must be a BLE MAC string')
  mac = raw.strip().upper().replace('-', ':')
  if not _BLE_MAC_RE.fullmatch(mac):
    raise ValueError(f'invalid BLE MAC: {raw!r}')
  return mac


def parse_radar_roster(raw: bytes) -> RadarRosterCommand:
  data = _decode_json_object(raw, 'perception.radar_roster')
  action = str(data.get('action', '')).strip().lower()
  if action not in ('add', 'remove', 'clear', 'list'):
    raise ValueError(f'perception.radar_roster: unknown action {action!r}')
  addr = normalize_ble_mac(data.get('address')) if action in ('add', 'remove') else None
  return RadarRosterCommand(action=action, address=addr)


def parse_radar_commission(raw: bytes) -> RadarCommissionCommand:
  data = _decode_json_object(raw, 'perception.radar_commission')
  addr = normalize_ble_mac(data.get('address'))
  side_raw = data.get('side')
  side = str(side_raw).strip().lower() if side_raw is not None else None
  if side is not None and side not in ('left', 'right'):
    raise ValueError(f'perception.radar_commission: invalid side {side!r}')
  raw_corners = data.get('corners') or []
  if not isinstance(raw_corners, list) or not all(isinstance(c, int) and not isinstance(c, bool) for c in raw_corners):
    raise ValueError('perception.radar_commission: corners must be a list of ints')
  yaw = _optional_finite_float(data, 'yawOffsetDeg', min_value=-45.0, max_value=45.0)
  return RadarCommissionCommand(
    address=addr,
    side=side,
    corners=tuple(raw_corners),
    yaw_offset_deg=0.0 if yaw is None else yaw,
    calibrated=bool(data.get('calibrated', True)),
    upside_down=bool(data.get('upsideDown', False)),
    raw_blob_b64=str(data['blobB64']) if data.get('blobB64') else None,
  )


def apply_radar_roster_to_params(params, cmd: RadarRosterCommand) -> list[str]:
  raw = params.get('BLERadarRoster') if params is not None else None
  current: list[str] = []
  if raw:
    text = raw.decode('utf-8', 'ignore') if isinstance(raw, bytes) else str(raw)
    try:
      parsed = json.loads(text)
      if isinstance(parsed, list):
        for entry in parsed:
          try:
            mac = normalize_ble_mac(entry)
            if mac not in current:
              current.append(mac)
          except ValueError:
            pass
    except ValueError:
      pass
  if cmd.action == 'add' and cmd.address and cmd.address not in current:
    current.append(cmd.address)
  elif cmd.action == 'remove' and cmd.address:
    current = [m for m in current if m != cmd.address]
  elif cmd.action == 'clear':
    current = []
  if params is not None and cmd.action != 'list':
    put_nb = getattr(params, 'put_nonblocking', None)
    put = put_nb if callable(put_nb) else params.put
    put('BLERadarRoster', json.dumps(current, separators=(',', ':')))
  return current


def apply_radar_commission_to_params(params, cmd: RadarCommissionCommand, *, parked: bool) -> dict:
  if not parked:
    return {'ok': False, 'error': 'parked_only', 'message': 'Vehicle must be parked for radar commissioning'}
  req = {
    'address': cmd.address,
    'side': cmd.side,
    'corners': list(cmd.corners),
    'yawOffsetDeg': cmd.yaw_offset_deg,
    'calibrated': cmd.calibrated,
    'upsideDown': cmd.upside_down,
  }
  if cmd.raw_blob_b64:
    req['blobB64'] = cmd.raw_blob_b64
  if params is not None:
    put_nb = getattr(params, 'put_nonblocking', None)
    put = put_nb if callable(put_nb) else params.put
    put('BLERadarCommissionReq', json.dumps(req, separators=(',', ':')))
  return {'ok': True, 'queued': True, 'address': cmd.address}


@dataclass(frozen=True)
class DrivingProfileCommand:
  profile: str
  personality: int
  drive_mode: str
  accel_limit: float | None = None
  max_speed: float | None = None
  follow_distance: float | None = None
  received_at: float = 0.0


def _decode_json_object(raw: bytes, label: str) -> dict:
  try:
    obj = json.loads(raw)
  except (UnicodeDecodeError, ValueError) as e:
    raise ValueError(f'{label}: invalid json: {e}') from e
  if not isinstance(obj, dict):
    raise ValueError(f'{label}: payload must be a JSON object')
  return obj


def _require_finite_float(value: object, name: str, *, min_value: float | None = None, max_value: float | None = None) -> float:
  if isinstance(value, bool) or not isinstance(value, (int, float)):
    raise ValueError(f'{name} must be a number')
  num = float(value)
  if not math.isfinite(num):
    raise ValueError(f'{name} must be finite')
  if min_value is not None and num < min_value:
    raise ValueError(f'{name} must be >= {min_value}')
  if max_value is not None and num > max_value:
    raise ValueError(f'{name} must be <= {max_value}')
  return num


def _optional_finite_float(data: dict, key: str, *, min_value: float | None = None, max_value: float | None = None) -> float | None:
  if key not in data or data[key] is None:
    return None
  return _require_finite_float(data[key], key, min_value=min_value, max_value=max_value)


def _encode_strict_json(payload: dict) -> bytes:
  return json.dumps(payload, separators=(',', ':'), allow_nan=False).encode()


def parse_driving_profile(raw: bytes, received_at: float = 0.0) -> DrivingProfileCommand:
  """Validate and normalize an inbound `drive.profile` JSON payload."""
  data = _decode_json_object(raw, 'drive.profile')
  raw_profile = data.get('profile')
  if not isinstance(raw_profile, str):
    raise ValueError('drive.profile: profile must be a string')
  profile = raw_profile.strip().lower()
  if profile not in PROFILE_MAP:
    raise ValueError(f'drive.profile: unknown profile {raw_profile!r}')
  personality, drive_mode = PROFILE_MAP[profile]
  accel_limit = _optional_finite_float(data, 'accelLimit', min_value=0.1, max_value=10.0)
  max_speed = _optional_finite_float(data, 'maxSpeed', min_value=1.0, max_value=400.0)
  follow_distance = _optional_finite_float(data, 'followDistance', min_value=0.1, max_value=10.0)
  for jerk_key in ('jerkAcceleration', 'jerkDeceleration', 'jerkDanger', 'jerkSpeed', 'jerkSpeedDecrease'):
    _optional_finite_float(data, jerk_key, min_value=0.0, max_value=50.0)
  return DrivingProfileCommand(
    profile=profile,
    personality=personality,
    drive_mode=drive_mode,
    accel_limit=accel_limit,
    max_speed=max_speed,
    follow_distance=follow_distance,
    received_at=received_at,
  )


def parse_vehicle_data(raw: bytes) -> dict:
  """Validate an inbound `vehicle.data` JSON payload (interpreted OBD telemetry
  from the phone). All fields besides the envelope are optional and keep
  whatever type the phone sent — the caller's `on_vehicle_data` callback owns
  turning this into a cereal message, matching `plp_session.py`'s field set.
  """
  return _decode_json_object(raw, 'vehicle.data')


def parse_radar_pair_control(raw: bytes) -> bool:
  """Validate an inbound `perception.radar_pair_control` JSON payload (`{"open": bool}`)."""
  data = _decode_json_object(raw, 'perception.radar_pair_control')
  val = data.get('open')
  if not isinstance(val, bool):
    raise ValueError('perception.radar_pair_control: open must be a boolean')
  return val


def build_device_info(
  *,
  hardware: str = 'unknown',
  requires_pairing: bool = False,
  is_paired: bool = True,
  supported_services: tuple[str, ...] = (),
  supports_mode22: bool = False,
  supported_obd_modes: tuple[str, ...] = (),
  supported_vehicles: tuple[str, ...] = (),
) -> dict:
  """Build a `device.info` JSON body matching NavPilot's `DeviceCapabilities.fromJson` contract."""
  return {
    'protocolVersion': PROTOCOL_VERSION,
    'deviceType': 'openpilot',
    'platform': 'openpilot',
    'hardware': str(hardware),
    'requiresPairing': bool(requires_pairing),
    'isPaired': bool(is_paired),
    'supportsMode22': bool(supports_mode22),
    'supportedOBDModes': list(supported_obd_modes),
    'supportedServices': list(supported_services),
    'supportedVehicles': list(supported_vehicles),
  }


def build_vehicle_telemetry(
  *,
  speed_mps: float,
  steering_angle_deg: float,
  gear: str = 'unknown',
  left_turn_signal: bool | None = None,
  right_turn_signal: bool | None = None,
  timestamp_ms: int | None = None,
  extra: dict | None = None,
) -> dict:
  """Build a `vehicle.telemetry` JSON body matching NavPilot's `VehicleData.fromTelemetryMap`."""
  v = _require_finite_float(speed_mps, 'speed_mps')
  steer = _require_finite_float(steering_angle_deg, 'steering_angle_deg')
  payload: dict[str, object] = {
    'speedMps': round(v, 3),
    'steeringAngleDeg': round(steer, 2),
    'gear': str(gear),
  }
  if left_turn_signal is not None:
    payload['leftTurnSignal'] = bool(left_turn_signal)
  if right_turn_signal is not None:
    payload['rightTurnSignal'] = bool(right_turn_signal)
  if timestamp_ms is not None:
    payload['timestamp'] = int(timestamp_ms)
  if extra:
    for k, val in extra.items():
      if isinstance(val, float) and not math.isfinite(val):
        raise ValueError(f'vehicle.telemetry: non-finite field {k!r}')
      payload[str(k)] = val
  return payload


def motion_fields(*, standstill: bool, monotonic_ms: int, yaw_rate_radps: float | None = None,
                  yaw_rate_std: float | None = None) -> dict:
  """Extra `vehicle.telemetry` fields for NavPilot's position filter (read-only data out of openpilot).

  - `standstill`: the car reports it is stopped.
  - `monotonicMs`: openpilot's monotonic clock in ms, for spacing samples (`timestamp` is wall clock and can jump).
  - `yawRateRadps`: positive turning RIGHT (clockwise seen from above, the same sense as a compass heading), from
    openpilot's livePose (IMU + camera). Left out when openpilot has no valid estimate: missing means unknown, not 0.
  - `yawRateStd`: its standard deviation, rad/s, when known.
  """
  out: dict[str, object] = {'standstill': bool(standstill), 'monotonicMs': int(monotonic_ms)}
  if yaw_rate_radps is not None and math.isfinite(yaw_rate_radps):
    out['yawRateRadps'] = round(float(yaw_rate_radps), 4)
    if yaw_rate_std is not None and math.isfinite(yaw_rate_std) and yaw_rate_std >= 0.0:
      out['yawRateStd'] = round(float(yaw_rate_std), 4)
  return out


def build_adas_state(
  *,
  enabled: bool,
  state: str,
  engaged: bool,
  v_cruise: float,
  lat_active: bool,
  long_active: bool,
) -> dict:
  """Build a `drive.adas_state` JSON body."""
  cruise = _require_finite_float(v_cruise, 'v_cruise')
  return {
    'enabled': bool(enabled),
    'state': str(state),
    'engaged': bool(engaged),
    'vCruise': round(cruise, 2),
    'latActive': bool(lat_active),
    'longActive': bool(long_active),
  }


def apply_profile_to_params(params, cmd: DrivingProfileCommand) -> None:
  """Apply a validated driving profile command to a real openpilot Params store.

  `LongitudinalPersonality` is typed `INT` and `DriveMode` is typed `STRING` in
  `common/params_keys.h`, so types must match exactly for Cython `Params`.
  """
  if params is None:
    return
  put_nb = getattr(params, 'put_nonblocking', None)
  put = put_nb if callable(put_nb) else params.put
  put('LongitudinalPersonality', int(cmd.personality))
  put('DriveMode', str(cmd.drive_mode))


def apply_radar_pair_open_to_params(params, open_window: bool) -> None:
  """Apply `perception.radar_pair_control` (`BLERadarPairingOpen`, typed `BOOL`)."""
  if params is None:
    return
  put_bool = getattr(params, 'put_bool', None)
  if callable(put_bool):
    put_bool('BLERadarPairingOpen', bool(open_window))
  else:
    params.put('BLERadarPairingOpen', bool(open_window))


class CompanionHandlers:
  """PLP v5 companion handlers for BLE (`plp_gatt`)."""

  def __init__(
    self,
    *,
    hardware: str = 'unknown',
    requires_pairing: bool = False,
    is_paired: bool = True,
    enable_vehicle: bool = True,
    enable_drive: bool = True,
    enable_perception: bool = False,
    device_info_provider: Callable[[], dict] | None = None,
    on_profile: Callable[[DrivingProfileCommand], None] | None = None,
    on_radar_pair_control: Callable[[bool], None] | None = None,
    on_radar_roster: Callable[[RadarRosterCommand], list[str]] | None = None,
    on_radar_commission: Callable[[RadarCommissionCommand, bool], dict] | None = None,
    on_vehicle_data: Callable[[dict], None] | None = None,
    on_obd_setup: Callable[[dict, bool], dict] | None = None,
    on_setting_set: Callable[[str, object], object] | None = None,
    is_parked: Callable[[], bool] | None = None,
    clock: Callable[[], float] = time.monotonic,
  ) -> None:
    self.hardware = hardware
    self.requires_pairing = requires_pairing
    self.is_paired = is_paired
    self.enable_vehicle = enable_vehicle
    self.enable_drive = enable_drive
    self.enable_perception = enable_perception
    self._device_info_provider = device_info_provider
    self._on_profile_cb = on_profile
    self._on_radar_pair_control_cb = on_radar_pair_control
    self._on_radar_roster_cb = on_radar_roster
    self._on_radar_commission_cb = on_radar_commission
    self._on_vehicle_data_cb = on_vehicle_data
    self._on_obd_setup_cb = on_obd_setup
    self._on_setting_set_cb = on_setting_set
    self._is_parked_cb = is_parked
    self.clock = clock

    self.latest_profile: DrivingProfileCommand | None = None
    self.profile_updates = 0
    self.latest_radar_pair_open: bool | None = None
    self.capabilities_requests = 0
    self.latest_vehicle_data: dict | None = None
    self.vehicle_data_updates = 0
    self.setting_updates = 0

  def advertised_services(self) -> tuple[tuple[str, int, int], ...]:
    """Return only services backed by active handlers on this host."""
    svcs: list[tuple[str, int, int]] = [('device', 1, 1)]
    if self.enable_vehicle:
      svcs.append(('vehicle', 1, 1))
    if self.enable_drive:
      svcs.append(('drive', 1, 1))
    if self.enable_perception:
      svcs.append(('perception', 1, 1))
    return tuple(svcs)

  def device_info(self) -> dict:
    if self._device_info_provider is not None:
      return dict(self._device_info_provider())
    supported: list[str] = []
    if self.enable_vehicle:
      supported.append('telemetry')
    if self.enable_drive:
      supported.append('adaptiveDriving')
    return build_device_info(
      hardware=self.hardware,
      requires_pairing=self.requires_pairing,
      is_paired=self.is_paired,
      supported_services=tuple(supported),
    )

  def attach(self, session: PlpSession) -> None:
    session.on('device.capabilities', self._on_capabilities)
    if self._on_setting_set_cb is not None:
      session.on('device.setting_set', self._on_setting_set)
    if self.enable_drive:
      session.on('drive.profile', self._on_drive_profile)
    if self.enable_perception:
      if self._on_radar_pair_control_cb is not None:
        session.on('perception.radar_pair_control', self._on_radar_pair_control)
      if self._on_radar_roster_cb is not None:
        session.on('perception.radar_roster', self._on_radar_roster)
      if self._on_radar_commission_cb is not None:
        session.on('perception.radar_commission', self._on_radar_commission)
    if self.enable_vehicle:
      if self._on_vehicle_data_cb is not None:
        session.on('vehicle.data', self._on_vehicle_data)
      if self._on_obd_setup_cb is not None:
        session.on('vehicle.obd_setup', self._on_obd_setup)

  def _parked_now(self) -> bool:
    return bool(self._is_parked_cb()) if self._is_parked_cb is not None else True

  def _json_reply(self, m: Message, msg_def: registry.MessageDef, body: dict) -> Message:
    return Message(
      registry.KIND_RESPONSE,
      msg_def.service,
      msg_def.message,
      _encode_strict_json(body),
      m.channel,
      ENC_JSON,
      m.request_id,
    )

  def _on_capabilities(self, m: Message) -> Message:
    if m.payload:
      _decode_json_object(m.payload, 'device.capabilities')
    try:
      info = self.device_info()
      raw = _encode_strict_json(info)
    except Exception as e:
      return dispatch.error_reply(m, 'internal_error', str(e))
    self.capabilities_requests += 1
    return Message(
      registry.KIND_RESPONSE,
      _DEVICE_INFO.service,
      _DEVICE_INFO.message,
      raw,
      m.channel,
      ENC_JSON,
      m.request_id,
    )

  def _on_drive_profile(self, m: Message) -> Message:
    cmd = parse_driving_profile(m.payload, received_at=self.clock())
    if self._on_profile_cb is not None:
      try:
        self._on_profile_cb(cmd)
      except ValueError:
        raise
      except Exception as e:
        return dispatch.error_reply(m, 'internal_error', str(e))
    self.latest_profile = cmd
    self.profile_updates += 1
    body = {
      'ok': True,
      'profile': cmd.profile,
      'driveMode': cmd.drive_mode,
      'personality': cmd.personality,
    }
    return Message(
      registry.KIND_RESPONSE,
      _DRIVE_PROFILE.service,
      _DRIVE_PROFILE.message,
      _encode_strict_json(body),
      m.channel,
      ENC_JSON,
      m.request_id,
    )

  def _on_radar_pair_control(self, m: Message) -> Message:
    open_window = parse_radar_pair_control(m.payload)
    if self._on_radar_pair_control_cb is not None:
      try:
        self._on_radar_pair_control_cb(open_window)
      except ValueError:
        raise
      except Exception as e:
        return dispatch.error_reply(m, 'internal_error', str(e))
    self.latest_radar_pair_open = open_window
    return Message(
      registry.KIND_RESPONSE,
      _PERCEPTION_RADAR_PAIR_CONTROL.service,
      _PERCEPTION_RADAR_PAIR_CONTROL.message,
      _encode_strict_json({'ok': True, 'open': open_window}),
      m.channel,
      ENC_JSON,
      m.request_id,
    )

  def _on_setting_set(self, m: Message) -> Message:
    data = _decode_json_object(m.payload, 'device.setting_set')
    control_id = data.get('id')
    if not isinstance(control_id, str) or not control_id:
      raise ValueError('device.setting_set: id must be a non-empty string')
    value = data.get('value')
    confirmed = bool(data.get('confirmed', False))
    decision = controls.validate_setting_set(control_id, value, parked=self._parked_now(), confirmed=confirmed)
    if not decision.accepted:
      return self._json_reply(m, _DEVICE_SETTING_SET, {
        'ok': False,
        'accepted': False,
        'reason': decision.reason,
        'id': decision.control_id,
      })
    applied = value
    if self._on_setting_set_cb is not None:
      try:
        res = self._on_setting_set_cb(control_id, value)
        if res is not None:
          applied = res
      except ValueError:
        raise
      except Exception as e:
        return dispatch.error_reply(m, 'internal_error', str(e))
    self.setting_updates += 1
    return self._json_reply(m, _DEVICE_SETTING_SET, {
      'ok': True,
      'accepted': True,
      'reason': 'ok',
      'id': control_id,
      'value': applied,
    })

  def _on_radar_roster(self, m: Message) -> Message:
    cmd = parse_radar_roster(m.payload)
    assert self._on_radar_roster_cb is not None
    try:
      roster = self._on_radar_roster_cb(cmd)
    except ValueError:
      raise
    except Exception as e:
      return dispatch.error_reply(m, 'internal_error', str(e))
    return self._json_reply(m, _PERCEPTION_RADAR_ROSTER, {'ok': True, 'action': cmd.action, 'roster': roster})

  def _on_radar_commission(self, m: Message) -> Message:
    cmd = parse_radar_commission(m.payload)
    assert self._on_radar_commission_cb is not None
    try:
      res = self._on_radar_commission_cb(cmd, self._parked_now())
    except ValueError:
      raise
    except Exception as e:
      return dispatch.error_reply(m, 'internal_error', str(e))
    return self._json_reply(m, _PERCEPTION_RADAR_COMMISSION, res)

  def _on_obd_setup(self, m: Message) -> Message:
    data = _decode_json_object(m.payload, 'vehicle.obd_setup')
    assert self._on_obd_setup_cb is not None
    try:
      res = self._on_obd_setup_cb(data, self._parked_now())
    except ValueError:
      raise
    except Exception as e:
      return dispatch.error_reply(m, 'internal_error', str(e))
    return self._json_reply(m, _VEHICLE_OBD_SETUP, res)

  def _on_vehicle_data(self, m: Message) -> None:
    data = parse_vehicle_data(m.payload)
    if self._on_vehicle_data_cb is not None:
      self._on_vehicle_data_cb(data)
    self.latest_vehicle_data = data
    self.vehicle_data_updates += 1
    return None

  @staticmethod
  def _negotiated(session: PlpSession | None, service_name: str) -> bool:
    return session is not None and session.agreed is not None and service_name in session.agreed.services

  def send_device_info(self, session: PlpSession | None) -> bool:
    if not self._negotiated(session, 'device'):
      return False
    assert session is not None
    session.send(Message(registry.KIND_NOTIFY, _DEVICE_INFO.service, _DEVICE_INFO.message,
                         _encode_strict_json(self.device_info()), CH_INTERACTIVE, ENC_JSON))
    return True

  def send_vehicle_telemetry(self, session: PlpSession | None, payload: dict) -> bool:
    if not self.enable_vehicle or not self._negotiated(session, 'vehicle'):
      return False
    raw = _encode_strict_json(payload)
    assert session is not None
    session.send(Message(registry.KIND_NOTIFY, _VEHICLE_TELEMETRY.service, _VEHICLE_TELEMETRY.message,
                         raw, CH_REALTIME, ENC_JSON))
    return True

  def send_adas_state(self, session: PlpSession | None, payload: dict) -> bool:
    if not self.enable_drive or not self._negotiated(session, 'drive'):
      return False
    raw = _encode_strict_json(payload)
    assert session is not None
    session.send(Message(registry.KIND_NOTIFY, _DRIVE_ADAS_STATE.service, _DRIVE_ADAS_STATE.message,
                         raw, CH_REALTIME, ENC_JSON))
    return True

  def send_blind_spot(self, session: PlpSession | None, payload: dict) -> bool:
    if not self.enable_perception or not self._negotiated(session, 'perception'):
      return False
    raw = _encode_strict_json(payload)
    assert session is not None
    session.send(Message(registry.KIND_NOTIFY, _PERCEPTION_BLIND_SPOT.service, _PERCEPTION_BLIND_SPOT.message,
                         raw, CH_REALTIME, ENC_JSON))
    return True

  def send_radar_pair_status(self, session: PlpSession | None, payload: dict) -> bool:
    if not self.enable_perception or not self._negotiated(session, 'perception'):
      return False
    raw = _encode_strict_json(payload)
    assert session is not None
    session.send(Message(registry.KIND_NOTIFY, _PERCEPTION_RADAR_PAIR_STATUS.service, _PERCEPTION_RADAR_PAIR_STATUS.message,
                         raw, CH_INTERACTIVE, ENC_JSON))
    return True

  def send_perception_scene(self, session: PlpSession | None, payload: dict) -> bool:
    if not self.enable_perception or not self._negotiated(session, 'perception'):
      return False
    raw = _encode_strict_json(payload)
    assert session is not None
    session.send(Message(registry.KIND_NOTIFY, _PERCEPTION_SCENE.service, _PERCEPTION_SCENE.message,
                         raw, CH_REALTIME, ENC_JSON))
    return True

  def send_obd_status(self, session: PlpSession | None, payload: dict) -> bool:
    if not self.enable_vehicle or not self._negotiated(session, 'vehicle'):
      return False
    raw = _encode_strict_json(payload)
    assert session is not None
    session.send(Message(registry.KIND_NOTIFY, _VEHICLE_OBD_STATUS.service, _VEHICLE_OBD_STATUS.message,
                         raw, CH_INTERACTIVE, ENC_JSON))
    return True

  def send_setting_changed(self, session: PlpSession | None, control_id: str, value: object, source: str = 'device') -> bool:
    if not self._negotiated(session, 'device'):
      return False
    raw = _encode_strict_json({'id': control_id, 'value': value, 'source': source})
    assert session is not None
    session.send(Message(registry.KIND_NOTIFY, _DEVICE_SETTING_CHANGED.service, _DEVICE_SETTING_CHANGED.message,
                         raw, CH_INTERACTIVE, ENC_JSON))
    return True
