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

## Moving to NavPilot (EOP10, 01M, 02M)

| Item | What it does now | Note |
|---|---|---|
| `exopilot/system/obd2d/` (`obd2d.py`, `telemetry.py`, `vehicle_db.py`, `adapters/`) | OBD-II/UDS daemon on SocketCAN, ELM327 command interface for `bluetoothd`, vehicle lookup by VIN. Started `always_run` in `exopilot/system/manager/process_config.py`. | All OBD-II. |
| `system/bluetoothd/obd_ble.py` | openpilot's own read-only client for a BLE ELM327 dongle. | A BLE ELM327 takes one connection; pair it with NavPilot only. |
| `system/bluetoothd/spp.py` OBD path | Classic SPP server for third-party OBD scanners. | OBD side only. |
| `system/bluetoothd/plp_session.py` battery fields | Fills `batterySoc`, `chargingStatus`, `chargingPower`, `rangeRemaining` from the link. | Keep the fields readable if NavPilot sends them; openpilot does not compute them. |
| `selfdrive/ui/ui.cc` `scene.obd_state` | Shows OBD values such as battery SOC on the UI. | Leave to NavPilot's screen. |
| `exopilot/selfdrive/adaptd/adaptd.py` | Picks the driving personality and acceleration limits partly from SOC, range and battery/motor temperatures read from OBD. | The driving part stays; its battery inputs would come from NavPilot over PLP instead of openpilot's own OBD. Decide with the owner before changing. |
| `cereal/services.py`, `common/core_config.py` OBD entries | Service and CPU slot for `obd2d`. | Goes with `obd2d`. |
