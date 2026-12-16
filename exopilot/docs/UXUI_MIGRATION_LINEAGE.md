# ExoPilot Qt5 UX/UI Migration Lineage & Gradual Design Plan

> **2026-12-13 Authority Update:** `docs/BRANCH_PURPOSES.md` and (on `01M`/`02M`) `docs/eop/ui_design/LAYOUT_01M_02M.md` supersede the historical Dark Automotive charcoal palette and 3-zone 02M notes below. All branches from `dev/NGP10` onward share **one light theme** (`selfdrive/ui/qt/palette.h`, identical to NavPilot `CockpitColors.light`; night = backlight dimming); `dev/EDP10` is BYD protocol testing only; `dev/NGP10` & `dev/EOP10` keep stock geometry with light colours; `dev/01M` (1024x600) and `dev/02M` (1600x600 two-zone wide) are strictly UX/UI-only branches.

**Scope:** `openpilot v0.10.0 → dev/NGP10 → dev/EOP10 → dev/01M → dev/02M` (`dev/EDP10` standalone BYD protocol testing)  
**UI Runtime:** Native **C++ Qt 5.15** (`QWidget`, `QPainter`, `QOpenGLWidget`, Qt Style Sheets)  
**Attached Skills:**
- `.claude/skills/qt5-automotive-ui/SKILL.md` (Automotive HMI & Qt 5.15 UX/UI design system, tokens, QSS/QPainter rules, gradual migration guardrails)
- `.claude/skills/qt5-cpp-review/SKILL.md` + `references/lint-scripts/qt5_ui_lint.py` (Deterministic Qt 5.15 C++ & QSS linter + 5-domain manual review)
- `.claude/skills/scrutinize/SKILL.md` (End-to-end outsider verification before commit)

---

## 1. Strategic Direction: Gradual C++ Qt5 Convergence (No Big-Bang Jumps)

Our target visual and ergonomic destination is a **Nagasware-class automotive UX/UI**:
calm cool-charcoal dark chrome (`#0d1113` / `#131a1c` / `#1d2629`), a single disciplined
interactive accent (`#2f7566`), glanceable wide-screen ergonomics (top horizontal tab
bar for parked settings on `1600x600`, adaptive 3-zone onroad layout with unobtrusive
status chrome and clear 3-cue safety warnings), and zero mode confusion.

Two hard engineering constraints govern how we get there:

1. **Native C++ Qt 5.15 only — not PyQt5, not QML/Qt6.**
   - PyPI ships no Linux `aarch64` PyQt5 wheel, and compiling PyQt5 on an 8 GB RK3576
     board OOM-kills (`memory.peak = 7.46 GB`). Native C++ links system `qtbase5-dev`
     (Qt 5.15) directly with Mali GLESv2 (`1.41 ms/frame` NV12 upload).
   - Legacy `nagasware/pyqt5` QSS files (`onroad.qss`, `offroad.qss`, `navigation.qss`)
     contain dozens of non-Qt web CSS properties (`display: flex`, `gap`, `box-shadow`,
     `transform`, `@keyframes`, `animation`, `transition`, `position: absolute`,
     `text-transform`, `@import`) that Qt 5.15's QSS parser silently drops. We adopt
     Nagasware's **visual hierarchy, layout grammar, and interaction model**, translated
     cleanly into native C++ `QLayout` / `QPainter` / valid Qt 5.15 QSS.
2. **Gradual migration across branches — never jump too far in one step.**
   - Each branch owns a strictly bounded UX/UI delta so proven driving baselines stay
     stable, diffs stay reversible, and every step passes static lint + offscreen
     `ui_snapshot` verification before advancing to the next branch.

3. **Single brand — ExoPilot only.**
   - Every user-facing screen, dialog, card, and onboarding flow uses **ExoPilot**.
     Zero legacy product branding remains in tracked UI sources or captures.

---

## 2. Lineage Map: `openpilot → EDP10 → NGP10 → EOP10 → 01M → 02M`

```mermaid
flowchart LR
  OP["openpilot v0.10.0\n2160x1080 · Stock C++ Qt5"] --> EDP["Step 1: dev/EDP10\n2160x1080 · DPPanel + ModelSelector\n(UX frozen, skills & lint attached)"]
  OP --> NGP["Step 2: dev/NGP10\n2160x1080 · FeaturesPanel + MapdAreaRows\n+ ui_snapshot + control polish"]
  NGP --> EOP["Step 3: dev/EOP10\n1024x600 · Rockchip HAL Qt5\n+ BEV/PIP/BT/DriveStats + P0 HUD/RT fixes"]
  EOP --> M1["Step 4: dev/01M\n1024x600 · Dark Automotive theme.h/QSS\n+ Home/Sidebar/Settings/HUD cohesion"]
  M1 --> M2["Step 5: dev/02M\n1600x600 wide · PANEL_WIDTH=1600\n+ Top-tab Settings + Wide Home/Onroad"]
  M2 --> NAG["Target: Nagasware-grade C++ Qt5\n1600x600 3-Zone Onroad Panels +\nFull Map/DVR/Voice + Phase 6 PyQt5 Removal"]
```

