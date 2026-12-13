# dev/NGP10 tasks

Purpose: test firmware jig on the comma 3 (2160x1080), **no BLE**; new firmware
(longitudinal and lateral control, panda, colour-only theme). Hardware limits: keep
additions inert or cheap. Rules and limits for every branch: `docs/BRANCH_PURPOSES.md`.
Work on this branch directly, then rebase EOP10 -> 01M -> 02M onto it.

Status key: done / next / later. "Tested" means host-tested here; "board" means run on a comma 3.

| # | Task | Status | Notes |
|---|---|---|---|
| 1 | Light colour-only theme (`selfdrive/ui/qt/palette.h`) | done, pushed | Stock sizes kept; not rendered on a comma 3 |
| 2 | Reserve `device.setting_set` / `device.setting_changed` in the PLP registry | done, pushed | Planned only; registry loads standalone. Transport-neutral (BLE is the only phone link) |
| 3 | Shared control list (`exopilot/system/plp/controls.json` + loader): id, label, kind, range, parked-only, confirm | next | Data only; parked-only list is a suggestion until the owner confirms |
| 4 | Device-side check: one function that accepts or refuses a `setting_set` from the control list and the vehicle state (speed, gear, engageable) | later | Pure function, no daemon, no Params; host test |
| 5 | Handle `setting_set` / publish `setting_changed` in the PLP session | later | The jig has no BLE and the cable link is gone, so it has no phone link: host tests only. Needs the Params binding, so it belongs on EOP10 |
| 6 | Longitudinal / lateral / panda firmware work | owner-driven | Not started in this effort |

Not here: BLE, Rockchip, layout, OBD2 dongle (EOP10), UX/UI (01M, 02M).
