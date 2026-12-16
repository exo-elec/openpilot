> **Owner decisions, 2026-12-13 (supersedes Dark Automotive & 3-zone 02M below):**
> - **One light theme** (`selfdrive/ui/qt/palette.h`, same hex values as NavPilot `CockpitColors.light`); night = backlight dimming.
> - `dev/EDP10`: BYD protocol testing only (standalone orphan history).
> - `dev/NGP10`: comma 3 firmware jig — no BLE, no PLP, direct Chestnut eGPU (USB-C), stock 2160x1080 layout + light colours (`palette.h`).
> - `dev/EOP10`: Rockchip RK3588, 1024x600 — where hardware, BLE, and BLE-only PLP start; stock openpilot layout + light colours (`palette.h`).
> - `dev/01M`: RK3588, 7" 1024x600 — UX/UI only (88 px rail, Home status line + cards, driver side Left/Right, light theme).
> - `dev/02M`: RK3576, 9.1" 1600x600 wide bar — UX/UI only (two-zone wide layout: 88 px rail + 1000 px main + 512 px selectable dock, driver side Left/Right).
> The authority is `docs/BRANCH_PURPOSES.md` and `docs/eop/ui_design/LAYOUT_01M_02M.md`.

# Gradual UX/UI Migration Lineage (`openpilot -> Nagasware C++ Qt5`)

This project migrates from stock openpilot v0.10.0 UX/UI toward Nagasware's
automotive UX/UI **one low-risk step per branch** in native C++ Qt 5.15 — never
via a risky big-bang rewrite and never via PyQt5 (which OOMs on 8 GB RK3576).

---

## Branch Lineage & UX/UI Scope Contract

```text
openpilot v0.10.0 (comma 3/3X, 2160x1080, stock C++ Qt5)
  ├── dev/EDP10  (comma 3/3X, 2160x1080, DragonPilot DPPanel + ModelSelector)
  └── dev/NGP10  (comma 3/3X, 2160x1080, FeaturesPanel + MapdAreaRows + ui_snapshot)
        └── dev/EOP10  (RK3588/3576 HAL, 1024x600, C++ Qt5 + BEV/PIP/BT/DriveStats)
              └── dev/01M  (RK3588, 1024x600, themed Dark Automotive C++ Qt5)
                    └── dev/02M  (RK3576, 1600x600 wide, Nagasware-grade C++ Qt5)
```

### Step 1 — `dev/EDP10` (`2160x1080`, comma 3/3X)
- **Allowed:** Skills, documentation, critical crash/safety fixes only.
- **Forbidden:** Theme overhaul, settings reorganization, layout jumps. Keep DragonPilot 0.10.0 UX predictable.

### Step 2 — `dev/NGP10` (`2160x1080`, comma 3/3X)
- **Allowed:** Stock openpilot `2160x1080` shell preserved; polish `FeaturesPanel` control usability (touch-sized styled `QComboBox`, clean section separators, remove fake full-width-space indent), keep `MapdAreaRows` & `ui_snapshot` portable.
- **Forbidden:** Changing stock `SettingsWindow` navigation structure, removing `2160x1080` proportions, or pulling Rockchip-specific panels down into `NGP10`.

### Step 3 — `dev/EOP10` (`1024x600`, RK3588/RK3576 HAL)
- **Allowed:** HAL-backed widget parity (`BluetoothUI`, `BEVWidget`, `OverlayCameraWidget`, `DriveStats`, `OBD2Settings`, `OpenBLTUpdateWidget`) and P0 onroad safety/legibility fixes (`HudRenderer` overlap & speed-limit circle overflow, `ParamWatcher`, `WA_TransparentForMouseEvents`).
- **Forbidden:** Prematurely porting `01M`'s full visual restyle or `02M`'s wide-screen chrome down into `EOP10`.

### Step 4 — `dev/01M` (`1024x600`, RK3588 themed C++ Qt5)
Gradual Phase 4 migration (one screen / concern per commit):
- `4.1` Theme tokens & QSS (`theme.{h,cc}`, `assets/qss/*.qss`) — done.
- `4.2` Main window stack & dark Sidebar — done.
- `4.3` Offroad Home cohesion (`home.cc`, `drive_stats.cc`, `sidebar.cc`, `assistant_card.cc`: unified Dark Automotive palette, eliminate neon-green + royal-blue clash & hover repaints).
- `4.4` Settings visual cohesion (`settings.cc`, `toggle.cc`, `theme.h`: unified `BG`/`SURFACE`/`OUTLINE`, active nav indicator bar, unified `PRIMARY` teal toggles).
- `4.5` Onboarding & remaining panel cleanup (unread-settings audit).
- `4.6` Onroad HUD & alerts restyle (P0 overlap/overflow fixes first, then token alignment & status clarity).
- `4.7` Side/rear overlays, blind-spot bands, BEV alignment.
- `4.8–4.11` Navigation view / swipe full-screen vector map, DVR browser, Voice popup.

### Step 5 — `dev/02M` (`1600x600` wide, RK3576 — Nagasware UX/UI convergence)
Carries all of `01M` and adds wide-layout adaptations gated on `theme::isWide(...)` (`width >= 1280`):
- `5.1` Build profile (`DISPLAY_SIZE = (1600, 600)`) wired into **both** `ui_snapshot` AND `qt_window.h` (`PANEL_WIDTH`/`PANEL_HEIGHT`) via `SConscript`.
- `5.2a` **Wide Settings Navigation**: top horizontal tab bar (`64 px` tall) replacing the `210 px` left sidebar on `1600x600`, with readable max-width content column (`<= 1160 px`) so labels and toggles stay visually paired.
- `5.2b` **Wide Offroad Home**: balanced wide dashboard proportions on `1600x600`.
- `5.2c` **Wide Onroad HUD & PIPs**: wide-aware HUD anchoring, compact top chrome status strip, and Nagasware-proportioned side camera wings (`25%` width × `72%` height) keeping the center ADAS corridor unobstructed.
- `5.3` **Nagasware 3-Zone Onroad Panels** (next milestone): optional left/right swipeable/swappable telemetry/map/camera dock panels (`[500 | 500 | 500]` or `[380 | 840 | 380]`), 4-edge gradient alert border, and full Phase 6 PyQt5 deletion once C++ parity passes on RK3576 hardware.

---

## Anti-Jump Guardrails (Never Skip)
1. **One screen or widget family per commit** — every UI commit must be independently reviewable and revertible.
2. **Never break `ui_snapshot` selectors** — panel button names (`Device`, `WiFi`, `Bluetooth`, `Driving`, `Safety`, `Display`, hidden `Advanced`) and `SettingsWindow::setCurrentPanel()` name lookup must keep working.
3. **Never touch `exopilot/selfdrive/controls/` in a UI commit** — keep lineage gates (`exopilot/tools/lineage.py`) and control loops untouched.
4. **Never introduce product prefixes** (`test_boundaries.py` enforces zero `ngp_`/`eop_`/`Eop*`/`Ngp*` in code files).