### Per-Branch UX/UI Contract & Current State

| Step | Branch | Target Hardware & Display | Current UI Baseline | Gradual Step Scope (What Changes Here) | Explicitly Deferred (Do NOT Jump) |
|---|---|---|---|---|---|
| 0 | `openpilot v0.10.0` | comma 3/3X (`2160x1080`) | Stock `#000`/`#292929` inline QSS, `500px` settings sidebar, `300px` home sidebar | Upstream reference only | — |
| 1 | `dev/EDP10` | comma 3/3X (`2160x1080`) | DragonPilot `DPPanel`, `ModelSelector`, camera DM | Attach Qt5 UX/UI & review skills + lineage docs; zero visual disruption | Theme tokens, panel restructuring |
| 2 | `dev/NGP10` | comma 3/3X (`2160x1080`) | `FeaturesPanel`, `MapdAreaRows`, upstream `NavigationPanel`, `ui_snapshot`, SAM | Keep `2160x1080` openpilot shell; fix raw unstyled `QComboBox` rows, remove `U+3000` fake indent, clean section headers | Dark Automotive palette swap, top tabs, Rockchip widgets |
| 3 | `dev/EOP10` | RK3588/RK3576 (`1024x600`) | Rockchip C++ Qt5 (`ExoPilotPanel`, `BluetoothUI`, `DriveStats`, `BEVWidget`, `OverlayCameraWidget`, enhanced `HudRenderer`) | Fix P0 safety/RT bugs: `HudRenderer` nav-pill/set-speed overlap & speed-limit circle text overflow, `BEVWidget` 20 Hz `Params()` I/O stall, invalid `line-height` QSS, safe `std::stod` parsing | Full `01M` Dark Automotive theme restyle |
| 4 | `dev/01M` | RK3588 (`1024x600`) | Phase 4.1 (`theme.{h,cc}` + `assets/qss/`), 4.2 (dark Sidebar), 4.4b (6-panel Settings + hidden Advanced + `DriveMode` card + `PersonalityButton`) | **Phase 4.3 Offroad Home + 4.4 Settings cohesion + 4.6a HUD fixes**: unify `OffroadHome`/`DriveStats`/`SetupWidget`/`Sidebar`/`SettingsWindow`/`Toggle` onto `theme.h` Dark Automotive tokens, add active nav accent bar, remove neon-green/royal-blue clash & touch hover churn, carry EOP10 P0 HUD/BEV fixes | `1600x600` wide-screen top tab bar & 3-zone onroad panels |
| 5 | `dev/02M` | RK3576 (`1600x600` wide) | Previously 0 lines of `selfdrive/ui/qt/` diff vs `01M`; `qt_window.h` still hardcoded `1024x600` | **Phase 5.1/5.2 Wide Layout Pass**: wire `DISPLAY_SIZE=(1600,600)` into `qt_window.h` via `SConscript`, switch wide Settings (`w >= 1280`) to Nagasware horizontal top tab bar + max-width readable column, wide-aware `HudRenderer` + compact top chrome strip + Nagasware-proportioned side camera PIP wings | Full swipeable 3-zone side-panel host (`PanelHost`), full-screen vector map swipe, DVR player, Voice popup, Phase 6 PyQt5 deletion |

---

## 3. Concrete Audit Findings Resolved Along the Lineage

Audit performed with `.claude/skills/qt5-cpp-review/references/lint-scripts/qt5_ui_lint.py`
and manual inspection of C++ sources plus rendered `01M` screenshots (`docs/eop/ui_design/01m/*.png`):

