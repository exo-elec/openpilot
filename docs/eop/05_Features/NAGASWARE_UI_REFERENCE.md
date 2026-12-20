# Nagasware as a UI reference

Owner decision (2026-12-20): `exo-elec/nagasware` is **reference only**. Nobody develops it further. Its PyQt5
HMI (`pyqt5/`, 1600x600) is the design reference for openpilot's own C++ Qt5 UI. Ideas are ported as native C++
widgets, one widget family per commit, by the lineage plan in
`.claude/skills/qt5-automotive-ui/references/migration_lineage.md` (NGP10 keeps the stock shell; 01M restyles;
02M carries the wide 1600x600 layout). Nothing from nagasware is copied as Python.

Read from nagasware `main` 39fc4cd.

## What nagasware has, and where it lands in openpilot

| Nagasware element (file) | What it does | openpilot status | Lands on |
|---|---|---|---|
| 3-zone onroad view (`config/onroad_view_config.yaml`, `onroad/*`) | Left stream (rear camera or nav map), centre road camera with ADAS overlays, right panel (time, trip stats, vehicle speed), swipe dots to change a side panel | Not built. Lineage step 5.3 (`[500 \| 500 \| 500]` or `[380 \| 840 \| 380]`) | `dev/02M` |
| Top status strip "DynamicIsland" (`ui_files/top_overlay.ui`) | One row of feature icons: ACC, lane keep, lane departure, blind spot, collision warning, AEB, driver attention, traffic sign, parking assist, camera, recording dot | Partly: 02M step 5.2c has a compact top status strip | `dev/02M`, then `dev/01M` at 1024x600 |
| Edge alert border (`onroad/border_overlay.py`) | Gradient from a screen edge, all edges blink in sync or stay solid, colour by severity | Not built. Lineage step 5.3 "4-edge gradient alert border" | `dev/02M` |
| Centre blinker indicator (`onroad/center_indicator_overlay.py`) | Large left/right arrows that flash green with the blinker | Not built as a large indicator | `dev/01M` |
| Set-speed / speed-limit popup (`onroad/message_popup_overlay.py`) | 2 s card when the set speed or the speed limit changes; titles coloured by kind (cruise, limit, warning, info) | Not built | `dev/01M` |
| Centre message (`onroad/center_message_overlay.py`) | Timed warning / info / error text in the centre | Covered by openpilot alerts (`alerts.cc`); keep openpilot's alert system | none |
| Bottom bar (`ui_files/bottom_overlay.ui`) | Large speed, unit, cruise icon, version | Covered by the HUD speed; version belongs offroad | none |
| Trip stats panel (`ui_files/trip_stats_panel_zen.ui`) | Distance, time, average speed, efficiency / eco score | DriveStats exists offroad (EOP10); an onroad right-panel version is part of 5.3 | `dev/02M` |
| Time / date panel (`onroad/time_display_overlay.py`) | Clock and date in a side panel | Part of 5.3 right panel | `dev/02M` |
| Offroad pages (`offroad/*_page.py`) | Cruise, device, driver, DVR, lateral, map, network, software; full-screen keyboard | 01M/02M settings restyle (steps 4.3-4.5, 5.2a/b) and DVR browser (4.9) | `dev/01M`, `dev/02M` |

## Order and limits

- All onroad items above touch the onroad Qt widgets that the other agent's UI-expiry work has reserved
  (`docs/tasks/WORKING.md`). Start them only after that work is pushed into `dev/EOP10` and its claim is released.
- Next safe order once released: edge alert border (02M) -> set-speed popup and centre blinker indicator (01M) ->
  3-zone panels with trip stats and clock (02M).
- Safety: alerts and driver-monitoring warnings keep openpilot's own alert logic and sounds; a nagasware visual may
  restyle them but never hide, delay or replace them.
- `dev/NGP10` stays on the stock comma 3 layout (lineage step 2): none of these move down to NGP10.
