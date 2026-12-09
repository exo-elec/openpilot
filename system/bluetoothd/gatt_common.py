#!/usr/bin/env python3
"""Shared BlueZ/D-Bus GATT plumbing — no protocol logic.

Split out of the old ble_gatt.py (NCP v4.1's Nordic UART BLE service, retired
now that NavPilot is PLP-only) so plp_gatt.py doesn't need to import a module
named after the protocol it isn't using. Constants/decorators/exception
factory only; every GATT service built on top (today: plp_gatt.py) brings its
own UUIDs, D-Bus paths and characteristic classes.
"""
from __future__ import annotations

try:
    import dbus
    import dbus.service
    import dbus.mainloop.glib
    from gi.repository import GLib
    DBUS_AVAILABLE = True
except ImportError:
    dbus = None
    GLib = None
    DBUS_AVAILABLE = False

# dbus.service.method()/.signal() are decorator factories evaluated at
# class-body execution time, so they need working no-op fallbacks even when
# dbus-python isn't installed — callers' classes guard their base class and
# __init__ on DBUS_AVAILABLE, but the class bodies still need to import cleanly.
if DBUS_AVAILABLE:
    dbus_method = dbus.service.method
    dbus_signal = dbus.service.signal
else:
    def _dbus_noop_decorator(*_args, **_kwargs):
        def decorator(func):
            return func
        return decorator
    dbus_method = _dbus_noop_decorator
    dbus_signal = _dbus_noop_decorator

# ── BlueZ / D-Bus interfaces ──────────────────────────────────────────────────
BLUEZ_SVC         = 'org.bluez'
GATT_MGR_IFACE    = 'org.bluez.GattManager1'
LE_ADV_MGR_IFACE  = 'org.bluez.LEAdvertisingManager1'
LE_ADV_IFACE      = 'org.bluez.LEAdvertisement1'
GATT_SVC_IFACE    = 'org.bluez.GattService1'
GATT_CHAR_IFACE   = 'org.bluez.GattCharacteristic1'
PROPS_IFACE       = 'org.freedesktop.DBus.Properties'
OBJMGR_IFACE      = 'org.freedesktop.DBus.ObjectManager'


# ── D-Bus exception types ──────────────────────────────────────────────────────

def _make_exc(name: str):
    if not DBUS_AVAILABLE:
        return type(name, (Exception,), {})
    return type(name, (dbus.exceptions.DBusException,), {'_dbus_error_name': f'org.bluez.Error.{name}'})


NotSupported = _make_exc('NotSupportedException')
InvalidArgs  = _make_exc('InvalidArgsException')