| Severity | Branch(es) | Location | Finding | Resolution |
|---|---|---|---|---|
| **Critical (P0)** | `02M` | `selfdrive/ui/qt/qt_window.h` & `SConscript` | `PANEL_WIDTH` hardcoded to `1024` even on `02M` (`DISPLAY_SIZE=(1600, 600)`); only `ui_snapshot` received `1600` | Pass `PANEL_WIDTH`/`PANEL_HEIGHT` from `common/build_profile.py` in `SConscript` to `qt_env` (fallback `1024x600`) |
| **Critical (P0)** | `EOP10`, `01M`, `02M` | `selfdrive/ui/qt/onroad/hud.cc` | `drawNavInstruction()` drew at `(20, 20, 180x130)` directly on top of `drawSetSpeed()` (`27, 25`) and `drawSpeedLimit()` (`cx=193, cy=90`) | Stack `drawNavInstruction()` cleanly below `SetSpeed` (`y = is_cruise_available ? 170 : 25`) |
| **Critical (P0)** | `EOP10`, `01M`, `02M` | `selfdrive/ui/qt/onroad/hud.cc` | `drawSpeedLimit()` rendered `InterFont(52, Bold)` inside a `radius = 28` (`56 px` outer / `48 px` inner) circle — 3-digit limits (`100`/`120`) overflowed the red ring | Increase `radius = 36` (`72 px`) with dynamic font (`34 px` for `<= 2` digits, `26 px` for `3+` digits) and clear gap from `SetSpeed` |
| **Critical (P0)** | `EOP10`, `01M`, `02M` | `selfdrive/ui/qt/onroad/bev_widget.cc:16` | Unthrottled `Params().getBool("BEVWidgetEnabled")` executed on every 20 Hz `updateState()` tick + unconditional `update()` even when disabled | Cache via `ParamWatcher` in constructor and repaint only on actual state change |
| **Major (P1)** | `EOP10`, `01M`, `02M` | `selfdrive/ui/qt/widgets/drive_stats.cc` | Invalid Qt5 QSS `line-height: 160%` (`QSS-008`), uncaught `std::stod()` on persisted trip params (`RT-002`), hover `setStyleSheet()` churn in `enterEvent`/`leaveEvent` (`HMI-005`) | Remove invalid `line-height` and touch hover overrides; parse safely via `safe_stod()` |
| **Major (P1)** | `01M`, `02M` | `home.cc`, `drive_stats.cc`, `sidebar.cc`, `settings.cc`, `toggle.cc` | Offroad Home mixed 4 competing accent hues (`#86FF4E` neon green, `#465BEA` interactive blue on non-interactive unit captions, `#1b9ffa`, `#2f7566`), `44 px` Dashboard button (`< 52 px` touch min), stock green `#33AB4C` toggle clashing with `#2f7566` segmented controls, colour-only active Settings nav | Unify on `theme.h` Dark Automotive tokens (`BG`/`SURFACE`/`SURFACE_RAISED`/`OUTLINE`/`PRIMARY`/`TEXT*`), `52 px` primary Dashboard CTA, teal active toggle track, structural left accent indicator on active Settings nav |
| **Major (P1)** | `NGP10` | `selfdrive/ui/qt/offroad/features_panel.cc` | 4 raw unstyled `QComboBox` rows (~30 px tall on `2160x1080`), fake `U+3000` full-width-space indent (`HMI-003`), flat unstyled section labels | Automotive-height styled `QComboBox` (`min-height: 88px`), clean `Auto Lane Change Delay:` label, styled section headers |

---

## 4. Remaining Gradual Milestones Toward Full Nagasware UX/UI

Each milestone lands as a single-purpose, independently verifiable commit:

1. **[Done `2026-12-07`] Milestone M1 (`01M` → inherited by `02M` — Phase 4.4 BT / 4.5 / 4.6 / 4.7):**
   - Fixed Bluetooth empty-state overflow & raw-HTML `BluetoothDeviceButton` bug (`bluetooth.{h,cc}`), fixed `TermsPage` layout leak & Dark Automotive onboarding (`onboarding.cc`), resolved top-right `SAM` vs `PersonalityButton` overlap (`hud.cc`, `buttons.cc`), added 45°-mitered 4-edge peripheral warning gradients + `600 px` `FULL` alert layout fix + `880 px` wide centered alert banners (`alerts.cc`), and clipped `BEVWidget` inside rounded Dark Automotive card with lead-speed scrim & wide `156x204` sizing (`bev_widget.cc`, `annotated_camera.cc`).
2. **Milestone M2 (02M — Phase 5.2d Nagasware 3-Zone Onroad Panels):**
   - Add opt-in C++ `PanelHost` (`Left` + `Right` dock panels flanking the central road camera at `1600x600`, swipe to cycle `{none, nav_map, rear_camera, trip_stats, vehicle_speed}`, press-and-hold to swap, auto-suppressed on critical alerts) matching `selfdrive/ui/views/onroad.py` and `nagasware/pyqt5` without PyQt5.
3. **Milestone M3 (01M → 02M — Phase 4.8–4.11):**
   - Full-screen offline vector map swipe view (Valhalla + PMTiles), DVR browser/player (MPP decode), and Voice assistant popup in C++ Qt5.
