#!/usr/bin/env python3
"""Bluetooth daemon for OpenPilot.

Manages PLP v5 over BLE GATT (NavPilot, the device's sole companion app) and the
CornerPilot BLE radar link. OBD-II, including any ELM327 dongle, is NavPilot's own
(docs/DECISIONS.md 2026-12-28).
"""
from __future__ import annotations

import threading
import time

try:
    import warnings
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", ImportWarning)
        import dbus
        import dbus.mainloop.glib
        from gi.repository import GLib
    DBUS_AVAILABLE = True
except ImportError:
    dbus = None
    GLib = None
    DBUS_AVAILABLE = False

from openpilot.common.params import Params
from openpilot.common.swaglog import cloudlog
from exopilot.system.plp.hello import Hello
from exopilot.system.plp.link_share import LinkShare
from exopilot.system.plp.trip_log import LOG_DIR as TRIP_LOG_DIR
from exopilot.system.plp.wifi_nm import NmWifi
from openpilot.system.bluetoothd.link_runner import LinkRunner
from openpilot.system.camstreamd.camstreamd import read_json, write_json
from openpilot.system.bluetoothd import pairing_agent, plp_session, ble_central, plp_gatt, accessory_status, device_controls
from openpilot.system.hardware import HARDWARE
from exopilot.system.plp.companion import (
    CompanionHandlers,
    apply_profile_to_params,
    apply_radar_commission_to_params,
    apply_radar_pair_open_to_params,
    apply_radar_roster_to_params,
    build_device_info,
)
from exopilot.system.plp.locate import LocateSink, publish_horizon_to_params


def _set_adapter_name(bus: dbus.Bus, name: str) -> None:
    """Set the Bluetooth adapter's public name (shown to phones during scan)."""
    try:
        adapter = bus.get_object('org.bluez', '/org/bluez/hci0')
        props = dbus.Interface(adapter, 'org.freedesktop.DBus.Properties')
        props.Set('org.bluez.Adapter1', 'Alias', dbus.String(name))
        cloudlog.info(f'bluetoothd: adapter name set to "{name}"')
    except Exception as e:
        cloudlog.warning(f'bluetoothd: could not set adapter name: {e}')


def _set_adapter_discoverable(bus: dbus.Bus, discoverable: bool = True,
                               timeout: int = 0) -> None:
    """Make adapter discoverable (timeout=0 → always discoverable)."""
    try:
        adapter = bus.get_object('org.bluez', '/org/bluez/hci0')
        props = dbus.Interface(adapter, 'org.freedesktop.DBus.Properties')
        props.Set('org.bluez.Adapter1', 'Discoverable', dbus.Boolean(discoverable))
        props.Set('org.bluez.Adapter1', 'DiscoverableTimeout', dbus.UInt32(timeout))
        props.Set('org.bluez.Adapter1', 'Pairable', dbus.Boolean(True))
        props.Set('org.bluez.Adapter1', 'PairableTimeout', dbus.UInt32(0))
    except Exception as e:
        cloudlog.warning(f'bluetoothd: discoverable setup error: {e}')


def _available_cameras(params) -> tuple[str, ...]:
    """Cameras NavPilot may view: only what this board has and the owner turned on (none on a comma 3)."""
    cams: list[str] = []
    try:
        if params.get_bool('SideCamerasEnabled') and HARDWARE.has_side_cameras():
            cams += ['side_left', 'side_right']
        if params.get_bool('RearCameraEnabled') and HARDWARE.has_rear_camera():
            cams.append('rear')
        cams += ['road', 'wide_road', 'stereo_left', 'stereo_right']     # v4l2d, on every board bluetoothd runs on
    except Exception:   # a board without these detectors has neither camera
        return ()
    return tuple(cams)


