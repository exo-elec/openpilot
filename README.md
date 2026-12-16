<div align="center" style="text-align: center;">

<h1>ExoPilot 01M 📱</h1>

<p>
  <b>Ambidextrous 1024×600 Android-style light C++ Qt UX/UI for ExoPilot 01M (7" Rockchip RK3588) — inheriting 100% of the verified NGP10 + EOP10 ADAS, RKNN/stereo perception, stereo AEB, DPP, and BLE-only PLP v5 stack with zero driving-code diffs.</b>
</p>

<h3>
  <a href="#feature-comparison">Features</a>
  <span> · </span>
  <a href="#-01m-ux--ui-highlights">01M UX/UI</a>
  <span> · </span>
  <a href="#-verification--metadrive-3d">Verification</a>
  <span> · </span>
  <a href="#-branches">Branches</a>
  <span> · </span>
  <a href="#-how-to-install">Install</a>
  <span> · </span>
  <a href="docs/CARS.md">Cars</a>
  <span> · </span>
  <a href="docs/SAFETY.md">Safety</a>
  <span> · </span>
  <a href="https://github.com/exo-elec/openpilot/issues">Issues</a>
</h3>

[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)
[![Branch](https://img.shields.io/badge/Branch-dev%2F01M-blue)](https://github.com/exo-elec/openpilot/tree/dev/01M)
[![Hardware](https://img.shields.io/badge/Hardware-ExoPilot%2001M%20RK3588%207%22-0a7ea4)](docs/eop/ui_design/LAYOUT_01M_02M.md)
[![Display](https://img.shields.io/badge/UI-Light%20Ambidextrous%201024%C3%97600-brightgreen)](docs/tasks/01M.md)
[![Latest commit](https://img.shields.io/github/last-commit/exo-elec/openpilot/dev%2F01M?label=Latest%20commit)](https://github.com/exo-elec/openpilot/commits/dev/01M)
[![Issues](https://img.shields.io/github/issues/exo-elec/openpilot?label=Issues)](https://github.com/exo-elec/openpilot/issues)

</div>

---

## Using ExoPilot 01M in a car

To use **ExoPilot 01M** in a car, you need four things:

1. **Device:** an **ExoPilot 01M** (Rockchip RK3588, 7" `1024×600` capacitive display) with stereo forward cameras, rear & rear blind-spot L/R cameras, and optional **NavPilot** / **CornerPilot** / **OBD2** BLE accessories.
2. **Software:** `dev/01M` — strictly **UX/UI-only** redesign on top of `dev/EOP10`.
3. **Car:** a supported car via the **BrownPanda** gateway (`socketd`). See [docs/CARS.md](docs/CARS.md).
4. **Harness:** matching vehicle harness connecting the device and gateway to the car.

ExoPilot is in active development and has not been road-certified on a real vehicle. Read [docs/SAFETY.md](docs/SAFETY.md) before driving.

---

<a id="feature-comparison"></a>

## Feature Comparison: openpilot → EDP10 → NGP10 → EOP10 → 01M → 02M

**Reviewed:** 2026-12-13 · **Reference:** openpilot v0.10.0 (`c085b8af19`) · **Design:** [`LAYOUT_01M_02M.md`](docs/eop/ui_design/LAYOUT_01M_02M.md) · **Tasks:** [`docs/tasks/01M.md`](docs/tasks/01M.md) · **Lineage gate:** [`exopilot/tools/lineage.py`](exopilot/tools/lineage.py) (**58/58** vs `dev/NGP10`, **227/227** vs `dev/EOP10`, **0 non-UI/doc/UI-test diffs vs `dev/EOP10`**)

```mermaid
flowchart LR
  DP["DragonPilot 0.10.0"] --> EDP["EDP10 · comma 3 (opendbc + Panda car protocol verification ONLY)"]
  OP["openpilot v0.10.0"] --> NGP["NGP10 · comma 3/3X (Chestnut eGPU + Comma-3 ADAS add-ons)"]
  EDP -. "verified car protocols" .-> NGP
  NGP --> EOP["EOP10 · RK3588/RK3576 (RKNN/Stereo/AEB/DPP + BLE PLP v5)"]
  EOP --> M1["01M · RK3588 1024×600 (Light Ambidextrous UX/UI only)"]
  M1 --> M2["02M · RK3576 1600×600 (Wide Light Ambidextrous UX/UI only)"]
```

### UX / UI Redesign (`01M` vs `EOP10` & `02M`)

| UX / UI Capability | EOP10 (stock base) | **01M (this branch · `1024×600`)** | 02M (`1600×600` wide) |
|---|---|---|---|
| Display & theme | `1024×600` stock light UI | **Single unified `light` theme (`palette.h` / `light.qss`, identical hex tokens to NavPilot)** | Carried + wide layout (`theme::isWide()`) |
| LHD / RHD ergonomics | Fixed left sidebar rail | **Zero left/right sidebars or tabs — symmetric ambidextrous Android/iPhone layout for LHD & RHD** | Carried (full `1600 px` symmetric) |
| Top Pull-Down Quick Shade | ❌ | ✅ **`QuickShadeOverlay`** (Drive Mode, Surround View, Mute, Brightness & Volume sliders, All Settings) | Carried (`1280×412` centered shade) |
| Offroad Home | Stock sidebar + cards | **Full-width 2-page swipe L/R (`Home Overview` ↔ `Surround Sensors & Quick Shortcuts`, centered dots + bottom home bar)** | 3-col `4:5:4` wide Home + `6:5` Surround |
| Settings Navigation | Left-tab sidebar | **Vertical Android Settings root list (`Device`, `WiFi`, `Bluetooth`, `Driving`, `Safety`, `Display`, hidden 8-tap `Advanced`) → full-height white detail page + `‹ Settings` back bar & swipe-right back** | 2-col × 3-row wide grid (`116 px` rows) + `1400 px` detail |
| Onroad Gestures & Overlays | Basic HUD | **Top swipe-down Quick Shade, swipe L/R Surround View toggle, click-transparent Rear & Rear Blind-Spot L/R overlays, 3-cue light alerts** | `1080 px` road + `520 px` swipeable `WideDockWidget` (`Next Turn` / `Surround` / `Trip`) |
| Accessory & Camera Labels | Stock labels | **Plain `NavPilot`, `CornerPilot`, `OBD2` status pills & accurate Rear / Rear Blind-Spot L/R wording (no forward side cameras)** | Carried |

### Platform, Hardware & Inherited ADAS Stack (Byte-Identical to `dev/EOP10`)

| Domain | Inherited from `NGP10` (`58/58`) | Inherited from `EOP10` (`227/227`, `0` driving diffs) | `01M` Delta |
|---|---|---|---|
| **Hardware & Vehicle** | Portable controls & `mapd`/`tripd`/`locationd` | RK3588 HAL (`8 GB`), `socketd` Tesla DBC, **BrownPanda** gateway, `SafetyManager`, `adaptd` | **None** (`UI_BACKEND=cpp`, `DEFAULT_SOC=rk3588`, `1024×600`) |
| **Speed & Cruise** | `DLON`, `DriveMode`, `TJA`, `VTSC`, `MTSC`, `MSLC`/`NSLC`, `BRSC`, `DDSC`, `GreenLight`, `LeadDeparture` | **Stereo/radar RSS `AEB`**, **`TLSC`** (RKNN road YOLO + HSV), **`RCSC`**, **`SQSC`**, **`CutInSpeed`**, **`LHLC`** | **UI toggles & Drive Mode selector only** |
| **Lateral & Safety** | `DLAT`, `ALCC`, `RED`, `SOC`, `CAT`, `TurnDesire`, `BlinkerPause`, `LCAGap`, `LCLeadHandoff`, `SAM` | RKNN `monod` (no Tinygrad YOLO), Stereo BEV `gridd`, `segd`, `pathd`/DPP, **CornerPilot `BSD`** (`radar4d`/`radar2d`, silent-radar LCA block) | **HUD overlays & Surround view only** |
| **BLE PLP v5 Companion** | ❌ (starts on `EOP10`) | BLE-only `plp_gatt` (`PlpSession`): **NavPilot** remote control (`device.setting_set`), **CornerPilot** radar, **OBD2** (`obd2d`) | **Bluetooth pairing UI & accessory status pills only** |

---

<a id="-01m-ux--ui-highlights"></a>

## 🌟 01M UX / UI Highlights

| | Feature | Behavior |
|---|---|---|
| ☀️ | **Zero-Learning Android/iPhone UX (Light Theme)** | Crisp daylight-legible light palette matching **NavPilot** (`#FFFFFF` cards, `15.85:1` primary text contrast, `12–14 px` radii) with zero dark leftover cards or dialogs |
| 👐 | **True Ambidextrous LHD & RHD Layout** | Eliminates fixed left/right sidebar rails so drivers in both left-hand-drive and right-hand-drive vehicles share identical touch reach across the full `1024×600` display |
| ⬇️ | **Swipe-Down Quick Controls Shade** | Pull down from the top edge (or tap `Quick Controls`) anywhere onroad or offroad for instant Drive Mode, Surround View, Mute, Brightness, Volume, and Settings access |
| ⬆️ | **Swipe-Up Android Settings Sheet** | Clean vertical root list with live summaries & chevrons slides up smoothly into full-height white detail pages with `‹ Settings` back bar, swipe-right back, and bottom home indicator |
| 🚘 | **Honest `NavPilot` / `CornerPilot` / `OBD2` Status** | Plain status pills (`NavPilot`, `CornerPilot`, `OBD2`) and accurate Rear + Rear Blind-Spot L/R camera views — never invents forward side cameras |
| 🧬 | **100% UX/UI-Only Boundary (`0` ADAS Diffs)** | Every controller, daemon, BLE PLP v5 handler, and safety check comes straight from `dev/NGP10` and `dev/EOP10` via linear rebase (`lineage.py` enforced) |

---

<a id="-verification--metadrive-3d"></a>

## 🧪 Verification & MetaDrive 3D (2026-12-13)

Full verification log: [`exopilot/tests/METADRIVE_VERIFICATION_LOG.md`](exopilot/tests/METADRIVE_VERIFICATION_LOG.md)

Verified on Linux host PC (Ryzen 7 7840HS + NVIDIA RTX 4050 Laptop GPU EGL + PoCL OpenCL):
- **Build & Lint**: `scons -j8 selfdrive/ui/tests/ui_snapshot` clean with `-Wunused -Werror -Wshadow`; `qt5_ui_lint.py` **0 errors**.
- **Lineage & Footprint**: `exopilot/tools/lineage.py` **`58/58`** vs `dev/NGP10` & **`227/227`** vs `dev/EOP10`; **0 non-UI/doc/UI-test diffs vs `dev/EOP10`**; `test_boundaries.py` & `test_upstream_footprint.py` PASS.
- **01M Profile, UI Snapshot & MetaDrive 3D (`test_01m_profile_and_ui.py` + boundary/footprint — 9/9 PASS)**:
  - Build profile exact match (`cpp`, `rk3588`, `1024×600`).
  - Offscreen `ui_snapshot` renders all 6 Settings panels (`Device`, `WiFi`, `Bluetooth`, `Driving` with `Drive Mode`, `Safety`, `Display`), Home Overview, Surround Sensors, and Quick Shade at `1024×600` (mean RGB > 180 light theme verified; `Advanced` hidden until 8-tap unlock).
  - Live MetaDrive 3D `DlonMode` (`Highway` / `Urban` / `Dynamic` ACC↔E2E curve transition) verified end-to-end.

---

## 🔧 Branches

| Branch | Install | Description | Recommended For |
|---|---|---|---|
| `dev/EDP10` | `git clone -b dev/EDP10` | Untouched DragonPilot 0.10.0 + `opendbc`/Panda car protocol ports ONLY (BYD Atto 3 & Chery/Omoda/iCaur/JAECOO) | Stable car-protocol & Panda safety verification on comma 3 |
| `dev/NGP10` | `git clone -b dev/NGP10` | Comma 3 / 3X Chestnut eGPU + Comma-3 ADAS add-ons (`DLON`/`DLAT`/`ALCC`/`SAM`/`VTSC`/`MTSC`/`MSLC`/`BRSC`) | comma 3 / 3X ExoPilot users |
| `dev/EOP10` | `git clone -b dev/EOP10` | Rockchip RK3588/RK3576 ADAS base (RKNN `monod`, stereo `AEB`/`gridd`/`pathd`/DPP, `TLSC`/`RCSC`/`SQSC`/`BSD`, BLE PLP v5, stock `1024×600` light UI) | ExoPilot platform & ADAS developers |
| `dev/01M` **(this branch)** | `git clone -b dev/01M` | **UX/UI-only** ambidextrous Android-style `1024×600` light Qt UI on RK3588 (100% EOP10 ADAS byte-identical) | ExoPilot 01M (`7"`) owners |
| `dev/02M` | `git clone -b dev/02M` | **UX/UI-only** wide ambidextrous `1600×600` light Qt UI (`1080+520 px` dock) on RK3576 (100% EOP10 ADAS byte-identical) | ExoPilot 02M (`9.1"`) owners |

---

## 🧰 How to Install

```bash
git clone -b dev/01M https://github.com/exo-elec/openpilot.git
```

Install the ExoPilot RK3588 BSP on real 01M hardware first (`sudo ~/pilot/exopilot/scripts/install/setup_rk3588.sh && sudo reboot`).

---

## 🐞 Bug Reports / Feature Requests

Open an issue on **[GitHub](https://github.com/exo-elec/openpilot/issues)** with branch, device, vehicle, reproduction steps, and logs.

---

## 📋 Credits & Proven References

- **[commaai/openpilot](https://github.com/commaai/openpilot)**: openpilot v0.10.0 foundation (MIT)
- **[DragonPilot](https://github.com/dragonpilot-community/dragonpilot)**: road-edge & ergonomics concepts
- **[sunnypilot](https://github.com/sunnypilot/sunnypilot)**: SCC-V vision curve control, MADS/DLP lateral patterns, blinker-pause, frame conventions
- **[FrogPilot](https://github.com/FrogAi/FrogPilot)**: CEM/DLON dynamic profiles, speed-limit offsets & confirmation, adaptive following gap, lead departure notice, and README feature-table layout
- **[CarrotPilot](https://github.com/sunnyhaibin/carrotpilot)**: virtual stop-line lead MPC pattern for traffic-light stopping
- **[pfeiferj/openpilot-mapd](https://github.com/pfeiferj/openpilot-mapd)**: offline OSM map data daemon (`third_party/mapd/`)

---

## ⚖️ Safety and Legal

- **ExoPilot** is a modified version of **openpilot v0.10.0** by comma.ai (MIT license, see [LICENSE](LICENSE)). It is not made, endorsed, or supported by comma.ai.
- **There is no camera-based driver monitoring on NGP10/EOP10/01M/02M.** SAM (`driveractivityd`) only monitors steering/pedal input; always watch the road and keep hands ready to take over.
- See [docs/SAFETY.md](docs/SAFETY.md). **ALPHA RESEARCH SOFTWARE — NOT ROAD-CERTIFIED. NO WARRANTY EXPRESSED OR IMPLIED.**
