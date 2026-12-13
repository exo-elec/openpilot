# 01M / 02M layout: modern, interactive, one product with NavPilot

Status: design, 2026-12-13. Nothing here is built or rendered on a board yet.
Owner decisions this follows (01M is the same hardware as EOP10, 1024x600; only the UI/UX changes, completely): light-only theme (night = backlight dimming);
EOP10 keeps the stock openpilot layout (colour only); 01M is the 7" 1024x600
layout migration; 02M is the 9.1" 1600x600 bar; NavPilot (phone / TBOX) is the
same product, so tokens, words and modes match.

## Product model (owner, 2026-12-13)

openpilot (the ExoPilot device) is the product. The OBD2 dongle, the corner
radars and NavPilot are accessories sold with or for it; **NavPilot is not sold
on its own.** Consequences for the design:

- The device must be complete without any accessory: Home, onroad and Settings
  work with no phone, no radar and no dongle, and say so plainly ("Radar not
  installed", "Phone not paired") instead of showing errors or empty cards.
- NavPilot without a paired ExoPilot is a pairing screen, not an app: it shows
  how to pair, and nothing else is offered. Its cloud features (account, friends,
  sharing) are entitled by a paired device serial.
- Accessories join through the device (it is the hub), never the other way round,
  so pairing screens live on the device first and NavPilot mirrors them.

## What the research supports

| Source | Used for |
|---|---|
| [Android for Cars sizing](https://developers.google.com/cars/design/android-auto/design-system/sizing) | 76 dp target, 23 dp gap, 32/24 dp text, 4.5:1 contrast, "understand state in 2 s" |
| [Android for Cars: map in cluster](https://developer.android.com/design/ui/cars/guides/app-types/view-map-in-cluster) | Map is non-interactive in the driver's view; touch lives elsewhere |
| BMW widescreen guide (map ~2/3 near driver, two stacked cards on the rest), via a [secondary summary](https://www.pempcar.com/es/blogs/news/bmw-widescreen-split-screen-multitasking-guide) | 02M split |
| Existing: NavPilot `UX_REQUIREMENTS.md` | 3 floating controls max, one accent fill, text >= 16, nothing needing > 2 short lines while moving, panels <= 1/3 of the map |
| Existing: qt5-automotive-ui skill | 56 px onroad / 52 px parked targets, three-cue alarms, no hover, valid QSS |

Not found: any published 1600x600 specification. The 02M split is derived from
the BMW pattern and our own limits, so it is a proposal to mock up, not a
standard. Android's 76 dp is for car head units at arm's length; at 7" on a
windshield we use 64 px (NavPilot's 64 dp) for driving controls and say so.

## Decisions that differ from older docs

- **Light only.** The skill's "Dark Automotive 01M" is superseded; `palette.h`
  is the single colour source (same hex as NavPilot `CockpitColors.light`).
- **No three-zone onroad on 02M.** The skill's `[380|840|380]` plan clashes with
  NavPilot's "screens are too small for three zones". Use two zones: 2/3 + 1/3.
- **No protocol or chip names in user text** (PLP, BLE stack names, IWR...). Say
  "Phone", "Radar", "Link".

## Shared vocabulary with NavPilot

| Concept | Name on both screens | Notes |
|---|---|---|
| Driving profile | Eco / Normal / Sport / Adaptive | Same order, same one-tap chip |
| Link | "Phone connected / Searching / Not paired" | One StatusPill-equivalent, same colours |
| Status colours | GOOD green, WARNING amber, DANGER red, NEUTRAL grey | Always with an icon shape and text |
| Radar corners | Four corners, amber "?" when a corner is not reporting | Mirrors `BlindSpotRadarCard` |
| Night | Backlight dimming only | Same slider semantics as NavPilot's brightness bar |

## Driver side: left or right, like Android

01M and 02M (not EOP10, which keeps the stock openpilot layout) have a
**Driver side** setting, Left or Right, in Settings > Display, shown on first
boot. It mirrors everything that is placed for reach, as Android Auto does:
the rail, the 02M dock, the 3 floating controls and the alert actions go to
the driver's side; the camera view and path stay centred. Default Right
(Thailand is right-hand drive), stored on the board and sent to NavPilot so
the phone mirrors the same way. Text and icons are never flipped, only
positions. Needs a render check of both sides at 1024x600 and 1600x600.

## 01M, 1024x600 (7")

Zones: **rail 88 px | content 936 px**. The stock 260 px metrics sidebar goes;
its three readings (temperature, link, radar) move into a slim status line on
Home so the content area is 936 wide.

- **Rail (88 px, 3 destinations):** Home, Drive, Settings. 64 px targets, icon +
  one-word label, active item = filled pill + accent edge (not tint only).
- **Home (parked):**
  - Row 1, status line (56 px): link pill, radar pill, temperature.
  - Hero card (~280 px): current mode in words ("Ready", "Engaged", "Not
    available"), the driving-profile chip, one primary button. One accent fill.
  - Row of two cards: last trip (drive stats), phone link (what NavPilot is
    doing: "Navigating to ..." mirrored, or "Open NavPilot").
  - Progressive disclosure: calibration, OBD, updates stay in Settings.
- **Onroad:** camera full-bleed, unchanged geometry that works today. Top scrim
  (speed, set speed, limit) and the 4-edge alert glow stay; they are overlays on
  video and are not themed light. Bottom-left mode chip (shape + text). At most
  3 floating controls on the right, 64 px: profile, camera, more. Side/rear PIP
  wings stay click-transparent. Nothing needing text entry while moving.
- **Settings:** left list 200 px, grouped by driver intent (Device, Phone & radar,
  Driving, Safety, Display), `Advanced` hidden. Control sizes: 52 px parked.
  Names of the buttons stay (ui_snapshot selectors).

## 02M, 1600x600 (9.1" bar)

Zones: **rail 88 px | main 1000 px | dock 512 px** only when the width is
>= `WIDE_MIN_W` (1280), otherwise the 01M layout.

- **Onroad:** main = camera and path (driver-side, the side nearer the driver
  in right-hand-drive markets is the right; check handedness with the owner).
  Dock = one card at a time, driver-chosen by a tap on a tab strip and
  remembered: *Next turn* (mirrored from NavPilot), *Surround* (BEV + four
  radar corners), *Trip*. Alerts always take the full width.
- **Home:** two columns: left hero + profile, right link/trip/radar cards.
- **Settings:** the existing top tab bar (5.2a) with a <= 1160 px content column.

## Links: radar and phone both end at openpilot

```
corner radars + OBD2 dongle --BLE--> openpilot <--PLP over BLE-- NavPilot (phone / TBOX) --internet--> cloud
```

- openpilot is the hub. It is the BLE central for the corner radars
  (`ble_central.py` -> `radar4d`) and the peer NavPilot connects to (PLP over a
  BLE GATT service; there is no USB cable link any more). Radars never talk to the phone, and
  the phone is the only internet client.
- The UI shows two links, never protocol names: **Radar** (n of 4 corners
  reporting; a corner not reporting is amber "?", never green) and **Phone**
  (connected / searching / not paired). Same two words and colours in NavPilot's
  status island.
- Pairing a radar happens on openpilot (Settings > Phone & radar); NavPilot may
  start it but only shows the result it receives back.
- Unverified: one BLE adapter acting as central (radars) and peripheral (phone)
  at once has not been run on a board; check it before relying on both links
  together. There is no cable fallback, so this is the main hardware risk.

## OBD2 over BLE, straight to openpilot (owner, 2026-12-13)

Everything is centralised on openpilot: radars and the OBD2 dongle both connect
to it, and NavPilot talks only to openpilot (never to a radar or dongle).

```
corner radars --BLE--+
OBD2 dongle ---BLE---+--> openpilot (BLE central, owns state) <--PLP-- NavPilot
```

- openpilot is the BLE central for the dongle exactly as for the radars
  (`system/bluetoothd/ble_central.py`), and publishes the readings to NavPilot
  (d2p). The on-device OBD2 panel stays, restyled and grouped with the radars under
  Settings > Devices; pairing happens there or from NavPilot (full access, rule 4).
- The earlier idea of NavPilot owning the dongle is dropped: the phone's
  `vehicle.obd_request` / `vehicle.data` (ids 4, 5) stay only for phone-sourced
  data. New PLP messages are needed so NavPilot can operate the dongle too:
  `vehicle.obd_setup` (p2d request: scan, pair, forget, PID set) and
  `vehicle.obd_status` (d2p: connected / searching / no data / blocked, sample age).
- Cost: the board's one BLE adapter now serves radars, dongle and phone. Check
  that on a board (central x2 + peripheral) before relying on it; there is
  no cable fallback, so if it fails the options are a second BLE radio or fewer simultaneous links.

**Can a cheap Chinese dongle work? Partly, and it must be tested on the car.**

- Transport: yes in principle. Many BLE ELM327 clones expose one UART-style GATT
  service, commonly `FFF0` (notify `FFF1`, write `FFF2`), but others use `FFE0` or
  `18F0`, sometimes with one shared characteristic ([OBDLink CX notes](https://support.obdlink.com/support/solutions/articles/43000746707-obdlink-cx-adapter-notes) show the FFF0 layout;
  an [Arduino forum thread](https://forum.arduino.cc/t/esp32-with-elm327/1315461) lists all three). NavPilot must discover services at runtime and
  pick characteristics by property, never by index, wait for each write response,
  and tolerate clones that answer `AT` commands wrongly.
- Car: not guaranteed. Owner reports for the BYD Atto 3 are mixed: a Veepeak BLE+
  worked for some in Australia ([ABRP request thread](https://abrp.upvoty.com/b/obd-requests/add-obd-support-for-byd-atto3)), one report says software 1.3.0 restricts
  third-party dongles under UN R155 ([ABRP report](https://abrp.featurebase.app/p/byd-atto-3-evo-obd2-live-data-restricted-un-r155)), and a Vgate iCar Pro on a Dolphin
  Mini failed to parse responses ([ABRP Dolphin Mini](https://abrp.featurebase.app/p/byd-dolphin-mini-39-kwh)). These are single-user posts, not confirmed.
  Standard mode-01 PIDs are the safe floor; BYD battery PIDs are community-mapped only.
- Safety: the dongle is read-only data for display and cruising hints; it must never
  be a control path. No field in `vehicle.obd_setup` can write to the car.
- Not verified: no dongle, car or phone was tested for this document. Next step is a
  bench log: scan the GATT table of the dongle you intend to buy, then run
  `ATZ`, `ATE0`, `0100`, `010D` against the real car and record what answers.

## Control and operation from either screen

Owner decision (2026-12-13): every control and operation can be done on
openpilot (the board) or on NavPilot (the phone). Rules that make that safe:

1. **One authority.** openpilot owns the state (its Params). NavPilot sends a
   request, openpilot validates and applies it, then publishes the new value.
   Both screens draw only the published value, so they cannot disagree and a
   tap never shows a change that did not happen. Needs a PLP "setting set +
   setting changed" pair; today NavPilot cannot write VTSC/MTSC, so this
   message is the first thing to build.
2. **Same control, same place, same words.** One shared list of controls
   (id, label, kind, allowed range, allowed while moving), used to build both
   settings screens, so a control added once appears on both.
3. **Moving lockout is the device's, not the screen's.** openpilot refuses a
   request that is not allowed at the current speed whichever screen sent it;
   the sender shows "Only when parked". Quick items allowed while moving:
   driving profile, camera view, brightness, volume.
4. **NavPilot has full access** (owner, 2026-12-13): every control, including
   engage, set speed and the safety settings. Full access means the same
   requests, not fewer checks: openpilot still refuses anything the car state
   does not allow (not engageable, wrong gear, safety fault), actions that affect
   the car need an explicit confirm on the screen that sent them, and disengage
   is never refused. The link is the phone's own authenticated PLP session
   (pairing), so a stranger's phone gets nothing.
5. **Two screens, two writers.** Last accepted request wins; the loser's screen
   updates from the published value and shows a one-line "Changed on <other>".
6. **Link down.** The board keeps working alone; NavPilot shows controls as
   unavailable, queues nothing, and never applies a stale request later.

Suggested parked-only list (owner to confirm or edit):

| Parked only | Allowed while moving |
|---|---|
| Pair / forget radar or phone, calibration and reset | Driving profile (Eco / Normal / Sport / Adaptive) |
| Software update, reboot, power off, uninstall | Camera view, BEV on/off |
| Wi-Fi / network, OBD setup, model selection | Brightness, volume, mute |
| Safety thresholds (blind-spot, AEB, speed-limit offset) | Disengage (always); engage and set speed with confirm |
| Advanced / developer, terms and onboarding | Read-only status, alerts, trip stats |

## Seamless with NavPilot

1. Same palette file values and same status semantics (done: `palette.h`).
2. Same mode names and icons (table above); NavPilot sends the profile, the
   device shows it, and a tap on either changes both.
3. Navigation stays on the phone / TBOX; the device only mirrors the next
   manoeuvre. This follows the existing split (ExoPilot has no internet client).
4. Settings parity table (what is editable on which side) is still to be
   written; VTSC/MTSC toggles are blocked on bidirectional settings sync.
5. Pairing and errors use the same wording on both.

## Build order (one screen or widget family per commit)

1. Palette in `theme.h` and the light QSS (replaces `dark_automotive`).
2. Rail + Home (01M). 3. Onroad chrome (controls, mode chip). 4. Settings list.
5. 02M dock and wide Home. Each: `ui_snapshot` at 1024x600 / 1600x600, contrast
   measured on the render, `qt5_ui_lint.py`, `/scrutinize`.

## Open questions for the owner

- Right-hand-drive: which side holds the dock and floating controls on 02M.
- Is a physical rotary / buttons on either board? That changes focus handling.
