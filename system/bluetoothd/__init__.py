"""OpenPilot Bluetooth Daemon.

Provides BLE PLP v5 peripheral (NavPilot) and BLE central (CornerPilot side radars).
OBD-II is NavPilot's own (docs/DECISIONS.md 2026-12-28).

Submodules are loaded lazily so pure helpers (`accessory_status`,
`gatt_common`, `blindspot_payload`, `device_controls`) can be imported and tested
on hosts without compiled `msgq` / D-Bus bindings.
"""
from __future__ import annotations

import importlib

__all__ = ['BluetoothD', 'plp_session', 'accessory_status', 'device_controls']


def __getattr__(name: str):
  if name == 'BluetoothD':
    return importlib.import_module('openpilot.system.bluetoothd.bluetoothd').BluetoothD
  if name in ('plp_session', 'accessory_status', 'device_controls', 'ble_central', 'plp_gatt', 'gatt_common', 'blindspot_payload'):
    return importlib.import_module(f'openpilot.system.bluetoothd.{name}')
  raise AttributeError(f'module {__name__!r} has no attribute {name!r}')
