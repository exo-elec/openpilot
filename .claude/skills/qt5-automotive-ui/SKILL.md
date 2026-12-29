---
name: qt5-automotive-ui
description: >-
  Use when creating, styling, refactoring or auditing any screen under selfdrive/ui/.
  Design, evolve, and audit Qt 5.15 C++ Widgets/QPainter/QSS automotive HMIs
  for openpilot and ExoPilot across comma 3/3X (2160x1080), 01M (1024x600), and
  02M (1600x600) while gradually converging toward Nagasware UX/UI. Trigger when
  creating, styling, refactoring, or auditing screens, layouts, HUD overlays,
  settings panels, QSS sheets, or theme tokens under selfdrive/ui/.
license: MIT AND BSD-3-Clause
compatibility: >-
  Claude Code, Antigravity, Codex CLI, GitHub Copilot, Cursor, and Gemini CLI.
metadata:
  qt-version: "5.15"
  target: "embedded-automotive-hmi"
  category: "conceptual-and-audit"
  adapted-from: "TheQtCompanyRnD/agent-skills (qt-ui-design, BSD-3-Clause)"
---

# Qt5 Automotive UI Design (openpilot / ExoPilot)

Design and evolve native **C++ Qt 5.15** (`QWidget`, `QPainter`, `QOpenGLWidget`,
Qt Style Sheets) automotive interfaces without breaking proven driving views or
taking big-bang rewrite risk.

Always read the relevant reference before changing code:
- **Tokens & palette:** `references/design_tokens.md`
- **Qt 5.15 QWidget / QPainter / QSS rules:** `references/qt5_widgets_and_qss.md`
- **Branch migration rules (`EDP10 -> NGP10 -> EOP10 -> 01M -> 02M`):** `references/migration_lineage.md`

---

## 0. Context Check (before designing)

Confirm these seven items from the branch and repo state before changing layout
code (do not re-ask items already settled by the branch profile):

1. **Branch & Migration Step** — `dev/EDP10`, `dev/NGP10`, `dev/EOP10`, `dev/01M`, or `dev/02M`?
   Check `references/migration_lineage.md` for what UI scope is allowed on this branch.
2. **Target Hardware & GPU** — comma 3/3X (Snapdragon 845, Adreno), 01M (RK3588, Mali-G610), or 02M (RK3576, Mali-G52). Never assume desktop OpenGL or unlimited CPU rasterisation.
3. **Display Profile** — `2160x1080` (comma 3/3X), `1024x600` (EOP10 / 01M), or `1600x600` (02M wide). Check `common/build_profile.py` and `selfdrive/ui/qt/qt_window.h`.
4. **Design System & Layer** — Reuse `selfdrive/ui/qt/theme.h` + `selfdrive/assets/qss/*.qss` where present (`01M`/`02M`); on earlier branches (`NGP10`/`EOP10`), keep upstream layout intact and only polish controls/bugs. Never invent parallel token vocabularies or raw hex palettes.
5. **Content Priority (Driving vs Parked)** —
   - **Onroad (driving):** Primary = road video + lane/path + current speed + active ADAS mode + critical alerts. Secondary = set speed, speed limit, next turn arrow, blind-spot warning. Tertiary = telemetry/clock.
   - **Offroad (parked):** Primary = mode/status, quick settings access, trip/vehicle summary. Secondary = configuration grouped by driver intent.
6. **Viewing Distance & Environment** — Dashboard/windshield mount (~0.6–1.0 m), vibration, bright daylight glare + night vision preservation.
7. **Locale & Input** — Capacitive touchscreen only (no hover!). Support 30–40% translated string expansion across `selfdrive/ui/translations/main_*.ts` (including CJK, Thai, German, Arabic RTL).

Small targeted edits (fixing clipping, aligning a token, moving a coordinate)
skip full intake; apply Sections 1–4 silently and verify.

---

## 1. Automotive HMI & UX Laws (apply silently, trace every call)

