"""OpenPilot Bluetooth Daemon.

Provides BLE PLP v5 peripheral (NavPilot), BLE central (CornerPilot side radars
and read-only OBD2 BLE dongle), and Classic SPP ELM327 bridge.

Submodules are loaded lazily so pure helpers (`obd_ble`, `accessory_status`,
`gatt_common`, `blindspot_payload`, `device_controls`) can be imported and tested
on hosts without compiled `msgq` / D-Bus bindings.
"""
from __future__ import annotations

import importlib

__all__ = ['BluetoothD', 'spp', 'plp_session', 'obd_ble', 'accessory_status', 'device_controls']


def __getattr__(name: str):
  if name == 'BluetoothD':
    return importlib.import_module('openpilot.system.bluetoothd.bluetoothd').BluetoothD
  if name in ('spp', 'plp_session', 'obd_ble', 'accessory_status', 'device_controls', 'ble_central', 'plp_gatt', 'gatt_common', 'blindspot_payload'):
    return importlib.import_module(f'openpilot.system.bluetoothd.{name}')
  raise AttributeError(f'module {__name__!r} has no attribute {name!r}')
