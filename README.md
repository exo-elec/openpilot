<div align="center" style="text-align: center;">

<h1>ExoPilot 02M 🖥️</h1>

<p>
  <b>Wide 1600×600 ambidextrous light C++ Qt UX/UI for ExoPilot 02M (9.1" Rockchip RK3576) — featuring a 1080 px road viewport + 520 px swipeable glance dock, 2-column widescreen Android Settings, and 100% of the verified NGP10 + EOP10 ADAS, RKNN/stereo perception, stereo AEB, DPP, and BLE-only PLP v5 stack.</b>
</p>

<h3>
  <a href="#feature-comparison">Features</a>
  <span> · </span>
  <a href="#-02m-wide-ux--ui-highlights">02M Wide UX/UI</a>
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
[![Branch](https://img.shields.io/badge/Branch-dev%2F02M-blue)](https://github.com/exo-elec/openpilot/tree/dev/02M)
[![Hardware](https://img.shields.io/badge/Hardware-ExoPilot%2002M%20RK3576%209.1%22-0a7ea4)](docs/eop/ui_design/LAYOUT_01M_02M.md)
[![Display](https://img.shields.io/badge/UI-Wide%20Light%201600%C3%97600-brightgreen)](docs/tasks/02M.md)
[![Latest commit](https://img.shields.io/github/last-commit/exo-elec/openpilot/dev%2F02M?label=Latest%20commit)](https://github.com/exo-elec/openpilot/commits/dev/02M)
[![Issues](https://img.shields.io/github/issues/exo-elec/openpilot?label=Issues)](https://github.com/exo-elec/openpilot/issues)

</div>

---

## Using ExoPilot 02M in a car

To use **ExoPilot 02M** in a car, you need four things:

1. **Device:** an **ExoPilot 02M** (Rockchip RK3576, 9.1" ultra-wide `1600×600` capacitive display) with stereo forward + telephoto road cameras, rear & rear blind-spot L/R cameras, and optional **NavPilot** / **CornerPilot** / **OBD2** BLE accessories.
2. **Software:** `dev/02M` — strictly **UX/UI + RK3576 display profile** (`common/build_profile.py`) on top of `dev/01M` and `dev/EOP10`.
3. **Car:** a supported car via the **BrownPanda** gateway (`socketd`). See [docs/CARS.md](docs/CARS.md).
4. **Harness:** matching vehicle harness connecting the device and gateway to the car.

ExoPilot is in active development and has not been road-certified on a real vehicle. Read [docs/SAFETY.md](docs/SAFETY.md) before driving.

---

<a id="feature-comparison"></a>

## Feature Comparison: openpilot → EDP10 → NGP10 → EOP10 → 01M → 02M

**Reviewed:** 2026-12-13 · **Reference:** openpilot v0.10.0 (`c085b8af19`) · **Design:** [`LAYOUT_01M_02M.md`](docs/eop/ui_design/LAYOUT_01M_02M.md) · **Tasks:** [`docs/tasks/02M.md`](docs/tasks/02M.md) · **Lineage gate:** [`exopilot/tools/lineage.py`](exopilot/tools/lineage.py) (**58/58** vs `dev/NGP10`, **227/227** vs `dev/EOP10`, **0 ADAS/BLE/daemon diffs vs `dev/EOP10`**)

```mermaid
flowchart LR
  DP["DragonPilot 0.10.0"] --> EDP["EDP10 · comma 3 (opendbc + Panda car protocol verification ONLY)"]
  OP["openpilot v0.10.0"] --> NGP["NGP10 · comma 3/3X (Chestnut eGPU + Comma-3 ADAS add-ons)"]
  EDP -. "verified car protocols" .-> NGP
  NGP --> EOP["EOP10 · RK3588/RK3576 (RKNN/Stereo/AEB/DPP + BLE PLP v5)"]
  EOP --> M1["01M · RK3588 1024×600 (Light Ambidextrous UX/UI only)"]
  M1 --> M2["02M · RK3576 1600×600 (Wide Light Ambidextrous UX/UI only)"]
```

### Wide UX / UI Comparison (`02M` vs `01M` & `EOP10`)

| UX / UI Capability | EOP10 (`1024×600` stock) | 01M (`1024×600` light) | **02M (this branch · `1600×600` wide light)** |
|---|---|---|---|
| Hardware & build profile | RK3588/RK3576 (`1024×600`) | RK3588 (`8 GB`, `1024×600`) | **RK3576 (`8 GB`, `1600×600` 9.1" wide bar, `theme::isWide()`)** |
| Theme & ergonomics | Stock light + left sidebar | Unified `light` theme, zero sidebars (LHD/RHD) | **Carried — zero sidebars, symmetric `1600 px` LHD/RHD light theme matching NavPilot** |
| Onroad Cockpit | Single `1024 px` camera | Full-width camera + swipe Surround | **`1080 px` road viewport + `520 px` swipeable `WideDockWidget`** (`Next Turn` / `Surround` / `Trip`, synced via `WideDockCard` & NavPilot PLP) |
| Alert & PIP Geometry | Standard alerts | Full-width 3-cue alerts | **PIP overlays, HUD clock, BSD bar & SMALL/MID alerts stay cleanly inside `1080 px` road viewport; FULL critical alerts span full `1600 px`** |
| Offroad Home | Stock sidebar + cards | Full-width 2-page swipe | **Balanced 3-column `4:5:4` (`Trip` \| `Ready to Drive` hero \| `NavPilot Companion`) ↔ `6:5` Surround Sensors & 4-shortcut page** |
| Top Quick Controls Shade | ❌ | Full-width pull-down shade | **Centered `1280×412` top pull-down Quick Controls shade** (Drive Mode, Surround View, Mute, Brightness, Volume, All Settings) |
| Settings Navigation | Left-tab sidebar | Vertical Android root list | **2-column × 3-row widescreen root grid (`116 px` rows, zero scroll) → aligned `1400 px` crisp white `‹ Settings` detail page + `Wide Glance Card` & `Display Brightness` presets** |

### Platform, Hardware & Inherited ADAS Stack (Byte-Identical to `dev/EOP10`)

| Domain | Inherited from `NGP10` (`58/58`) | Inherited from `EOP10` (`227/227`, `0` driving diffs) | `02M` Delta |
|---|---|---|---|
| **Hardware & Vehicle** | Portable controls & `mapd`/`tripd`/`locationd` | RK3576 HAL (`8 GB`), `socketd` Tesla DBC, **BrownPanda** gateway, `SafetyManager`, `adaptd` | **`common/build_profile.py` (`rk3576`, `1600×600`) + `Jenkinsfile`** |
| **Speed & Cruise** | `DLON`, `DriveMode`, `TJA`, `VTSC`, `MTSC`, `MSLC`/`NSLC`, `BRSC`, `DDSC`, `GreenLight`, `LeadDeparture` | **Stereo/radar RSS `AEB`**, **`TLSC`** (RKNN road YOLO + HSV), **`RCSC`**, **`SQSC`**, **`CutInSpeed`**, **`LHLC`** | **Wide HUD & Quick Shade controls only** |
| **Lateral & Safety** | `DLAT`, `ALCC`, `RED`, `SOC`, `CAT`, `TurnDesire`, `BlinkerPause`, `LCAGap`, `LCLeadHandoff`, `SAM` | RKNN `monod` (no Tinygrad YOLO), Stereo BEV `gridd`, `segd`, `pathd`/DPP, telephoto camera, **CornerPilot `BSD`** (`radar4d`/`radar2d`, silent-radar LCA block) | **Wide Surround dock card & 1080 px PIP geometry only** |
| **BLE PLP v5 Companion** | ❌ (starts on `EOP10`) | BLE-only `plp_gatt` (`PlpSession`): **NavPilot** bidirectional cockpit & `wide_dock_card` sync, **CornerPilot** radar, **OBD2** (`obd2d`) | **Wide `Next Turn` dock card & accessory status footer only** |

---

<a id="-02m-wide-ux--ui-highlights"></a>

## 🌟 02M Wide UX / UI Highlights

| | Feature | Behavior |
|---|---|---|
| 🖥️ | **`1080 + 520 px` Wide Onroad Split Cockpit** | Dedicated `1080 px` road camera viewport (all PIP overlays, HUD clock pill, BSD bar, and SMALL/MID alerts stay cleanly inside the road area) paired with a live `520 px` glance dock — zero cramped overlays and zero 88 px side rail |
| 🃏 | **Swipeable `WideDockWidget` (`Next Turn` / `Surround` / `Trip`)** | 56 px automotive switcher pills + swipe left/right or tap page dots between `Next Turn` (NavPilot + live accessory footer), `Surround` (CornerPilot + Rear & Rear Blind-Spot L/R), and `Trip` (`DriveStats`); persisted in `WideDockCard` and remotely controllable from **NavPilot** |
| 🏡 | **Balanced 3-Column Wide Offroad Home (`4:5:4`)** | Eliminates hollow wide-screen voids with `Trip` \| `Ready to Drive` hero (64 px Drive Mode & quick buttons) \| `NavPilot Companion`, swiping cleanly to a `6:5` Surround Sensors & 4-shortcut page |
| ⚙️ | **Zero-Scroll 2×3 Widescreen Android Settings** | Full `1600×600` 2-column × 3-row root category grid (`116 px` touch rows, hidden 8-tap `Advanced`) sliding into aligned `1400 px` crisp white detail pages with `‹ Settings` back bar and `Wide Glance Card` / `Display Brightness` presets |
| 👐 | **True Ambidextrous Light Design (Zero Learning Curve)** | Same unified `light` palette tokens as **01M** and **NavPilot** (`mean RGB > 180`), centered `1280×412` top pull-down Quick Controls shade, and honest `NavPilot` / `CornerPilot` / `OBD2` labels with zero invented forward side cameras |
| 🧬 | **Single Shared Qt5 Codebase (`0` ADAS Diffs)** | Responsive layout gated strictly on `theme::isWide()` (`width >= 1280`); inherits **100%** of `NGP10` (`58/58`) and `EOP10` (`227/227`) driving, perception, stereo AEB, DPP, and BLE PLP v5 code byte-identical |

---

<a id="-verification--metadrive-3d"></a>

## 🧪 Verification & MetaDrive 3D (2026-12-13)

Full verification log: [`exopilot/tests/METADRIVE_VERIFICATION_LOG.md`](exopilot/tests/METADRIVE_VERIFICATION_LOG.md)

Verified on Linux host PC (Ryzen 7 7840HS + NVIDIA RTX 4050 Laptop GPU EGL + PoCL OpenCL):
- **Build & Lint**: `scons -j8 selfdrive/ui/tests/ui_snapshot` clean with `-Wunused -Werror -Wshadow`; `qt5_ui_lint.py` **0 errors**.
- **Lineage & Footprint**: `exopilot/tools/lineage.py` **`58/58`** vs `dev/NGP10` & **`227/227`** vs `dev/EOP10`; only `selfdrive/ui/`, `common/build_profile.py`, `Jenkinsfile`, docs, and UI tests differ from `dev/01M`; `test_boundaries.py` & `test_upstream_footprint.py` PASS.
- **02M Profile, Wide UI Snapshot & 4-Cam MetaDrive 3D (`test_02m_profile_and_ui.py` + boundary/footprint — 10/10 PASS)**:
  - RK3576 profile (`cpp`, `rk3576`, `1600×600`), `RK3576Hardware`, and `Jenkinsfile` verified.
  - Offscreen `ui_snapshot` renders all 6 wide Settings panels, 2×3 Settings root grid, 3-col Home, Quick Shade, and `1080+520 px` Wide Cockpit (`Next Turn` & `Surround`) cleanly at `1600×600` (mean RGB > 180 light theme; `Advanced` hidden until 8-tap unlock).
  - Live MetaDrive 3D 4-camera/5-stream `CameraSim` (`road`, `wide`, `tele`, `stereo L/R` OpenCL NV12 VisionIPC) + 3D `radar4d` moving/static costmap fusion + `DlonMode` (`Highway` / `Urban` / `Dynamic`) verified end-to-end.

---

## 🔧 Branches

| Branch | Install | Description | Recommended For |
|---|---|---|---|
| `dev/EDP10` | `git clone -b dev/EDP10` | Untouched DragonPilot 0.10.0 + `opendbc`/Panda car protocol ports ONLY (BYD Atto 3 & Chery/Omoda/iCaur/JAECOO) | Stable car-protocol & Panda safety verification on comma 3 |
| `dev/NGP10` | `git clone -b dev/NGP10` | Comma 3 / 3X Chestnut eGPU + Comma-3 ADAS add-ons (`DLON`/`DLAT`/`ALCC`/`SAM`/`VTSC`/`MTSC`/`MSLC`/`BRSC`) | comma 3 / 3X ExoPilot users |
| `dev/EOP10` | `git clone -b dev/EOP10` | Rockchip RK3588/RK3576 ADAS base (RKNN `monod`, stereo `AEB`/`gridd`/`pathd`/DPP, `TLSC`/`RCSC`/`SQSC`/`BSD`, BLE PLP v5, stock `1024×600` light UI) | ExoPilot platform & ADAS developers |
| `dev/01M` | `git clone -b dev/01M` | **UX/UI-only** ambidextrous Android-style `1024×600` light Qt UI on RK3588 (100% EOP10 ADAS byte-identical) | ExoPilot 01M (`7"`) owners |
| `dev/02M` **(this branch)** | `git clone -b dev/02M` | **UX/UI-only** wide ambidextrous `1600×600` light Qt UI (`1080+520 px` dock) on RK3576 (100% EOP10 ADAS byte-identical) | ExoPilot 02M (`9.1"`) owners |

---

## 🧰 How to Install

```bash
git clone -b dev/02M https://github.com/exo-elec/openpilot.git
```

Install the ExoPilot RK3576 BSP on real 02M hardware first (`sudo ~/pilot/exopilot/scripts/install/setup_rk3576.sh && sudo reboot`).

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
