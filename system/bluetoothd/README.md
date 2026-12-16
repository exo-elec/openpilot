# `system/bluetoothd` — BLE-Only PLP v5 Hub (`NavPilot`, `CornerPilot`, `OBD2`)

`bluetoothd` runs on `dev/EOP10` (`RK3588`) and its UX children (`dev/01M`, `dev/02M`). It manages all Bluetooth links on one adapter:

- **`plp_gatt.py`**: BLE GATT peripheral advertising PLP v5 (`0ac2bfc2-457f-4979-b921-4ff0946bd329`) for **NavPilot** (BLE-only PLP v5).
- **`ble_central.py`**: BLE GATT central connecting to **CornerPilot** (`IWR6843AOP` + `EFR32MG26`, GATT service `7DC4D9A1`, notify `D907C96A`, Link Status v3 `353C5CD0`, parked-only `CPG1` commissioning `5B2C6C9E`).
- **`obd_ble.py`**: Read-only mode-01 BLE ELM327 **OBD2** dongle manager (`FFF0`/`FFE0`/`18F0`/NUS/ISSC).
- **`device_controls.py`**: Authoritative PLP `device.setting_set` / `device.setting_changed` bridge to typed `Params` (`exopilot/system/plp/controls.json`) + `RemoteDisengageRequest`.
- **`accessory_status.py`**: Unified `AccessoryStatus` JSON param (`CornerPilot`, `OBD2`, `NavPilot` neutral labels).
- **`plp_session.py` & `blindspot_payload.py`**: Shared single-process `PubMaster`/`SubMaster` telemetry hub feeding the live PLP v5 sink (`vehicle.telemetry`, `drive.adas_state`, `perception.blind_spot`, `perception.radar_pair_status`).
- **`pairing_agent.py`**: BlueZ passkey pairing agent (`DisplayOnly`).
- **`spp.py`**: Classic RFCOMM ELM327 ASCII passthrough for third-party OBD scanners (never NavPilot).

Verification (host unit tests, no physical adapter required):
```bash
pytest system/bluetoothd/tests/
```
