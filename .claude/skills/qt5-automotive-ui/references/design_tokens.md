# ExoPilot Qt5 Design Tokens

> **Update 2026-12-13 (owner): light-only, shared with NavPilot.** There is no dark
> theme on either app. The values in `selfdrive/ui/qt/theme.h` (copied from
> NavPilot `CockpitColors.light`) supersede every Dark Automotive hex below for
> offroad chrome and shared controls; night is the backlight, not a recolour.
> The layout, touch-size, glanceability and three-cue alarm rules in this skill
> are unchanged. Onroad HUD scrims over camera video are not themed by this file.
> The tables below are the superseded dark values, kept until each screen moves.

Single source of truth for painter values (`selfdrive/ui/qt/palette.h`, shared verbatim
with NavPilot `CockpitColors.light`; extended with geometry and QSS helpers in
`selfdrive/ui/qt/theme.h` on `01M`/`02M`) and QSS sheets (`selfdrive/assets/qss/light.qss`).
There is **one light theme**; night is handled by dimming the backlight, never recolouring.
All screens MUST reference these semantic roles instead of raw hex literals.

---

## 1. Colour System (Role-Based Tokens — `selfdrive/ui/qt/palette.h`)

### Surfaces & Chrome (Warm Lavender-White — matches NavPilot `CockpitColors.light`)

| Token (`theme::`) | Hex | Role |
|---|---|---|
| `CANVAS` | `#F5F2FA` | Root window / screen backdrop |
| `BACKGROUND` | `#FBF9FE` | Navigation rail / sidebar / chrome bars |
| `SURFACE` | `#FFFFFF` | Primary cards, settings panel body |
| `SURFACE_ELEVATED` | `#F0ECFA` | Interactive cards, secondary controls, elevated buttons (`CONTROL_BG`) |
| `SURFACE_PRESSED` | `#E2DCF3` | Pressed feedback (`CONTROL_BG_PRESSED`) |
| `BORDER` | `#DCD5EE` | 1 px card borders, section dividers, scrollbar handle |

### Text Hierarchy (WCAG AA/AAA on `SURFACE` `#FFFFFF` and `CANVAS` `#F5F2FA`)

| Token (`theme::`) | Hex | Contrast vs `SURFACE` | Role |
|---|---|---|---|
| `TEXT_PRIMARY` | `#231E3D` | 15.85:1 | Primary offroad titles, values, control labels |
| `TEXT_SECONDARY` | `#4B4668` | 8.84:1 | Subtitles, metric unit labels, chrome metadata |
| `TEXT_MUTED` | `#6B6688` | 5.41:1 | Section headers, descriptions, inactive nav items |
| `TEXT_ON_ACCENT` | `#FFFFFF` | 5.38:1 on `PRIMARY` | Text on `PRIMARY` and `DANGER` fills |

### Interactive Accent (Single Accent Rule — von Restorff)

| Token (`theme::`) | Hex | Role |
|---|---|---|
| `PRIMARY` | `#4C5FD5` | Sole interactive accent: active toggles, selected segmented choice, primary CTA, active nav indicator |
| `PRIMARY_DISABLED` | `#B4BCEE` | Disabled checked toggle / segmented fill |

> **Rule:** Never reintroduce competing accents (`#86FF4E` neon green headers,
> stock `#33AB4C` green next to `#4C5FD5` indigo, or dark `#0d1113`/`#131a1c` cards)
> on light-themed screens.

### Semantic ADAS Status & Safety Alerts (Always Paired with Shape + Text)

| Token (`theme::`) | Hex / RGBA | Meaning |
|---|---|---|
| `GOOD` | `#2F7566` | Healthy hardware / link status (5.44:1 on `SURFACE`) |
| `WARNING` | `#C26A0A` | Amber attention / caution / unknown radar corner (always paired with icon + text) |
| `DANGER` | `#D12F57` | Fault / disconnected / destructive button (`Power Off`, `Reset`) (4.94:1 on `SURFACE`) |
| `DANGER_PRESSED` | `#B8264A` | Pressed destructive button |
| `NEUTRAL` | `#9A95B4` | Off / not-installed / unknown metric bar (non-text indicator; pair with `TEXT_MUTED`/`TEXT_SECONDARY` text) |
| `STATUS_DISENGAGED` | `#173349c8` | Onroad HUD pill: disengaged / standby |
| `STATUS_ALCC` | `#22a0dcf1` | Onroad HUD pill: lateral-only (ALCC active) |
| `STATUS_ENGAGED` | `#178644f1` | Onroad HUD pill: fully engaged |
| `STATUS_OVERRIDE` | `#919b95f1` | Onroad HUD pill: driver override |
| `ALERT_NORMAL` | `#FFFFFFf0` | Light informational onroad alert card (paired with `TEXT_PRIMARY` / `TEXT_SECONDARY`) |
| `ALERT_WARNING` | `#da6f25f1` | Amber attention / caution alert banner (paired with `WHITE` text) |
| `ALERT_CRITICAL` | `#c92231f1` | Red immediate takeover / AEB / blind-spot danger banner (paired with `WHITE` text) |
| `OVERLAY_BORDER` | `rgba(0, 200, 255, 220)` | Resting side-camera PIP border (`3 px`; expands to `12 px` `DANGER` on blind-spot alert) |

