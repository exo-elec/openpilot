# What moves to NavPilot

Owner decision, 2026-12-28 (`docs/DECISIONS.md`): openpilot does driving only, plus at most odometer and trip
totals. Trip planning, battery state of charge (SOC), range, charging planning and every OBD-II feature belong to
NavPilot, which reads a generic BLE ELM327 itself and decodes OBD there.

Nothing below has been deleted. Each item is marked as moving; remove it only on the owner's word, once NavPilot
covers it. Do not add new features of these kinds to openpilot.

## Stays in openpilot

| Item | Branches | Why |
|---|---|---|
| `exopilot/selfdrive/tripd/tripd.py` | all | Odometer, trip A/B and lifetime totals: allowed by the decision. |
| `exopilot/system/dashboard/dashboard.py` | all | Read-only local status page; keep it to driving state and trip totals. |
| `selfdrive/ui/qt/body.cc` charging | all | upstream's comma body robot screen, not a car feature. |
| `exopilot/selfdrive/controls/lib/soc.py`, `pathd/soc.py` | EOP10+ | SOC there means Smart Offset Control (lane offset), not state of charge. |

## Removed from openpilot (EOP10, 01M, 02M), 2026-12-28

The owner answered "change the code now", so these are gone from the code. Git history keeps them.

| Item | What it did | Now |
|---|---|---|
| `exopilot/system/obd2d/` | OBD-II/UDS daemon on SocketCAN, ELM327 command interface, vehicle lookup by VIN. | Removed, with its process, CPU slot and import-test entries. |
| `system/bluetoothd/obd_ble.py` | openpilot's own read-only BLE ELM327 client. | Removed with its `ObdBleDeviceAddr` param and tests. Pair the dongle with NavPilot. |
| `system/bluetoothd/spp.py` | Classic SPP ELM327 bridge for third-party OBD scanner apps. | Removed with the `SPPEnabled` and `SPPAutoReconnect` settings. `SPPPairedDevice` stays as an empty legacy key the UI still reads. |
| `obdCommand`, `obdResponse`, `obdState`, `sppStatus` services | Messages between those daemons. | Removed from `cereal/services.py`. The capnp structs stay, so old logs still read. |
| OBD extras in `vehicle.telemetry` | `plp_session` sent RPM, SOC, temperatures and so on from `obdState`. | No longer sent. Motion fields (standstill, yaw rate) still are. |
| `obd2` accessory and service | `AccessoryStatus.obd2`, `obd2` in the hello's service list, the `vehicle.obd_setup` handler. | Removed from bluetoothd. The PLP registry still defines the messages; openpilot does not handle them. |
| UI `scene.obd_state` | Copied `obdState` for the onroad UI. | Removed. 01M/02M Home has no OBD2 pill any more. |

## Kept, fed by NavPilot

| Item | Role |
|---|---|
| `system/bluetoothd/plp_session.py` `publish_vehicle_data` | Turns NavPilot's PLP `vehicle.data` (SOC, charging, range, temperatures) into `vehicleData`. |
| `exopilot/selfdrive/adaptd/adaptd.py` | Picks the driving personality and acceleration limits. Its only input is `vehicleData` from NavPilot; the `obdState` fallback is gone. Without NavPilot it keeps its last profile until the data times out, then uses the default. |
