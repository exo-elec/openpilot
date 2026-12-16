<div align="center" style="text-align: center;">

<h1>ExoPilot EOP10 🚀</h1>

<p>
  <b>Advanced ADAS for Rockchip RK3588 / RK3576 built on openpilot v0.10.0 + NGP10 portable controls, RKNN multi-camera & stereo perception, stereo-verified AEB, DPP path planning, BrownPanda gateway, and BLE-only PLP v5 companion ecosystem.</b>
</p>

<h3>
  <a href="#feature-comparison">Features</a>
  <span> · </span>
  <a href="#-highlight-features">Highlights</a>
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
[![Branch](https://img.shields.io/badge/Branch-dev%2FEOP10-blue)](https://github.com/exo-elec/openpilot/tree/dev/EOP10)
[![Hardware](https://img.shields.io/badge/Hardware-RK3588%20%2F%20RK3576-0a7ea4)](docs/eop/SHARED_PIPELINE.md)
[![Display](https://img.shields.io/badge/UI-Stock%20Light%201024%C3%97600-brightgreen)](docs/BRANCH_PURPOSES.md)
[![Latest commit](https://img.shields.io/github/last-commit/exo-elec/openpilot/dev%2FEOP10?label=Latest%20commit)](https://github.com/exo-elec/openpilot/commits/dev/EOP10)
[![Issues](https://img.shields.io/github/issues/exo-elec/openpilot?label=Issues)](https://github.com/exo-elec/openpilot/issues)

</div>

---

## Using ExoPilot EOP10 in a car

To use **ExoPilot EOP10** in a car, you need four things:

1. **Device:** an **ExoPilot 01M (RK3588) or 02M (RK3576) device** with stereo forward cameras, rear / rear blind-spot L/R cameras, and optional CornerPilot / OBD2 / forward radar accessories.
2. **Software:** `dev/EOP10` (Rockchip ADAS base with stock `1024×600` light UI), or the UX/UI-redesigned `dev/01M` (`1024×600`) / `dev/02M` (`1600×600`) branches.
3. **Car:** a supported car via the **BrownPanda** gateway (`socketd`). See [docs/CARS.md](docs/CARS.md).
4. **Harness:** matching vehicle harness connecting the device and gateway to the car.

ExoPilot is in active development and has not been road-certified on a real vehicle. Read [docs/SAFETY.md](docs/SAFETY.md) before driving.

---

<a id="feature-comparison"></a>

## Feature Comparison: openpilot → EDP10 → NGP10 → EOP10 → 01M → 02M

**Reviewed:** 2026-12-13 · **Reference:** openpilot v0.10.0 (`c085b8af19`) · **Branch rules:** [`docs/BRANCH_PURPOSES.md`](docs/BRANCH_PURPOSES.md) · **Tasks:** [`docs/tasks/EOP10.md`](docs/tasks/EOP10.md) · **Lineage gate:** [`exopilot/tools/lineage.py`](exopilot/tools/lineage.py) (**58 portable Python files** match `dev/NGP10` byte-for-byte; `dev/01M` and `dev/02M` inherit **100% of EOP10 ADAS/daemons/BLE/PLP** with zero driving diffs)

```mermaid
flowchart LR
  DP["DragonPilot 0.10.0"] --> EDP["EDP10 · comma 3 (opendbc + Panda car protocol verification ONLY)"]
  OP["openpilot v0.10.0"] --> NGP["NGP10 · comma 3/3X (Chestnut eGPU + Comma-3 ADAS add-ons)"]
  EDP -. "verified car protocols" .-> NGP
  NGP --> EOP["EOP10 · RK3588/RK3576 (RKNN/Stereo/AEB/DPP + BLE PLP v5)"]
  EOP --> M1["01M · RK3588 1024×600 (Light Ambidextrous UX/UI only)"]
  M1 --> M2["02M · RK3576 1600×600 (Wide Light Ambidextrous UX/UI only)"]
```

### Platform, Hardware, Companion & Display

| Capability | openpilot v0.10.0 | EDP10 | NGP10 | EOP10 (this branch) | 01M | 02M |
|---|---|---|---|---|---|---|
| Platform / SoC | comma 3/3X | comma 3/3X | comma 3/3X | **Rockchip RK3588 / RK3576 HAL** | RK3588 (`8 GB`) | RK3576 (`8 GB`) |
| Vehicle interface | `card` + OpenDBC | `card` + BYD/Chery Panda | `card` + pinned OpenDBC | **`socketd` + Tesla DBC + BrownPanda gateway** | Carried | Carried |
| UI layout & theme | Native C++ Qt (`2160×1080`) | DragonPilot C++ Qt | Stock C++ Qt (`2160×1080`, light `palette.h`) | **Stock C++ Qt (`1024×600` light, `exopilot_panel` + `MapdAreaRows`)** | Ambidextrous Light Android UX (`1024×600`, zero sidebars) | Wide Ambidextrous Light UX (`1600×600`, `1080+520 px` dock) |
| Driving inference | Tinygrad (QCOM) | Tinygrad (QCOM) | Tinygrad + **Chestnut eGPU** (`USB+AMD:LLVM`) | **Split RKNN (`driving_vision` + `driving_policy`) + ONNX PC** | Carried | Carried (RK3576 RKNN) |
| Cameras & perception NPU | Road + Wide | Road + Wide | Road + Wide (no Tinygrad YOLO / no `monod`) | **Stereo forward + Rear & Rear Blind-Spot L/R; RKNN `monod` (20 Hz) + Hailo-8/DX-M1M `segd`** | Carried | Carried (+ telephoto road) |
| Companion & accessories | ❌ | ❌ | ❌ (no BLE / no PLP on comma 3/3X) | **BLE-only PLP v5 GATT (`PlpSession` / `plp_gatt`)**: **NavPilot** (control & nav), **CornerPilot** (IWR6843+EFR32 rear radar), **OBD2** (`obd2d`) | Carried | Carried |

### Cruise, Braking & Speed Add-Ons

| Feature | openpilot v0.10.0 | EDP10 | NGP10 | EOP10 (this branch) | 01M / 02M | Proven Reference / Design |
|---|---|---|---|---|---|---|
| Longitudinal foundation | Stock ACC / EXP | `ACM` + `AEM` | **Adaptive `DLON`** (ACC↔E2E + force-stop) | **Carried byte-identical** + EOP planner wiring | Carried | FrogPilot CEM / Sunnypilot |
| `DriveMode`, profiles & `TJA` | Stock personalities | Stock DP | Eco/Normal/Sport/Custom + `adaptive_follow_gap` + `TJA` | **Carried** (`tja.py`) + `DriverPrefs` + NavPilot sync | Carried | FrogPilot / ExoPilot |
| **VTSC** (Vision Turn Speed) | ❌ | ❌ | ✅ `vtsc.py` (0–250 m curvature) | **Carried** + learned comfort (`TSCTargetLatAccel*`) | Carried | Sunnypilot SCC-V + FrogPilot |
| **MTSC** (Map Turn Speed) | ❌ | ❌ | ✅ `mtsc.py` + `blend_mtsc_vtsc` + `mapd` | **Carried** + `cslb` learned curve speeds + offline `mapd` | Carried | `pfeiferj/openpilot-mapd` |
| **MSLC / NSLC** (Speed Limits) | ❌ | ❌ | ✅ `SpeedLimitPolicy` (`LOWEST`) + `SLCOffset1..7` | **Carried** + `navd` + spoken pre-announce | Carried | FrogPilot SLC + offline `mapd` |
| **BRSC** (Bumpy Road Speed) | ❌ | ❌ | ✅ `brsc.py` (`-v[0]` vertical IMU + dropout guards) | **Carried** + **SQSC** surface-quality DB (`Paths.persist_root()`) | Carried | ExoPilot shared policy |
| **DDSC** (Driver Distraction Speed) | ❌ | ❌ | ✅ `ddsc.py` (SAM-driven) | **Carried byte-identical** | Carried | ExoPilot SAM |
| **GreenLight & LeadDeparture** | ❌ | ❌ | ✅ `green_light.py` + `lead_departure.py` | **Carried byte-identical** | Carried | FrogPilot / ExoPilot |
| **TLSC** (Traffic Light Stop) | ❌ | ❌ | ❌ (needs RKNN `monod` + `gridd`) | ✅ **RKNN `monod` road YOLO + HSV lamp → `gridd` → `tlsc.py` MPC stop-line (`3.0 m` hold)** | Carried | CarrotPilot / FrogPilot MPC |
| **RCSC** (Road Condition Speed) | ❌ | ❌ | ❌ (needs `surfaced` / `segd`) | ✅ **`rcsc.py` + `surfaced` wet/snow/ice slowdown** (`RCSCEnabled`) | Carried | ExoPilot |
| **CutInSpeed** (Adjacent Cut-In) | ❌ | ❌ | ❌ (needs `gridd` / `monod`) | ✅ **`cutin_adapter.py` + stereo/radar cut-in accel clamp** | Carried | ExoPilot |
| **RSS AEB** (Emergency Braking) | FCW only | FCW only | ❌ (mono camera unreliable for AEB) | ✅ **Stereo-camera + forward UART `radar3d` RSS AEB → latched `HOLD` + steering override cancel** | Carried | Mobileye RSS / ExoPilot |
| **LHLC** (Long-Horizon Lookahead) | ❌ | ❌ | ❌ (needs `pathd` / tele) | ✅ **500 m `pathd` long-horizon lookahead speed control** | Carried | ExoPilot |

### Steering, Lateral, Monitoring & Safety

| Feature | openpilot v0.10.0 | EDP10 | NGP10 | EOP10 (this branch) | 01M / 02M | Proven Reference / Design |
|---|---|---|---|---|---|---|
| Lateral foundation | Stock LKAS | `ALKA` + DP `RED` | **Adaptive `DLAT` + `ALCC`** | **Carried byte-identical** + `DesireHelper` live gates | Carried | Sunnypilot MADS / DLP |
| **RED / SOC / CAT / TurnDesire** | Basic LCA | DP `RED` | `road_edge` + `soc` + `cat` + `turn_desire` + `lane_gap` + `lc_lead_handoff` | **Carried** + surround rear-blind-spot & radar inputs | Carried | DragonPilot / Sunnypilot |
| **BlinkerPause & Resume Ramp** | ❌ | ❌ | ✅ `blinker_pause.py` + `steering_policy.py` | **Carried byte-identical** | Carried | Sunnypilot |
| **Driver Monitoring** | Camera DM | Camera DM | **SAM** (`driveractivityd` 20 Hz, no camera DM) | **Carried byte-identical** | Carried | ExoPilot SAM |
| **BSD & CornerPilot Radar** | OEM BSM | OEM BSM | OEM BSM only | ✅ **CornerPilot BLE `radar4d`/`radar2d` + Rear Blind-Spot L/R (`sided`) + silent-radar LCA block (`radarUnknown`)** | Carried | ExoPilot CornerPilot |
| **MonoD / GridD / SegD / PathD · DPP** | ❌ | ❌ | ❌ (moved cleanly to EOP10) | ✅ **RKNN `monod` (no Tinygrad YOLO) + Stereo BEV `gridd` (`leadsV3` + `DrivableFusion`) + `segd` + `pathd`/DPP** | Carried | ExoPilot |
| **AdaptD & SafetyManager** | Panda safety | Panda safety | Panda safety | ✅ **`adaptd` thermal/runtime derating + `SafetyManager` Layer-1 software gate + BrownPanda Layer-2 hardware gateway** | Carried | ExoPilot |

---

## 🌟 Highlight Features

| | Feature | Behavior |
|---|---|---|
| 🧠 | **Shared NGP10 Core (`lineage.py` 58/58)** | Adaptive `DLON`, `DLAT`, `ALCC`, `SAM`, `VTSC`, `MTSC`, `MSLC`/`NSLC`, `BRSC`, `DDSC`, `TJA`, `DriveMode`, `TurnDesire`, `RED`, `SOC`, `CAT`, `BlinkerPause`, `GreenLight`, `LeadDeparture`, `LCLeadHandoff`, `mapd`, `tripd`, and `locationd` flow byte-identical from `dev/NGP10` |
| 👁️ | **RKNN Detects, Stereo Measures, Card Segments** | RKNN YOLOv8 (`monod/rknn.py`, zero Tinygrad YOLO) runs across road/tele/rear cameras at 20 Hz; stereo forward depth feeds `gridd` (`leadsV3` + `stereoObjects`); optional Hailo-8 / DX-M1M runs `segd` drivable segmentation into `gridd` `DrivableFusion` and degrades gracefully if absent |
| 🛑 | **Stereo-Verified RSS AEB & End-to-End TLSC** | AEB is gated on stereo camera depth + optional 77 GHz UART `radar3d` (never mono-only) and brakes into latched `HOLD` with steering-override release; TLSC fuses RKNN road YOLO + HSV lamp state → `gridd` → `LongitudinalPlanner` virtual stop-line MPC (`3.0 m` stop hold + green/gas release) |
| 🛣️ | **Rule-Based `pathd` & DPP Lateral/Longitudinal Nudge** | `monod` → `gridd` → `pathd` (Deterministic Path Planner) computes safe encroachment avoidance nudges (`LatNudge` / `LonNudge`) with symmetric conflict cancellation, `CutInSpeed`, `SQSC`, `RCSC`, and 500 m `LHLC` |
| 📡 | **BLE-Only PLP v5 Companion Ecosystem (`PlpSession`)** | Single BLE GATT `plp_gatt` stack (`PlpSession`, zero legacy NCP or USB cable transports) connects **NavPilot** (bidirectional remote `device.setting_set` cockpit controls + navigation + `radarUnknown` HUD), **CornerPilot** (IWR6843+EFR32 rear blind-spot radar + silent-radar LCA protection), and **OBD2** (`obd2d` telemetry) |
| 🛡️ | **Dual-Layer Vehicle Safety & Rockchip HAL** | `socketd` Tesla-DBC adapter + `SafetyManager` (Layer 1) + `adaptd` derating backed by BrownPanda hardware gateway (Layer 2), with independent `RK3588Hardware` & `RK3576Hardware` adapters and exact DT/core affinity |

---

<a id="-verification--metadrive-3d"></a>

## 🧪 Verification & MetaDrive 3D (2026-12-13)

Full telemetry & `/scrutinize` bug log: [`exopilot/tests/METADRIVE_VERIFICATION_LOG.md`](exopilot/tests/METADRIVE_VERIFICATION_LOG.md)

Verified on Linux host PC (Ryzen 7 7840HS + NVIDIA RTX 4050 Laptop GPU EGL + PoCL OpenCL):
- **Host Unit & Boundary Suites**: **`790 passed, 28 skipped, 0 failed`** across `exopilot/tests/`, `monod/tests/`, `gridd/tests/`, `pathd/test/`, and `system/bluetoothd/` (`test_boundaries.py` incl. `test_no_legacy_ncp_names_in_code` PASS; `test_upstream_footprint.py` PASS; `exopilot/tools/lineage.py --parent dev/NGP10` **`58/58`** match).
- **UI Build & Lint**: `scons -j8 cereal common selfdrive/ui/tests/ui_snapshot` clean with `-Werror`; `qt5_ui_lint.py` **0 errors**; `1024×600` stock light UI snapshot rendered cleanly.
- **EOP10 MetaDrive 3D Closed-Loop (`test_eop10_metadrive_loop.py` + `test_hal_brownpanda_metadrive_loop.py` — 8/8 PASS)**:
  - **VTSC + DLON + DLAT + `CameraSim` (`v4l2d`)**: R=60 m curve slowdown & straight exit recovery, `320/320` on-lane, OpenCL NV12 VisionIPC frames.
  - **TLSC P0 + MSLC/NSLC + BRSC + Live Tesla CAN + `GridD`**: red-light virtual stop-line hold + green release, `SpeedPolicy.LOWEST`, BRSC vertical `-v[0]` axis & dropout reset, Tesla CAN checksums, `GridD` `leadsV3` & `DrivableFusion`.
  - **Stereo/Radar RSS AEB, BSD, SQSC, RCSC, LHLC, SAM/DDSC, `SideD`, `AdaptD`, `SafetyManager`**: RSS AEB stops into `HOLD` & cancels on steering override; pixel-to-brake TLSC; `SideD` BEV + `Radar2D` → `RadarZoneMonitor` BSD/LCA; `AdaptD` derating & `SafetyManager` TX blocking.
  - **Moved `monod` / `gridd` / `pathd` / DPP + `CutInSpeed` (`test_eop10_moved_monod_gridd_pathd_dpp`)**: RKNN `monod` → `gridd` → `pathd`/DPP physically nudges ego away from a 3D road-edge encroacher, clamps cut-in acceleration (`measurement_sigma` fix verified), and enforces zero Tinygrad YOLO.
  - **ExoPilot HAL / BrownPanda / CornerPilot `SideUnits` / `PlpSession` (`4/4 PASS`)**: `SideRearCalibration` → `sensors_tf.yaml` → `hal_geometry()` (`0.0000 m` error), UART `Radar3D` + BLE `Radar4D` → `GridD` + `AEB` `HOLD`, BrownPanda CAN `SafetyManager` RX/TX enforcement, and `SideUnits` handover + silent-radar LCA blocking + `PlpSession` `radarUnknown` loop.

---

## 🔧 Branches

| Branch | Install | Description | Recommended For |
|---|---|---|---|
| `dev/EDP10` | `git clone -b dev/EDP10` | Untouched DragonPilot 0.10.0 + `opendbc`/Panda car protocol ports ONLY (BYD Atto 3 & Chery/Omoda/iCaur/JAECOO) | Stable car-protocol & Panda safety verification on comma 3 |
| `dev/NGP10` | `git clone -b dev/NGP10` | Comma 3 / 3X Chestnut eGPU + Comma-3 ADAS add-ons (`DLON`/`DLAT`/`ALCC`/`SAM`/`VTSC`/`MTSC`/`MSLC`/`BRSC`) | comma 3 / 3X ExoPilot users |
| `dev/EOP10` **(this branch)** | `git clone -b dev/EOP10` | Rockchip RK3588/RK3576 ADAS base (RKNN `monod`, stereo `AEB`/`gridd`/`pathd`/DPP, `TLSC`/`RCSC`/`SQSC`/`BSD`, BLE PLP v5, stock `1024×600` light UI) | ExoPilot platform & ADAS developers |
| `dev/01M` | `git clone -b dev/01M` | **UX/UI-only** ambidextrous Android-style `1024×600` light Qt UI on RK3588 (100% EOP10 ADAS byte-identical) | ExoPilot 01M (`7"`) owners |
| `dev/02M` | `git clone -b dev/02M` | **UX/UI-only** wide ambidextrous `1600×600` light Qt UI (`1080+520 px` dock) on RK3576 (100% EOP10 ADAS byte-identical) | ExoPilot 02M (`9.1"`) owners |

`dev/EOP10`, `dev/01M`, and `dev/02M` share one driving/perception/BLE runtime tree; `common/build_profile.py` selects the default SoC and display geometry. See [`docs/eop/SHARED_PIPELINE.md`](docs/eop/SHARED_PIPELINE.md).

---

## 🧰 How to Install

```bash
git clone -b dev/EOP10 https://github.com/exo-elec/openpilot.git
```

Install the ExoPilot BSP on real RK3588 hardware first (`sudo ~/pilot/exopilot/scripts/install/setup_rk3588.sh && sudo reboot`).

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
