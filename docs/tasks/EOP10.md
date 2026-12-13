# dev/EOP10 tasks

Purpose: **where our hardware starts (Rockchip RK3588, 1024x600) and where BLE starts.**
Stock openpilot layout, light colours only. BLE devices and protocol/daemon work belong here
or on NGP10 (if transport-neutral). Rules for every branch: `docs/BRANCH_PURPOSES.md`.
Work on this branch directly, then rebase 01M -> 02M onto it.

The phone link is **BLE only**: no USB cable link any more (owner, 2026-12-13), so `cable.py` / `plpd.py` are not used. NGP10 has no PLP and no BLE (Chestnut eGPU jig).

Hub model: corner radars and the OBD2 dongle connect to openpilot over BLE; NavPilot connects
to openpilot only. openpilot is the product; those three are accessories, so the device must
work fully without any of them.

| # | Task | Status | Notes |
|---|---|---|---|
| 1 | Rebased onto NGP10; light colours on the stock layout | done, pushed | `lineage.py` 34 intentional differences (jetlink retired, BLE only) |
| 2 | Reserve `vehicle.obd_setup` / `vehicle.obd_status` and `device.setting_set` / `device.setting_changed` (moved here from NGP10); shared control list `exopilot/system/plp/controls.json` | done, pushed after this commit | Planned only; host-checked standalone (the test file cannot run here) |
| 3 | OBD2 dongle as a BLE central peer next to the radars (`system/bluetoothd/ble_central.py`): scan, pair, forget, reconnect, publish status | next | Needs the dongle's GATT table first (bench); discover characteristics by property, wait for write responses |
| 4 | "Installed / connected / not installed" state for radar, dongle and phone, in one place the UI reads | next | Drives the plain "Radar not installed" wording on 01M/02M; a missing accessory is never an error |
| 5 | Device-side `setting_set` check (control list + vehicle state) and `setting_changed` publish over PLP/BLE | later | Uses `exopilot/system/plp/controls.json` (this branch); needs the Params binding |
| 6 | Retire the on-device classic ELM327 pairing (`OBD2Settings`) once 3 works | later | UI side is a 01M task |
| 7 | Check one BLE adapter as central (radars + dongle) and peripheral (phone) at once | bench | Not run on a board. There is no cable fallback, so this is the main hardware risk: if it fails, the options are a second BLE radio or fewer simultaneous links |
| 8 | OBD2 bench: `ATZ`, `ATE0`, `0100`, `010D` on the BYD with the chosen dongle | bench | BYD software versions may restrict third-party dongles; read-only data, never a control path |

Not here: layout and visual redesign (01M, 02M), anything the comma 3 jig cannot carry (NGP10).
Verification so far is host-only; nothing has run on a board.