Every structural choice must trace to an explicit principle:

- **Glanceability Budget (NHTSA DOT HS 811 141 / ISO 15007):**
  - Primary driving telemetry (speed, mode, critical alert) must be readable in **<= 0.5 s**.
  - Any onroad interactive touch must complete in **<= 2.0 s** with one hand and minimal eyes-off-road.
  - Never add dense scrolling lists, text input, or multi-step modals to onroad screens.
- **Zero Mode Confusion (ISO 15005 / Naujoks ADAS HMI):**
  - System automation state (`DISENGAGED`, `ALCC`, `ENGAGED`, `OVERRIDE`, `WARNING`, `CRITICAL`) must stay continuously visible and unambiguous.
  - Prevent accidental activation/deactivation; confirm before destructive or actuator-affecting actions.
- **Three-Cue Safety Alarms:**
  - Warnings and critical alarms must pair **colour + shape/icon + explicit text** (plus audible chime where wired). Never convey safety state by colour alone (WCAG 1.4.1 / deuteranopia safe).
- **Inverted Pyramid & Hick's Law:**
  - Critical data leads visually; limit simultaneous choices per row/screen. Group settings by driver task (Device, Connectivity, Driving, Safety, Display; engineering controls behind hidden unlock).
- **Miller's Law & Progressive Disclosure:**
  - Chunk controls into titled sections (`settingsSection`). Keep descriptions collapsed until tapped, and fold engineering/calibration switches behind the `Advanced` unlock.
- **von Restorff Effect & Semantic Colour Discipline:**
  - One primary interactive accent (`theme::PRIMARY` teal `#2f7566`) across buttons, segmented controls, and toggles.
  - **Never** use interactive accent colour on non-interactive labels (e.g. unit captions), and never stack 3–4 competing accent hues on one screen.
- **Wayfinding & Jakob's Law:**
  - Active navigation tabs/items must show a structural indicator (surface fill + accent edge/pill), not just a subtle text-colour tint.
  - Preserve openpilot muscle memory on early branches; converge gradually toward Nagasware chrome and 3-zone wide layout on `02M`.
- **Doherty Threshold:**
  - Touch feedback within 100 ms (`:pressed` / `isDown()` state). Operations > 1 s (map download, OTA update, BT scan) must show explicit progress and cancel path.

---

## 2. Embedded Qt 5.15 C++ Constraints (mandatory overrides)

Desktop web/QML assumptions break on embedded Qt 5.15 Linux/Rockchip boards.
Follow `references/qt5_widgets_and_qss.md` strictly:

1. **Native C++ Qt 5.15 only — no PyQt5, no Qt6, no QML.** PyQt5 OOMs on 8 GB RK3576 and is scheduled for deletion (Phase 6).
2. **Valid Qt 5.15 QSS only.** Ban web CSS (`display: flex`, `gap`, `box-shadow`, `transform`, `@keyframes`, `animation`, `transition`, `position: absolute`, `line-height` on `QLabel`, `@import`). Qt silently drops them.
3. **No global `QWidget { background-color: ... }`.** Many openpilot widgets paint custom backgrounds with `QPainter` and overlay transparent `QLabel`s; a global `QWidget` fill boxes every label. Apply QSS per screen or via `theme::controlStyle(...)`.
4. **No hover states on touchscreens.** Never override `enterEvent`/`leaveEvent` to call `setStyleSheet()` on embedded panels. Style default, `:pressed`, `:checked`, and `:disabled`.
5. **Touch target minimums:** `>= 52 px` height on parked settings controls (`theme::CONTROL_H = 52` on `1024x600`/`1600x600`, `>= 90 px` on `2160x1080`), `>= 56 px` for any onroad tap target (`theme::TOUCH_MIN_H = 56`).
6. **Non-interactive overlays MUST be click-transparent:** Call `setAttribute(Qt::WA_TransparentForMouseEvents, true)` on all PIP camera overlays, alerts, status banners, and pairing PIN overlays so they never swallow taps to underlying buttons (`PersonalityButton`, `BEVWidget`).
7. **Zero synchronous I/O in 20 Hz UI ticks:** Never call `Params().get*()` inside `updateState()` or `paintEvent()`. Cache via `ParamWatcher`.
8. **Mali / Adreno GPU budget:** Keep `QSurfaceFormat::setSamples(4)` (not `16`), avoid `QGraphicsDropShadowEffect`/`QGraphicsBlurEffect` in real-time views, pre-scale pixmaps, set `Qt::WA_OpaquePaintEvent` on full-surface painters, and never overlap HUD bounding boxes.
9. **Typography & Contrast (ISO 15008 / WCAG 2.2):**
   - Body text `>= 4.5:1` contrast; large HUD telemetry `>= 7:1` against video using dark scrims/gradients.
   - Minimum text size at ~0.8–1.0 m dashboard viewing distance: `16 px` metadata/caps, `20–24 px` controls/body (`1024x600`/`1600x600`), scaled `~2x` on `2160x1080`.
   - No fixed-width buttons for translated text; size by padding (`min-width` + horizontal padding) so 30–40% string expansion never clips.