---

## 2. Spacing & Corner Radius (4 px / 8 px Grid)

| Scale | `1024x600` / `1600x600` | `2160x1080` (comma 3) | Usage |
|---|---|---|---|
| `SPACE_XS` | `4 px` | `8 px` | Tight icon-text gaps |
| `SPACE_SM` | `8 px` | `16 px` | Intra-card spacing |
| `SPACE_MD` | `16 px` | `24 px` | Card gaps, section margins |
| `SPACE_LG` | `24 px` | `40 px` | Panel padding, page margins |
| `RADIUS_SM` | `8 px` | `12 px` | Small pills, input fields |
| `RADIUS_MD` | `12 px` | `16 px` | Buttons, segmented controls (`CONTROL_RADIUS`) |
| `RADIUS_LG` | `12–16 px` | `24–30 px` | Cards, panels, PIP overlays |

---

## 3. Display Profile Geometry Matrix

| Metric | `2160x1080` (`EDP10`/`NGP10`) | `1024x600` (`EOP10`/`01M`) | `1600x600` (`02M` wide) |
|---|---|---|---|
| Aspect Ratio | `2.00 : 1` | `1.71 : 1` | `2.67 : 1` |
| `isWide` (`w >= 1280`) | N/A (comma stock) | `false` | `true` |
| `BORDER_SIZE` | `30 px` | `30 px` | `24–30 px` |
| `HEADER_HEIGHT` | `420 px` | `250 px` | `220–250 px` |
| Offroad Nav (`01M`/`02M`) | `500 px` stock sidebar | `88 px` rail (`01M`) / `210 px` settings nav | `88 px` rail + `68 px` settings top tab bar (max column `<= 1160 px`) |
| Onroad Layout (`01M`/`02M`) | Stock road + HUD | Rail `88` + main `936` (max 3 floating controls) | Two-zone wide: Rail `88` + Main `1000` + Dock `512` (alerts full width; mirrors on `DriverSide`) |
| Min Touch Height | `90–100 px` | `52 px` (offroad) / `64 px` (driving rail/controls) | `52 px` (offroad) / `64 px` (driving rail/controls) |

---

## 4. Typography Scale (`Inter` + `JetBrains Mono`)

Use at most **3–4 active sizes per screen**; load via `QFontDatabase` (`Inter`
family). Always use `setPixelSize()` on fixed-panel embedded targets so layout
metrics stay deterministic across Linux DPI settings.

| Role | `2160x1080` | `1024x600` / `1600x600` | Weight |
|---|---|---|---|
| Hero HUD Speed | `176 px` | `100 px` | Bold (700) |
| Hero Unit / Set Speed | `66–90 px` | `34–48 px` | Bold / Regular |
| Page Title / Alert Mid | `65–75 px` | `32–42 px` | SemiBold / Bold |
| Control Label / Primary CTA | `45–55 px` | `22–24 px` | Regular / Medium (500) |
| Description / Secondary Value | `38–42 px` | `18–20 px` | Regular (400) |
| Section Header / Metadata | `32 px` | `15–16 px` | SemiBold (600), uppercase, `letter-spacing: 2–3px` |

---

## 5. Five Canonical Settings Controls (`theme::Control`)

Every settings page uses ONLY these five control families (no ad-hoc button shapes):
1. `PRIMARY` — The single primary action of a card/page (`Connect`, `Install`, `Dashboard`).
2. `SECONDARY` — All standard actions (`Review`, `Change`, `Reset`, `Reboot`, `Advanced`, `Forget`).
3. `DANGER` — Destructive or power actions (`Power Off`, `Uninstall`, `Factory Reset`) — always paired with `ConfirmationDialog`.
4. `SEGMENTED` — Exclusive 2–4 choice groups (`Drive Mode`, `Driving Personality`, `Driver Side`, `ALCC Brake`, `Alert Sound`) placed on their own line below the row title so translations never clip.
5. `VALUE` — `QSpinBox` / `QDoubleSpinBox` steppers (`min-height: 52px`, `min-width: 150px`, `40px` touch step arrows).
