"""Authoritative bridge between PLP `controls.json` IDs and openpilot `Params`.

Allows NavPilot (on the user's phone / Car-Box within easy reach) to control
every windscreen-mounted ExoPilot setting and safe action through one shared
authority, while openpilot remains the single source of truth.

Pure Python (no BlueZ / msgq hard dependency) so host tests verify every
control round-trip and type match against `common/params_keys.h`.
"""
from __future__ import annotations

from collections.abc import Callable

from exopilot.system.plp.companion import PROFILE_MAP

DLON_TO_INT: dict[str, int] = {'highway': 0, 'urban': 1, 'dynamic': 2}
INT_TO_DLON: dict[int, str] = {v: k for k, v in DLON_TO_INT.items()}

_BOOL_PARAM_MAP: dict[str, str] = {
  'bev': 'BEVWidgetEnabled',
  'mute': 'QuietMode',
  'vtsc_enabled': 'VTSCEnabled',
  'mtsc_enabled': 'MTSCEnabled',
  'mslc_enabled': 'MSLCEnabled',
  'brsc_enabled': 'BRSCEnabled',
  'aeb_enabled': 'AEBEnabled',
  'bsd_enabled': 'BSDEnabled',
  'pair_radar': 'BLERadarPairingOpen',
}

_STR_PARAM_MAP: dict[str, str] = {
  'camera_view': 'CameraView',
  'driver_side': 'DriverSide',
  'wide_dock_card': 'WideDockCard',
  'model_selection': 'DeviceModelSelected',
}


def _get_str(params, key: str, default: str = '') -> str:
  if params is None:
    return default
  raw = params.get(key)
  if raw is None:
    return default
  return raw.decode('utf-8', 'ignore').strip() if isinstance(raw, bytes) else str(raw).strip()


def _get_int(params, key: str, default: int = 0) -> int:
  text = _get_str(params, key, '')
  if not text:
    return default
  try:
    return int(round(float(text)))
  except ValueError:
    return default


def _get_float(params, key: str, default: float = 0.0) -> float:
  text = _get_str(params, key, '')
  if not text:
    return default
  try:
    return float(text)
  except ValueError:
    return default


def _get_bool(params, key: str, default: bool = False) -> bool:
  if params is None:
    return default
  gb = getattr(params, 'get_bool', None)
  if callable(gb):
    return bool(gb(key))
  val = params.get(key)
  if val is None:
    return default
  if isinstance(val, bool):
    return val
  s = val.decode('utf-8', 'ignore').strip().lower() if isinstance(val, bytes) else str(val).strip().lower()
  return s in ('1', 'true', 'yes')


def _put_val(params, key: str, val: object) -> None:
  if params is None:
    return
  put = getattr(params, 'put', None)
  if callable(put):
    put(key, val)
    return
  params.put_nonblocking(key, val)


def _put_bool(params, key: str, val: bool) -> None:
  if params is None:
    return
  pb = getattr(params, 'put_bool', None)
  if callable(pb):
    pb(key, bool(val))
    return
  _put_val(params, key, bool(val))


def _remove_key(params, key: str) -> None:
  if params is None:
    return
  rem = getattr(params, 'remove', None)
  if callable(rem):
    rem(key)


