# dev/NGP10 tasks

Purpose: test firmware jig on the comma 3 (2160x1080). **No BLE and no PLP/NavPilot link here.**
The accelerator for big driving models is the **Chestnut eGPU over USB-C** (NavPilot docs:
"direct Chestnut eGPU acceleration only"). New firmware: longitudinal and lateral control,
panda, colour-only theme. comma 3 hardware limits apply: keep additions inert or cheap.
Rules for every branch: `docs/BRANCH_PURPOSES.md`. Work here directly, then rebase
EOP10 -> 01M -> 02M onto it.

| # | Task | Status | Notes |
|---|---|---|---|
| 1 | Light colour-only theme (`selfdrive/ui/qt/palette.h`) | done, pushed | Stock sizes kept; not rendered on a comma 3 |
| 2 | Support the Chestnut eGPU (USB-C) for the driving model on NGP10 | owner-driven, not started | The current NGP10 tree has no Chestnut code (grep finds none). Needs: what Chestnut is on the wire, the old removed path, how the model runs on it. EOP10 docs say the old Chestnut path was removed on purpose; NGP10 is the only branch that gets it back |
| 3 | Decide what happens to the PLP code still in this tree (`exopilot/system/plp/`, `cable.py`, `plpd.py`) | owner decision | NavPilot's PROJECT_STATUS says BLE/PLP was removed from NGP10, but the tree still has it. Not deleted by this effort |
| 4 | Longitudinal / lateral / panda firmware work | owner-driven | Not started in this effort |

Moved off this branch (2026-12-13): the planned `device.setting_set` / `device.setting_changed`
messages and the shared control list (`controls.json`). They are PLP/BLE concerns, so they now
live on EOP10 (`docs/tasks/EOP10.md`).

Not here: BLE, PLP link to NavPilot, Rockchip, layout, OBD2 dongle (EOP10), UX/UI (01M, 02M).