4. **Milestone M4 (01M → 02M — Phase 6 Cleanup):**
   - Delete the PyQt5 reference tree (`selfdrive/ui/{views,components,styles,settings}`), `scripts/ensure_pyqt5.sh`, and `PyQt5` dependency once every C++ Qt5 screen is hardware-verified on RK3588 (`01M`) and RK3576 (`02M`).

---

## 5. Verification Workflow (Every UI Commit)

```bash
# 1. Deterministic Qt5 C++ & QSS lint (zero errors required on changed files)
python3 .claude/skills/qt5-cpp-review/references/lint-scripts/qt5_ui_lint.py selfdrive/ui/qt/ selfdrive/assets/qss/

# 2. Boundary / no-prefix invariant check
python3 -m pytest exopilot/tests/test_boundaries.py

# 3. Offscreen visual verification (when scons/Qt build is available)
scons -j$(nproc) selfdrive/ui/tests/ui_snapshot
QT_QPA_PLATFORM=offscreen selfdrive/ui/tests/ui_snapshot --panel Driving --out /tmp/driving.png
```

---

## 6. Visual Capture Review Loop (`2026-12-07`, Qt 5.15 Offscreen)

Every modified screen was compiled against real `theme.{h,cc}`, `toggle.{h,cc}`, bundled `Inter-*.ttf` fonts, and compiled `assets.qrc` QSS via `QT_QPA_PLATFORM=offscreen` at both `1024x600` (`01M`) and `1600x600` (`02M`), inspected visually, fixed, and re-captured:

| Round | Target | Visual Finding Caught on Capture | Fix Verified in Round 2 |
|---|---|---|---|
| R1 → R2 | `01M` Home (`1024x600`) | 4-digit `DriveStats` distance (`3840`) crowded adjacent columns (`142`, `64`) | Narrowed right column `350→330 px`, added `horizontalSpacing(12)`, equal column stretch, `29 px` numbers (`36 px` wide) |
| R1 → R2 | `01M` Sidebar (`1024x600`) | Status cards (`h=85` at `180/265/350/435`) touched each other with `0 px` gap | Reduced height to `76 px` with crisp `8 px` gaps (`178/262/346/430`) and aligned `home_btn` (`y=516`, `w=230`) |
| R1 → R2 | `01M`/`02M` Settings | Rounded active nav border (`border-radius: 10px` + `border-left: 4px`) created corner wedge | Asymmetric corner radii (`2 px` on accent edge, `8–10 px` opposite) + `1 px` `QStackedWidget` border only |
| R1 → R2 | `01M`/`02M` HUD | `drawNavInstruction` pill (`Qt::NoPen`) blended into dark night sky vs bordered `SetSpeed` | Matched `2 px` translucent outline (`rgba(255,255,255,65)`) + verified `120` 3-digit ring fit & zero nav overlap |
| R1 → R2 | `02M` Wide PIP (`1600x600`) | `25% × 72%` side wing at `x=16, y=84` overlapped vertical `"BLIND SPOT"` label & upper HUD band | Repositioned wide wings to `24% × 62%` at `y=172`, `inset=64 px` — clear of top badges, BSD bar, and center ADAS corridor |
| M1 R1 → R2 | `01M`/`02M` Alerts | 4-edge gradient corners double-accumulated alpha (`200+200`); `FULL` critical alert let HUD bleed through | Replaced corner rects with 45°-mitered trapezoids (`drawEdgeGlow`) and elevated `FULL` fill alpha to `0xfa` |
| M1 R1 → R2 | `01M`/`02M` BEV + HUD | `SAM` badge overlapped top-right `PersonalityButton`; `-8 km/h` BEV lead label crossed white lane lines | Anchored `SAM` + clock left of `PersonalityButton` (`x = w - pill_w - 156`); added dark scrim pill behind BEV lead speed |
| M1 R1 | `01M`/`02M` BT + Onboarding | Verified word-wrapped Bluetooth cards/empty-state (zero overflow, zero raw HTML) and Dark Automotive `TermsPage` | Passed clean in Round 1 on both `1024x600` and `1600x600` |

Verified captures live in `docs/eop/ui_design/01m/` (`home_dark_automotive`, `settings_driving_dark`, `settings_bluetooth_dark`, `onboarding_terms_1024x600`, `onroad_hud_1024x600`, `onroad_alert_mid_1024x600`, `onroad_alert_full_1024x600`) and (on `dev/02M`) `docs/eop/ui_design/02m/` (`home_wide_1600x600`, `settings_driving_wide_1600x600`, `onroad_hud_wide_1600x600`, `onroad_wide_alerts_bev_1600x600`, `onboarding_terms_1600x600`).

