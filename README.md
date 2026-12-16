<div align="center" style="text-align: center;">

<h1>ExoPilot NGP10 🧭</h1>

<p>
  <b>Comma 3 / 3X openpilot v0.10.0 foundation with upstream Chestnut eGPU support and proven Comma-3 ADAS add-ons (DLON, DLAT, ALCC, SAM, VTSC, MTSC, MSLC/NSLC, BRSC, DDSC, TJA, offline mapd) — the portable controls core for EOP10, 01M, and 02M.</b>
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
[![Branch](https://img.shields.io/badge/Branch-dev%2FNGP10-blue)](https://github.com/exo-elec/openpilot/tree/dev/NGP10)
[![Hardware](https://img.shields.io/badge/Hardware-comma%203%20%2F%203X%20%2B%20Chestnut-0a7ea4)](docs/BRANCH_PURPOSES.md)
[![Display](https://img.shields.io/badge/UI-Stock%20Light%202160%C3%971080-brightgreen)](docs/tasks/NGP10.md)
[![Latest commit](https://img.shields.io/github/last-commit/exo-elec/openpilot/dev%2FNGP10?label=Latest%20commit)](https://github.com/exo-elec/openpilot/commits/dev/NGP10)
[![Issues](https://img.shields.io/github/issues/exo-elec/openpilot?label=Issues)](https://github.com/exo-elec/openpilot/issues)

</div>

---

## Using ExoPilot NGP10 in a car

To use **ExoPilot NGP10** in a car, you need four things:

1. **Device:** a **comma 3 / 3X** (Snapdragon 845), optionally paired with a **USB-C Chestnut eGPU** (`USB+AMD:LLVM`).
2. **Software:** `dev/NGP10` — portable ExoPilot controls foundation built on **openpilot v0.10.0** (`c085b8af19`).
3. **Car:** a supported car (see [docs/CARS.md](docs/CARS.md)).
4. **Harness:** matching comma vehicle harness.

ExoPilot is in active development and has not been road-certified on a real vehicle. Read [docs/SAFETY.md](docs/SAFETY.md) before driving.

---

<a id="feature-comparison"></a>

## Feature Comparison: openpilot → EDP10 → NGP10 → EOP10 → 01M → 02M

**Reviewed:** 2026-12-13 · **Reference:** openpilot v0.10.0 (`c085b8af19`) · **Branch rules:** [`docs/BRANCH_PURPOSES.md`](docs/BRANCH_PURPOSES.md) · **Tasks:** [`docs/tasks/NGP10.md`](docs/tasks/NGP10.md) · **Lineage gate:** [`exopilot/tools/lineage.py`](exopilot/tools/lineage.py) (**58 portable Python files** flow byte-identical `NGP10 → EOP10 → 01M → 02M`)

```mermaid
flowchart LR
  DP["DragonPilot 0.10.0"] --> EDP["EDP10 · comma 3 (opendbc + Panda car protocol verification ONLY)"]
  OP["openpilot v0.10.0"] --> NGP["NGP10 · comma 3/3X (Chestnut eGPU + Comma-3 ADAS add-ons)"]
  EDP -. "verified car protocols" .-> NGP
  NGP --> EOP["EOP10 · RK3588/RK3576 (RKNN/Stereo/AEB/DPP + BLE PLP v5)"]
  EOP --> M1["01M · RK3588 1024×600 (Light Ambidextrous UX/UI only)"]
  M1 --> M2["02M · RK3576 1600×600 (Wide Light Ambidextrous UX/UI only)"]
```

> **Sensor & compute boundary (`NGP10` vs `EOP10`):** `NGP10` proves every feature that runs reliably on **comma 3 / 3X** (road + wide cameras + IMU + offline OSM `mapd` + Chestnut eGPU). **Tinygrad YOLO is retired**, and **RKNN `monod`/`gridd`/`surfaced`/`pathd`/DPP**, **stereo-verified `AEB`** (mono camera depth is unreliable for emergency braking), **`TLSC`**, **`RCSC`**, **`SQSC`**, **`BSD`**, **`LHLC`**, **`AdaptD`**, **`SafetyManager`**, and **BLE PLP v5** all start on **`dev/EOP10`**.

### Platform, Hardware & Display

| Capability | openpilot v0.10.0 | EDP10 | NGP10 (this branch) | EOP10 | 01M | 02M |
|---|---|---|---|---|---|---|
| Platform / SoC | comma 3/3X | comma 3/3X | **comma 3 / 3X (Snapdragon 845)** | Rockchip RK3588 / RK3576 HAL | RK3588 (`8 GB`) | RK3576 (`8 GB`) |
| Vehicle interface | `card` + OpenDBC | `card` + BYD/Chery Panda | **`card` + pinned OpenDBC** | `socketd` + Tesla DBC + BrownPanda | Carried | Carried |
| UI layout & theme | Native C++ Qt (`2160×1080`) | DragonPilot C++ Qt | **Stock C++ Qt (`2160×1080`, light `palette.h`, `features_panel` + `MapdAreaRows`)** | Stock C++ Qt (`1024×600` light) | Ambidextrous Light Android UX (`1024×600`) | Wide Ambidextrous Light UX (`1600×600`) |
| Driving inference | Tinygrad (QCOM) | Tinygrad (QCOM) | **Tinygrad (QCOM) + Direct Upstream Chestnut eGPU** (`USB+AMD:LLVM` + warm fallback + `ChestnutStatus`) | Split RKNN + ONNX PC | Carried | Carried (RK3576 RKNN) |
| Cameras & perception | Road + Wide | Road + Wide | **Road + Wide only** (no Tinygrad YOLO / no `monod`) | Stereo + Rear/BSD L/R + RKNN `monod`/`gridd`/`segd`/`pathd` | Carried | Carried (+ telephoto) |
| Companion & BLE PLP v5 | ❌ | ❌ | ❌ (no BLE / no PLP on comma 3/3X) | BLE-only PLP v5 (`NavPilot`, `CornerPilot`, `OBD2`) | Carried | Carried |

### Cruise, Braking & Speed Add-Ons

| Feature | openpilot v0.10.0 | EDP10 | NGP10 (this branch) | EOP10 / 01M / 02M | Proven Reference / Design |
|---|---|---|---|---|---|
| Longitudinal foundation | Stock ACC / EXP | DragonPilot `ACM` + `AEM` | **Adaptive `DLON`** (Highway / Urban / Dynamic ACC↔E2E + force-stop) | Carried byte-identical | FrogPilot CEM / Sunnypilot |
| `DriveMode`, profiles & `TJA` | Stock personalities | Stock DP | **Eco / Normal / Sport / Custom + `adaptive_follow_gap` + `speed_zones` + `TJA`** | Carried + NavPilot sync | FrogPilot / ExoPilot |
| **VTSC** (Vision Turn Speed) | ❌ | ❌ | ✅ **`vtsc.py`** (0–250 m vision curvature + comfort buckets) | Carried + learned comfort | Sunnypilot SCC-V + FrogPilot |
| **MTSC** (Map Turn Speed) | ❌ | ❌ | ✅ **`mtsc.py` + `blend_mtsc_vtsc`** (150–500 m OSM curves, 3.0 s hold) | Carried + `cslb` learned speeds | `pfeiferj/openpilot-mapd` |
| **MSLC / NSLC** (Speed Limits) | ❌ | ❌ | ✅ **`mslc.py` + `SpeedLimitPolicy` (`LOWEST`) + `SLCOffset1..7`** | Carried + `navd` voice | FrogPilot SLC + offline `mapd` |
| **Offline OSM `mapd`** | ❌ | ❌ | ✅ **Vendored `third_party/mapd/` v2.4.0** + `MapdAreaRows` downloader | Carried | `pfeiferj/openpilot-mapd` |
| **BRSC** (Bumpy Road Speed) | ❌ | ❌ | ✅ **`brsc.py`** (comma 3 `-v[0]` vertical IMU + finite & dropout guards) | Carried + `SQSC` DB | ExoPilot shared policy |
| **DDSC** (Driver Distraction Speed) | ❌ | ❌ | ✅ **`ddsc.py`** (SAM-driven gentle slowdown + instant steering recovery) | Carried byte-identical | ExoPilot SAM |
| **GreenLight & LeadDeparture** | ❌ | ❌ | ✅ **`green_light.py` + `lead_departure.py`** (standstill launch alerts) | Carried byte-identical | FrogPilot / ExoPilot |
| **TLSC / RCSC / SQSC / CutIn / AEB / LHLC** | ❌ (FCW only) | ❌ | ❌ (requires RKNN `monod` / stereo / `surfaced` / `radar3d`) | ✅ Active on `dev/EOP10`+ | ExoPilot Rockchip stack |

### Steering, Lateral, Monitoring & Services

| Feature | openpilot v0.10.0 | EDP10 | NGP10 (this branch) | EOP10 / 01M / 02M | Proven Reference / Design |
|---|---|---|---|---|---|
| Lateral foundation | Stock LKAS | `ALKA` + DP `RED` | **Adaptive `DLAT` + `ALCC`** (Always-on Lane Centering, 3 brake modes) | Carried byte-identical | Sunnypilot MADS / DLP |
| **RED / SOC / CAT / TurnDesire** | Basic LCA | DP `RED` | ✅ **`road_edge.py` + `soc.py` + `cat.py` + `turn_desire.py`** | Carried + surround inputs | DragonPilot / Sunnypilot / ExoPilot |
| **BlinkerPause & Resume Ramp** | ❌ | ❌ | ✅ **`blinker_pause.py` + `steering_policy.py`** | Carried byte-identical | Sunnypilot |
| **LCA Gap/Width & Lead Handoff** | ❌ | ❌ | ✅ **`lane_gap.py` + `lc_lead_handoff.py`** | Carried + CornerPilot BSD | ExoPilot |
| **Driver Monitoring** | Camera DM | Camera DM | **SAM** (`driveractivityd` 20 Hz, no camera DM) | Carried byte-identical | ExoPilot SAM |
| **TripD & LocationD** | Basic | Basic | ✅ **`tripd` + `locationd` (`LaneFilter`, GNSS cross-check helpers)** | Carried | ExoPilot |

---

## 🌟 Highlight Features

| | Feature | Behavior |
|---|---|---|
| ⚡ | **Direct Upstream Chestnut eGPU Support** | Runs upstream openpilot Chestnut big models over USB-C (`USB+AMD:LLVM` / Tinygrad) on comma 3 / 3X with warm small-model fallback and `ChestnutStatus` alerts — zero phone tether or custom transport needed |
| 🧠 | **Adaptive `DLON` + `DLAT` + `ALCC` + `DriveMode`** | Highway/Urban/Dynamic ACC↔E2E longitudinal arbitration paired with laneful↔laneless lateral control, Eco/Normal/Sport/Custom profiles, `TJA`, and Always-on Lane Centering |
| 🗺️ | **Full Comma-3 Speed Add-On Suite + Offline `mapd`** | `VTSC` (vision curves), `MTSC` (OSM map curves with 150–500 m lookahead), `MSLC`/`NSLC` (speed-limit buckets & confirmation), `BRSC` (vertical `-v[0]` IMU bump control), `DDSC` (SAM distraction decay), `GreenLight`, and `LeadDeparture` |
| 🛡️ | **Safe Lane-Change & Road-Edge Ergonomics** | `RED` (road-edge blocking & warning), `SOC` (smart lane offset), `CAT` (bounded steer-ratio/stiffness adaptation), `TurnDesire`, `BlinkerPause` + smooth `SteeringResumeRamp`, `LCAGap`/`LCALaneWidth`, and `LCLeadHandoff` |
| 🧭 | **SAM (`driveractivityd`) + Clean Upstream Footprint** | 20 Hz steering/pedal activity monitoring replaces camera DM while keeping the upstream openpilot diff minimal (`+634/-166` lines) so upstream merges stay painless |
| 🧬 | **Portable Core for EOP10 → 01M → 02M (`58/58`)** | Every portable policy in `exopilot/` flows byte-identical down the linear rebase chain (`lineage.py` verified) — prove it once on comma 3, inherit it automatically on ExoPilot hardware |

---

<a id="-verification--metadrive-3d"></a>

## 🧪 Verification & MetaDrive 3D (2026-12-13)

Verified on Linux host PC (Ryzen 7 7840HS + NVIDIA RTX 4050 Laptop GPU EGL + PoCL OpenCL):
- **Host Unit, Boundary & Footprint Suites**: **`365 passed, 0 failed`** across `exopilot/tests/` (`test_boundaries.py` PASS, `test_upstream_footprint.py` PASS with `+634/-166` upstream diff; `features_panel.o` builds cleanly with `-Werror`).
- **MetaDrive 3D Closed-Loop (`test_ngp10_metadrive_loop.py` — 4/4 PASS)**:
  - **VTSC + DLON + DLAT + Camera Pipeline**: R=60 m curve slowdown & straight exit recovery, `320/320` on-lane tracking, DLAT laneful↔laneless switching, GPU EGL → PoCL OpenCL NV12 → VisionIPC frames.
  - **MSLC/NSLC + BRSC + SAM/DDSC**: `SpeedLimitPolicy.LOWEST`, BRSC vertical `-v[0]` washboard slowdown with `v[2]` rejection & IMU dropout reset, SAM → DDSC speed decay & immediate `steeringPressed` recovery.
  - **3D Traffic (`MTSC` / `TJA` / `ALCC` / `RED` / `CAT` / `LCLeadHandoff` / `SOC`)**: real 3D stop-and-go (`TJA`), `MTSC → VTSC` handover, `ALCC` 3 brake modes, `RED` warning/nudge, `CAT` bounded adaptation, 3D adjacent-car LCA lead handoff & `SOC`.
  - **`DriveMode` + `locationd` GNSS / `LaneFilter`**: strictly ordered 3D exit speeds (`eco < normal < sport`) with `custom` preservation, GNSS `phone_fix`/`lever_arm`/`crosscheck` + `BadFix` guard, and `LaneFilter` 3D lane-change tracking.

---

## 🔧 Branches

| Branch | Install | Description | Recommended For |
|---|---|---|---|
| `dev/EDP10` | `git clone -b dev/EDP10` | Untouched DragonPilot 0.10.0 + `opendbc`/Panda car protocol ports ONLY (BYD Atto 3 & Chery/Omoda/iCaur/JAECOO) | Stable car-protocol & Panda safety verification on comma 3 |
| `dev/NGP10` **(this branch)** | `git clone -b dev/NGP10` | Comma 3 / 3X Chestnut eGPU + Comma-3 ADAS add-ons (`DLON`/`DLAT`/`ALCC`/`SAM`/`VTSC`/`MTSC`/`MSLC`/`BRSC`) | comma 3 / 3X ExoPilot users |
| `dev/EOP10` | `git clone -b dev/EOP10` | Rockchip RK3588/RK3576 ADAS base (RKNN `monod`, stereo `AEB`/`gridd`/`pathd`/DPP, `TLSC`/`RCSC`/`SQSC`/`BSD`, BLE PLP v5, stock `1024×600` light UI) | ExoPilot platform & ADAS developers |
| `dev/01M` | `git clone -b dev/01M` | **UX/UI-only** ambidextrous Android-style `1024×600` light Qt UI on RK3588 (100% EOP10 ADAS byte-identical) | ExoPilot 01M (`7"`) owners |
| `dev/02M` | `git clone -b dev/02M` | **UX/UI-only** wide ambidextrous `1600×600` light Qt UI (`1080+520 px` dock) on RK3576 (100% EOP10 ADAS byte-identical) | ExoPilot 02M (`9.1"`) owners |

---

## 🧰 How to Install

```bash
git clone -b dev/NGP10 https://github.com/exo-elec/openpilot.git
```

---

## 🐞 Bug Reports / Feature Requests

Open an issue on **[GitHub](https://github.com/exo-elec/openpilot/issues)** with branch, device, vehicle, reproduction steps, and logs.

---

## 📋 Credits & Proven References

- **[commaai/openpilot](https://github.com/commaai/openpilot)**: baseline openpilot v0.10.0 & upstream Chestnut eGPU support (MIT)
- **[sunnypilot](https://github.com/sunnypilot/sunnypilot)**: reference concepts for vision turn speed (`SCC-V`), blinker pause lateral, and dynamic lane-confidence LCA gating
- **[FrogPilot](https://github.com/FrogAi/FrogPilot)**: reference concepts for curve comfort buckets, speed-limit bucket offsets/confirmation (`SLC`), adaptive acceleration profiles, conditional experimental switching, and README feature-table layout
- **[CarrotPilot](https://github.com/sunnyhaibin/carrotpilot)**: community longitudinal tuning & BYD protocol references
- **[DragonPilot](https://github.com/dragonpilot-community/dragonpilot)**: reference concepts for conservative road-edge and lane-change ergonomics
- **[pfeiferj/openpilot-mapd](https://github.com/pfeiferj/openpilot-mapd)**: vendored offline OSM `mapd` v2.4.0 binary & download menu

---

## ⚖️ Safety & Legal

- **ExoPilot** is a modified version of **openpilot v0.10.0** under the MIT license (see [LICENSE](LICENSE)). Not affiliated with or endorsed by comma.ai.
- Camera-based driver monitoring is replaced by **SAM** (`driveractivityd`), which monitors driver steering/pedal input availability (not gaze or sleep) and never switches off on its own. Always watch the road and stay ready to take over.
- See [docs/SAFETY.md](docs/SAFETY.md). **ALPHA RESEARCH SOFTWARE — NOT ROAD-CERTIFIED. NO WARRANTY EXPRESSED OR IMPLIED.**
