# UX/UI review and minimalist refactor plan: settings, onroad, popups (2026-12-30)

Owner asks (2026-12-30, relayed): review the openpilot settings, the onroad screen and every popup/alert with the
UX/UI skills (`qt5-automotive-ui`, `scrutinize`), group the many feature toggles (VTSC-style) into clear tabs or
sections, cut clutter, keep the onroad screen glanceable, and make it beautiful (consistent colours, type, spacing and
icons, a clean modern look that matches NavPilot where sensible). Popups and alerts: look and wording only; never
change which safety alerts fire or when. No change to driving behaviour.

Status: **plan + first review pass from the code**. The screenshot pass (`ui_snapshot`) needs a built tree, which this
cloud session did not have; it is the first step of the next session.

## Where each part belongs (migration rule, `qt5-automotive-ui` section 3)

- `dev/EOP10` keeps the stock openpilot layout and light palette: only polish there (section order, titles, wording,
  emoji out, no new chrome).
- `dev/01M` (1024x600) is where the grouped, tabbed ExoPilot settings and the theme pass land, one screen per commit.
- `dev/02M` (1600x600) gets the wide layout of the same groups.
- NGP10 is untouched (stock UI).

## Findings from the code (first pass)

Critical (fix first): none found in code reading; the screenshot pass checks clipping, overlap and contrast.

Warnings:
1. ExoPilot panel is one long scroll: EOP10 34 toggles under about 20 headings; 01M about 16 `settingsSection`s. Hick's
   and Miller's laws: too many choices on one screen, deep scrolling, related switches far apart (lane change in two
   places, warnings apart from driver attention).
2. Mixed heading styles on EOP10: emoji headings ("🔍 Enhanced Perception", "🔮 Enhanced Controllers", "🛰 GPS / RTK")
   next to plain ones; emoji may not render on the board's fonts and add a third visual language.
3. Repeated prefixes: six toggles read "NavPilot · ..."; inside one NavPilot group the prefix is noise.
4. Safety wording in descriptions uses emoji and capitals ("⚠️ SAFETY-CRITICAL"). Keep the warning, say it plainly
   with an icon from the icon set and the warning colour plus text (three-cue rule).
5. Engineering switches (point cloud recording, globald, surface mapping, calibration resets) sit beside driver
   features: they belong behind the `Advanced` unlock (progressive disclosure).
6. Units and free text mixed in titles ("Lane Change Assist (LCA) Speed:" with trailing colon). Titles as nouns, value
   shown on the right, units in the value.

Opportunities:
7. One accent (`theme::PRIMARY`) for every interactive control, NavPilot's soft blue-purple only for NavPilot-owned
   status chips, so both screens read as one product without two competing accents.
8. Each group's first line: one sentence of what the group does, in plain words (voice-first owner, parked use).

## Plan (01M first, then 02M; EOP10 polish only)

ExoPilot settings get a segmented tab bar at the top of the panel (52 px targets, one accent, active tab = filled pill):

| Tab | Contains |
|---|---|
| Driving | Steering & lane change (ALCC, LCA, auto lane change, delay, width, one change), driving personality |
| Speed | VTSC, MTSC, MSLC/NSLC, TLSC, TJA, BRSC, RCSC, speed-limit offsets |
| Safety | AEB, warnings, driver attention, blind spot, road edge |
| Cameras & Sensors | Stereo depth, side/rear cameras, CornerPilot radar, calibration status |
| NavPilot | Wi-Fi share, Wi-Fi link, camera view, reality view, traffic lights, trip replay, accessory status |
| Advanced | Engineering and recording switches, behind the existing unlock |

Rules for the build:
- No toggle is removed, renamed in Params, or changes default; only where it is shown and how it reads.
  `selfdrive/ui/settings/descriptor.py` stays the source of names, so the NavPilot remote (`device_controls`) and the
  settings tests keep matching.
- Typography and spacing from `theme.h` tokens only; no raw hex; valid Qt 5.15 QSS (`qt5_ui_lint.py`).
- Icons: one line-icon set already in `selfdrive/assets`, same stroke and size per row; no emoji.
- Onroad: no new elements except the display-only speed limit (already in the HUD) and the lane advice row (lane
  advice plan, part A). Re-check the 2 s glance budget, alert z-order and that no overlay swallows taps.
- Popups and alerts: same triggers, same sounds, same timing. Only spacing, icon, colour token and wording; every
  safety alert keeps colour + icon + text. Confirm dialogs: verb buttons ("Reset calibration", "Cancel").
- Verification per commit: `qt5_ui_lint.py`, `exopilot/tests/test_boundaries.py`, settings tests, `ui_snapshot` PNGs
  at 1024x600 (01M) and 1600x600 (02M) checked for clipping and overlap, then `scrutinize` on the diff.

Order of work: (1) screenshot pass and Critical fixes; (2) 01M tab bar + regroup, one tab per commit; (3) popups and
alerts look and wording on 01M; (4) 02M wide layout; (5) EOP10 polish (headings, wording, no emoji).
