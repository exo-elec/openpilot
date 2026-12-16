"""Unified accessory state ("installed / connected / searching / not_installed") for
CornerPilot side radars, OBD2 BLE dongle, and NavPilot phone/Car-Box.

Written by `bluetoothd` into the `AccessoryStatus` JSON param so `01M`/`02M` UI
(Home status line, Settings > Devices) and PLP status queries read one consistent
source of truth. openpilot is the product; missing accessories are plain neutral
states ("CornerPilot not installed", "NavPilot not paired", "OBD2 not installed") — never errors.
"""
from __future__ import annotations

import json
import time

STATE_NOT_INSTALLED = 'not_installed'
STATE_NOT_PAIRED = 'not_paired'
STATE_SEARCHING = 'searching'
STATE_CONNECTED = 'connected'
STATE_NO_DATA = 'no_data'
STATE_BLOCKED = 'blocked'

ACCESSORY_PARAM = 'AccessoryStatus'


def _radar_entry(*, enabled: bool, installed_corners: int, reporting_corners: int) -> dict:
  del enabled
  if installed_corners == 0:
    return {'state': STATE_NOT_INSTALLED, 'label': 'CornerPilot not installed', 'installed': 0, 'reporting': 0}
  if reporting_corners >= installed_corners:
    return {'state': STATE_CONNECTED, 'label': f'CornerPilot connected ({reporting_corners}/{installed_corners})', 'installed': installed_corners, 'reporting': reporting_corners}
  if reporting_corners > 0:
    return {'state': STATE_SEARCHING, 'label': f'CornerPilot partial ({reporting_corners}/{installed_corners})', 'installed': installed_corners, 'reporting': reporting_corners}
  return {'state': STATE_SEARCHING, 'label': 'CornerPilot searching', 'installed': installed_corners, 'reporting': 0}


def _obd_entry(obd_status: dict | None) -> dict:
  if not obd_status or not obd_status.get('installed'):
    return {'state': STATE_NOT_INSTALLED, 'label': 'OBD2 not installed', 'sampleAgeS': None}
  st = str(obd_status.get('state', STATE_SEARCHING))
  age = obd_status.get('sampleAgeS')
  labels = {
    STATE_CONNECTED: 'OBD2 connected',
    STATE_SEARCHING: 'OBD2 searching',
    STATE_NO_DATA: 'OBD2 no data',
    STATE_BLOCKED: 'OBD2 blocked',
    STATE_NOT_INSTALLED: 'OBD2 not installed',
  }
  return {'state': st, 'label': labels.get(st, 'OBD2 searching'), 'sampleAgeS': age}


def _phone_entry(*, paired: bool, connected: bool) -> dict:
  if connected:
    return {'state': STATE_CONNECTED, 'label': 'NavPilot connected'}
  if paired:
    return {'state': STATE_SEARCHING, 'label': 'NavPilot searching'}
  return {'state': STATE_NOT_PAIRED, 'label': 'NavPilot not paired'}


def build_accessory_status(
  *,
  radar_enabled: bool = False,
  radar_installed_corners: int = 0,
  radar_reporting_corners: int = 0,
  obd_status: dict | None = None,
  phone_paired: bool = False,
  phone_connected: bool = False,
  now: float | None = None,
) -> dict:
  return {
    'version': 1,
    'updatedAt': round(time.monotonic() if now is None else float(now), 2),
    'radar': _radar_entry(
      enabled=radar_enabled,
      installed_corners=max(0, int(radar_installed_corners)),
      reporting_corners=max(0, int(radar_reporting_corners)),
    ),
    'obd2': _obd_entry(obd_status),
    'phone': _phone_entry(paired=phone_paired, connected=phone_connected),
  }


def publish_accessory_status(params, snapshot: dict) -> str:
  raw = json.dumps(snapshot, separators=(',', ':'))
  if params is not None:
    put_nb = getattr(params, 'put_nonblocking', None)
    put = put_nb if callable(put_nb) else params.put
    try:
      # Cython Params expects a Python dict for ParamKeyType.JSON keys (common/params_keys.h).
      put(ACCESSORY_PARAM, snapshot)
    except TypeError:
      put(ACCESSORY_PARAM, raw)
  return raw