---

## 3. Gradual Migration Discipline (anti-big-bang rule)

Never jump straight from stock openpilot to a full Nagasware rewrite in one step:

| Step | Branch | Display | Permitted UX/UI Scope |
|---|---|---|---|
| 1 | `dev/EDP10` | `2160x1080` | Baseline freeze — skills/docs & bug fixes only |
| 2 | `dev/NGP10` | `2160x1080` | Stock shell preserved; control polish (`FeaturesPanel`, `MapdAreaRows`, `ui_snapshot`) |
| 3 | `dev/EOP10` | `1024x600` | Rockchip HAL UI parity + P0 HUD safety/overlap fixes |
| 4 | `dev/01M` | `1024x600` | Unified Dark Automotive `theme.h` + QSS across Home, Sidebar, Settings, Onroad HUD/Overlays (one screen per commit) |
| 5 | `dev/02M` | `1600x600` | Wide-layout pass (`PANEL_WIDTH=1600`): top horizontal settings tab bar, wide Offroad Home, Nagasware-style 3-zone adaptive onroad & chrome |

Before editing any UI file, confirm the change belongs to the target branch step
and preserves every upstream contract (signal names, `SettingsWindow` panel
lookup by name, `ui_snapshot` CLI flags, `test_boundaries.py` no-prefix rule).

---

## 4. Audit & Verification Loop

When auditing an existing screen, screenshot, or diff, classify every finding:
1. **Critical** — HUD collision/overlap, clipped/unreadable safety info, touch target `< 48 px`, click-swallowing overlay, 20 Hz blocking I/O, contrast `< 4.5:1`, or colour-only safety alarm. Must fix before shipping.
2. **Warning** — Competing accent colours, false interactive affordances, raw hex outside `theme.h`, invalid QSS properties, hover handlers on touchscreen, excessive scroll depth, or i18n clipping risk. Should fix.
3. **Opportunity** — Cleaner Nagasware convergence step, wide-screen ergonomics, or progressive disclosure refinement.

Mandatory verification loop for UI changes:
1. Run deterministic lint:
   `python3 .claude/skills/qt5-cpp-review/references/lint-scripts/qt5_ui_lint.py <changed-files>`
2. Check repo invariants (`exopilot/tests/test_boundaries.py`, no product prefix in code).
3. Build & snapshot offscreen when Qt/scons toolchain is available:
   `scons -j$(nproc) selfdrive/ui/tests/ui_snapshot`
   `QT_QPA_PLATFORM=offscreen selfdrive/ui/tests/ui_snapshot --panel Driving --out /tmp/driving.png`
4. Inspect rendered PNGs (check clipping, overlap, contrast, alignment, touch sizes).
5. Run `/scrutinize` on the final diff and update migration docs in the same commit.