class BluetoothD:
    """Main Bluetooth daemon — PLP v5 over BLE GATT and the CornerPilot BLE link."""

    def __init__(self):
        self.params = Params()
        self.enabled = self.params.get_bool('BluetoothEnabled')

        # GLib main loop (required for D-Bus callbacks — pairing agent + GATT)
        self._glib_loop: GLib.MainLoop | None = None
        self._glib_thread: threading.Thread | None = None

        if DBUS_AVAILABLE:
            dbus.mainloop.glib.DBusGMainLoop(set_as_default=True)
            self.bus = dbus.SystemBus()
        else:
            self.bus = None

        # BLE central for CornerPilot side radars — self-gates on BluetoothRadarEnabled.
        # Created BEFORE the session so pairing/roster/commissioning requests resolve against it.
        self.ble_central = ble_central.BLECentral(params=self.params)
        self._last_accessory_fingerprint: tuple | None = None
        self._last_settings_snapshot: dict[str, object] | None = None

        def _is_parked() -> bool:
            if hasattr(self, '_session') and self._session is not None:
                return self._session.is_parked()
            return self.ble_central.is_parked()

        def _open_phone_pair_window() -> None:
            if self.bus:
                _set_adapter_discoverable(self.bus, discoverable=True, timeout=300)

        def _device_info() -> dict:
            info = build_device_info(
                hardware=HARDWARE.get_device_type(),
                requires_pairing=True,
                is_paired=True,
                supported_services=('telemetry', 'adaptiveDriving', 'settings', 'radar'),
            )
            info['parked'] = _is_parked()
            info['settings'] = device_controls.read_settings_snapshot(self.params)
            info['accessories'] = self._build_accessory_snapshot()
            return info

        def _on_radar_roster(cmd):
            roster = apply_radar_roster_to_params(self.params, cmd)
            self.ble_central.invalidate_roster_cache()
            return roster

        def _on_radar_commission(cmd, parked: bool):
            if not parked:
                return {'ok': False, 'error': 'parked_only', 'message': 'Vehicle must be parked for radar commissioning'}
            try:
                if cmd.raw_blob_b64:
                    import base64
                    blob = base64.b64decode(cmd.raw_blob_b64)
                else:
                    blob = ble_central.build_cpg1_commissioning_blob(
                        side=cmd.side or (None if cmd.corners else 'left'),
                        corners=cmd.corners or (),
                        yaw_offset_deg=cmd.yaw_offset_deg,
                        calibrated=cmd.calibrated,
                        upside_down=cmd.upside_down,
                    )
                res = self.ble_central.write_commissioning_blob(cmd.address, blob, parked=parked)
                if res.get('written'):
                    return res
            except ValueError:
                raise
            except Exception as e:
                cloudlog.warning(f'bluetoothd: direct radar commissioning failed ({e}); queueing')
            return apply_radar_commission_to_params(self.params, cmd, parked=parked)

        def _on_camera_request(camera: str, on: bool, parked: bool) -> dict:
            write_json('camera_request.json', {'camera': camera, 'on': on, 't': time.monotonic()})
            return {'ok': True, 'reason': ''}

        def _on_setting_set(control_id: str, value: object) -> object:
            applied = device_controls.apply_setting(
                self.params,
                control_id,
                value,
                on_pair_phone=_open_phone_pair_window,
            )
            self._last_settings_snapshot = device_controls.read_settings_snapshot(self.params)
            self.plp_gatt.send_setting_changed(control_id, applied, source='phone')
            return applied

        # PLP v5 over BLE on its own GATT service — NavPilot's sole companion link.
        # Covers NavPilot remote controls and CornerPilot side radars. OBD-II is NavPilot's own (DECISIONS 2026-12-28).
        plp_companion = CompanionHandlers(
            hardware=HARDWARE.get_device_type(),
            requires_pairing=True,
            is_paired=True,
            enable_vehicle=True,
            enable_drive=True,
            enable_perception=True,
            device_info_provider=_device_info,
            on_profile=lambda cmd: apply_profile_to_params(self.params, cmd),
            on_radar_pair_control=lambda open_window: apply_radar_pair_open_to_params(self.params, open_window),
            on_radar_roster=_on_radar_roster,
            on_radar_commission=_on_radar_commission,
            on_vehicle_data=lambda data: self._session.publish_vehicle_data(data),
            on_setting_set=_on_setting_set,
            is_parked=_is_parked,
        )
        locate_sink = LocateSink(on_horizon=lambda h: publish_horizon_to_params(self.params, h))
        # Wi-Fi share with NavPilot, the LAN link and camera views (owner request 2026-12-30)
        self.link_share = LinkShare(NmWifi(), available_cameras=_available_cameras(self.params),
                                    on_camera_request=_on_camera_request, is_parked=_is_parked,
                                    flag=self.params.get_bool, trip_dir=TRIP_LOG_DIR)
        self.plp_gatt = plp_gatt.PlpGATT(sink=locate_sink, companion=plp_companion, link_share=self.link_share)

        def _lan_setup(session) -> None:
            locate_sink.attach(session)
            plp_companion.attach(session)

        lan_extra = self.link_share.advertised_services(bool(self.link_share.available_cameras))
        lan_hello = Hello(max_payload=16384, max_message=1 << 20, services=plp_gatt.device_hello(plp_companion, lan_extra).services,
                          link='tcp', payload_crc=False)
        self.link = LinkRunner(self.link_share, lambda: self.plp_gatt.session if self.plp_gatt.is_connected() else None,
                               _lan_setup, lan_hello, write_link_file=write_json, read_link_file=read_json)
        self.link.send_scene = plp_companion.send_perception_scene
        self.link.trip_dir = TRIP_LOG_DIR

        # ONE shared session — ensures a single PubMaster per service in this process
        self._session = plp_session.PlpSession(params=self.params, ble_central=self.ble_central, plp_sink=self.plp_gatt)

        self._pairing_agent = None

    def _build_accessory_snapshot(self) -> dict:
        installed = len(self.ble_central.pairs_dump())
        reporting = self.ble_central.reporting_corner_count() if self.ble_central.enabled else 0
        phone_paired = bool(self.params.get_bool('NavPilotPaired'))
        phone_connected = self.plp_gatt.is_connected()
        return accessory_status.build_accessory_status(
            radar_enabled=self.ble_central.enabled,
            radar_installed_corners=installed,
            radar_reporting_corners=reporting,
            phone_paired=phone_paired,
            phone_connected=phone_connected,
        )

    def _publish_accessory_status(self, *, force: bool = False) -> dict:
        snap = self._build_accessory_snapshot()
        fingerprint = (
            snap['radar']['state'], snap['radar']['installed'], snap['radar']['reporting'],
            snap['phone']['state'],
        )
        if force or fingerprint != self._last_accessory_fingerprint:
            self._last_accessory_fingerprint = fingerprint
            accessory_status.publish_accessory_status(self.params, snap)
        return snap

    def _sync_device_settings_to_phone(self) -> None:
        curr = device_controls.read_settings_snapshot(self.params)
        changes = device_controls.diff_settings(self._last_settings_snapshot, curr)
        self._last_settings_snapshot = curr
        if changes and self.plp_gatt.is_connected():
            for cid, val in changes:
                self.plp_gatt.send_setting_changed(cid, val, source='device')

    def _device_name(self) -> str:
        name = self.params.get('DeviceName')
        if name:
            return name.decode() if isinstance(name, bytes) else name
        return 'EXOPILOT'

    def run(self) -> None:
        if not self.enabled:
            cloudlog.info('bluetoothd: disabled')
            return

        # Start GLib main loop in background thread (needed for D-Bus callbacks)
        if DBUS_AVAILABLE and GLib:
            self._glib_loop = GLib.MainLoop()
            self._glib_thread = threading.Thread(
                target=self._glib_loop.run, daemon=True, name='glib_main'
            )
            self._glib_thread.start()
            cloudlog.info('bluetoothd: GLib main loop started')

        # Set device name; discoverable for the pairing window then go dark
        if self.bus:
            _set_adapter_name(self.bus, self._device_name())
            _raw = self.params.get('BluetoothPairWindow') or b'300'
            pair_window = int(_raw.decode() if isinstance(_raw, bytes) else _raw)
            _set_adapter_discoverable(self.bus, discoverable=True, timeout=pair_window)
            cloudlog.info(f'bluetoothd: discoverable for {pair_window}s pairing window')

        # Register BlueZ pairing agent (DisplayOnly → phone must type PIN)
        self._pairing_agent = pairing_agent.register_agent()
        if self._pairing_agent:
            cloudlog.info('bluetoothd: pairing agent registered (DisplayOnly)')
        else:
            cloudlog.warning('bluetoothd: pairing agent not available')

        # Start shared PLP session (one telemetry loop, one pub/sub set)
        self._session.start()
        cloudlog.info('bluetoothd: PLP session started')


        # Start PLP v5 over BLE — NavPilot's only companion link
        if self.bus:
            if self.plp_gatt.setup(self.bus):
                self.plp_gatt.start()
                cloudlog.info('bluetoothd: PLP over BLE started')
            else:
                cloudlog.warning('bluetoothd: PLP over BLE not available')

        # Start BLE central for ESP32 corner radars — only when its param is on.
        # When enabled, ble_central is the SOLE radarCornerTracks publisher (msgq allows
        # one publisher per service — see ble_central.py docstring warning).
        if self.bus and self.ble_central.enabled:
            if self.ble_central.setup(self.bus):
                self.ble_central.start()
                cloudlog.info('bluetoothd: BLE central (corner radars) started')
            else:
                cloudlog.warning('bluetoothd: BLE central not available')

        self.link.start()
        self._publish_accessory_status(force=True)
        cloudlog.info('bluetoothd: running')

        try:
            while True:
                self._publish_accessory_status()
                self._sync_device_settings_to_phone()
                time.sleep(1)
        except KeyboardInterrupt:
            pass
        finally:
            self.stop()

    def stop(self) -> None:
        cloudlog.info('bluetoothd: stopping')
        self._session.stop()
        self.link.stop()
        self.plp_gatt.stop()
        self.ble_central.stop()
        pairing_agent.unregister_agent(self._pairing_agent)
        if self._glib_loop:
            self._glib_loop.quit()
        cloudlog.info('bluetoothd: stopped')


def main():
    daemon = BluetoothD()
    daemon.run()


if __name__ == '__main__':
    main()
