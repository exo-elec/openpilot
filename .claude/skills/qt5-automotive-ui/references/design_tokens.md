# ExoPilot Qt5 Design Tokens

> **Update 2026-12-13 (owner): light-only, shared with NavPilot.** There is no dark
> theme on either app. The values in `selfdrive/ui/qt/theme.h` (copied from
> NavPilot `CockpitColors.light`) supersede every Dark Automotive hex below for
> offroad chrome and shared controls; night is the backlight, not a recolour.
> The layout, touch-size, glanceability and three-cue alarm rules in this skill
> are unchanged. Onroad HUD scrims over camera video are not themed by this file.
> The tables below are the superseded dark values, kept until each screen moves.

Single source of truth for painter values (`selfdrive/ui/qt/theme.h`) and QSS
sheets (`selfdrive/assets/qss/*.qss`). All `01M`/`02M` screens MUST reference
these semantic roles instead of raw hex literals.

---

## 1. Colour System (Role-Based Tokens)

### Surfaces & Chrome (Cool Dark Charcoal — low glare, high video contrast)

| Token (`theme::`) | Hex | Role |
|---|---|---|
| `BG` | `#0d1113` | Root window / screen backdrop (near-black cool ground) |
| `SURFACE` | `#131a1c` | Primary cards, settings panel body, sidebar, chrome bars |
| `SURFACE_RAISED` | `#1d2629` | Interactive cards, inactive controls, elevated buttons, nav pill |
| `OUTLINE` | `#2a3639` | 1 px card borders, section dividers, subtle structural separation |
| `CONTROL_BG` | `#1d2629` | Default secondary/value control fill (matches `SURFACE_RAISED`) |
| `CONTROL_BG_PRESSED` | `#2a3639` | Pressed state for secondary controls |

### Text Hierarchy (WCAG AA/AAA on `#0d1113` and `#131a1c`)

| Token (`theme::`) | Hex | Contrast vs `SURFACE` | Role |
|---|---|---|---|
| `WHITE` | `#ffffff` | 17.5:1 | Primary HUD telemetry over scrim, active button text |
| `TEXT` | `#e6ebea` | 14.7:1 | Primary offroad titles, values, control labels |
| `TEXT_SECONDARY` | `#b3c0c0` | 9.8:1 | Subtitles, metric unit labels, chrome metadata |
| `TEXT_MUTED` | `#7c8b8d` | 5.2:1 | Section headers, descriptions, inactive nav items |
| `TEXT_DISABLED` | `#5c6b6d` | 3.3:1 | Disabled controls only |

### Interactive Accent (Single Accent Rule — von Restorff)

| Token (`theme::`) | Hex | Role |
|---|---|---|
| `PRIMARY` | `#2f7566` | Sole interactive accent: active toggles, selected segmented choice, primary CTA (`Connect`, `Install`, `Dashboard`, `Drive Mode`), active nav indicator |
| `PRIMARY.lighter(125)` | `#3b927f` | Pressed state for primary buttons |

> **Rule:** Never reintroduce competing accents (`#86FF4E` neon green headers,
> `#465BEA` royal blue non-interactive unit labels, or stock `#33AB4C` toggle
> green next to `#2f7566` teal) on themed `01M`/`02M` screens.

### Semantic ADAS Status & Safety Alerts (Always Paired with Shape + Text)

| Token (`theme::`) | Hex / RGBA | Meaning |
|---|---|---|
| `STATUS_DISENGAGED` | `#173349c8` | Disengaged / standby |
| `STATUS_ALCC` | `#22a0dcf1` | Lateral-only (ALCC active, longitudinal manual) |
| `STATUS_ENGAGED` | `#178644f1` | Fully engaged (lateral + longitudinal) |
| `STATUS_OVERRIDE` | `#919b95f1` | Driver gas/steering override |
| `ALERT_NORMAL` | `#151515f1` | Informational onroad alert |
| `ALERT_WARNING` | `#da6f25f1` | Amber attention / caution warning |
| `ALERT_CRITICAL` | `#c92231f1` | Red immediate takeover / AEB / blind-spot danger |
| `GOOD` | `#1b9ffa` | Healthy hardware status card bar (sidebar TEMP/WIFI) |
| `WARNING` | `#ffc900` | Degraded hardware / caution status bar |
| `DANGER` | `#c92231` | Fault / disconnected Panda / destructive button (`Power Off`, `Reset`) |
| `INACTIVE` | `#545454` | Off / unavailable status bar |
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
| `RADIUS_MD` | `10 px` | `16 px` | Buttons, segmented controls (`CONTROL_RADIUS`) |
| `RADIUS_LG` | `12–16 px` | `24–30 px` | Cards, panels, PIP overlays |

---

## 3. Display Profile Geometry Matrix

| Metric | `2160x1080` (`EDP10`/`NGP10`) | `1024x600` (`EOP10`/`01M`) | `1600x600` (`02M` wide) |
|---|---|---|---|
| Aspect Ratio | `2.00 : 1` | `1.71 : 1` | `2.67 : 1` |
| `isWide` (`w >= 1280`) | N/A (comma stock) | `false` | `true` |
| `BORDER_SIZE` | `30 px` | `30 px` | `24–30 px` |
| `HEADER_HEIGHT` | `420 px` | `250 px` | `220–250 px` |
| `CHROME_BAR_H` (Nagasware) | — | — | `44–50 px` (top/bottom status bands) |
| Offroad Settings Nav | `500 px` left sidebar | `210 px` left sidebar | `64 px` top horizontal tab bar (max content width `1160 px`) |
| Onroad Layout | Full-bleed road + HUD | Full-bleed road + HUD + PIPs | Adaptive 3-zone (`[Left Wing | Center Road/HUD | Right Wing]`) |
| Min Touch Height | `90–100 px` | `52 px` (offroad) / `56 px` (onroad) | `52 px` (offroad) / `56 px` (onroad) |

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
4. `SEGMENTED` — Exclusive 2–4 choice groups (`Drive Mode`, `Driving Personality`, `ALCC Brake`, `Alert Sound`) placed on their own line below the row title so translations never clip.
5. `VALUE` — `QSpinBox` / `QDoubleSpinBox` steppers (`min-height: 52px`, `min-width: 150px`, `40px` touch step arrows).