def read_settings_snapshot(params) -> dict[str, object]:
  """Read current authoritative device values for every synced control."""
  drive_mode = _get_str(params, 'DriveMode', 'normal').lower()
  if drive_mode not in ('eco', 'normal', 'sport', 'adaptive'):
    drive_mode = 'normal'

  dlon_idx = _get_int(params, 'DlonMode', 2)
  dlon_mode = INT_TO_DLON.get(dlon_idx, 'dynamic')

  camera_view = _get_str(params, 'CameraView', 'road') or 'road'
  driver_side = _get_str(params, 'DriverSide', 'right').lower()
  if driver_side not in ('left', 'right'):
    driver_side = 'right'
  dock_card = _get_str(params, 'WideDockCard', 'surround').lower()
  if dock_card not in ('next_turn', 'surround', 'trip'):
    dock_card = 'surround'

  vol_pct = max(0, min(100, int(round(_get_float(params, 'TTSVolume', 1.0) * 100.0))))
  brightness = max(0, min(100, _get_int(params, 'UIBrightness', 0)))
  sl_offset = max(-30, min(30, _get_int(params, 'SpeedLimitOffset', 0)))

  snap: dict[str, object] = {
    'driving_profile': drive_mode,
    'dlon_mode': dlon_mode,
    'camera_view': camera_view,
    'brightness': brightness,
    'volume': vol_pct,
    'driver_side': driver_side,
    'wide_dock_card': dock_card,
    'model_selection': _get_str(params, 'DeviceModelSelected', ''),
    'speed_limit_offset': sl_offset,
  }
  for cid, key in _BOOL_PARAM_MAP.items():
    snap[cid] = _get_bool(params, key, False)
  return snap


def diff_settings(prev: dict[str, object] | None, curr: dict[str, object]) -> list[tuple[str, object]]:
  """Return `(control_id, new_value)` pairs that changed between two snapshots."""
  if prev is None:
    return []
  return [(k, v) for k, v in curr.items() if prev.get(k) != v]


def apply_setting(
  params,
  control_id: str,
  value: object,
  *,
  on_pair_phone: Callable[[], None] | None = None,
) -> object:
  """Apply a validated `device.setting_set` request to openpilot `Params`.

  Caller (`CompanionHandlers._on_setting_set`) has already checked
  `controls.validate_setting_set()` (parked_only, confirm, type, choice, range)
  and the disengage-never-refused invariant.
  """
  if control_id == 'disengage':
    _put_bool(params, 'RemoteDisengageRequest', True)
    return True

  if control_id == 'driving_profile':
    key = str(value).strip().lower()
    personality, drive_mode = PROFILE_MAP[key]
    _put_val(params, 'LongitudinalPersonality', int(personality))
    _put_val(params, 'DriveMode', str(drive_mode))
    return key

  if control_id == 'dlon_mode':
    key = str(value).strip().lower()
    _put_val(params, 'DlonMode', int(DLON_TO_INT[key]))
    return key

  if control_id == 'brightness':
    val_int = max(0, min(100, int(round(float(value)))))
    _put_val(params, 'UIBrightness', val_int)
    return val_int

  if control_id == 'volume':
    val_int = max(0, min(100, int(round(float(value)))))
    _put_val(params, 'TTSVolume', round(val_int / 100.0, 2))
    return val_int

  if control_id == 'speed_limit_offset':
    val_int = max(-30, min(30, int(round(float(value)))))
    _put_val(params, 'SpeedLimitOffset', val_int)
    return val_int

  if control_id == 'pair_radar':
    open_window = True if value is None else bool(value)
    _put_bool(params, 'BLERadarPairingOpen', open_window)
    return open_window

  if control_id == 'pair_phone':
    if on_pair_phone is not None:
      on_pair_phone()
    return True

  if control_id == 'calibration_reset':
    _remove_key(params, 'CalibrationParams')
    _remove_key(params, 'CameraCalibrationParams')
    _put_bool(params, 'SideRearCalibReset', True)
    return True

  if control_id == 'software_update':
    _put_bool(params, 'UpdaterFetchAvailable', True)
    return True

  if control_id == 'reboot':
    _put_bool(params, 'DoReboot', True)
    return True

  if control_id == 'power_off':
    _put_bool(params, 'DoShutdown', True)
    return True

  if control_id in _BOOL_PARAM_MAP:
    bval = bool(value)
    _put_bool(params, _BOOL_PARAM_MAP[control_id], bval)
    return bval

  if control_id in _STR_PARAM_MAP:
    sval = str(value)
    _put_val(params, _STR_PARAM_MAP[control_id], sval)
    return sval

  return value
