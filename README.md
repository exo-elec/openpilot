<div align="center" style="text-align: center;">

<h1>ExoPilot 02M 🚀</h1>

<p>
  <b>Wide 1600×600 native C++ Qt ADAS for ExoPilot 02M (Rockchip RK3576) — inheriting the full verified NGP10 + EOP10 + 01M stack, 8-camera RKNN/Hailo/DX perception (with telephoto road camera), corner/forward/Wi-Fi radar, and BrownPanda gateway.</b>
</p>

<h3>
  <a href="#feature-comparison">Features</a>
  <span> · </span>
  <a href="#-highlight-features">Highlights</a>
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
[![Latest commit](https://img.shields.io/github/last-commit/exo-elec/openpilot/dev%2F02M?label=Latest%20commit)](https://github.com/exo-elec/openpilot/commits/dev/02M)
[![Issues](https://img.shields.io/github/issues/exo-elec/openpilot?label=Issues)](https://github.com/exo-elec/openpilot/issues)

</div>

---

## Using ExoPilot in a car

To use **ExoPilot** in a car, you need four things:

1. **Device:** an **ExoPilot 01M (RK3588) or 02M (RK3576) device**, with its matching build profile.
2. **Software:** the matching branch (`dev/EOP10`, `dev/01M`, or `dev/02M`). See *How to Install* below.
3. **Car:** a supported car via BrownPanda gateway. See [docs/CARS.md](docs/CARS.md).
4. **Harness:** the vehicle harness connecting the device to the car.

ExoPilot is in active development and has not been road-certified on a real vehicle. Read [docs/SAFETY.md](docs/SAFETY.md) before driving.

---

<a id="feature-comparison"></a>

## Feature Comparison: openpilot → EDP10 → NGP10 → EOP10 → 01M → 02M

**Reviewed:** 2026-12-01 · **Reference:** openpilot v0.10.0 (`c085b8af19`) · **Lineage gate:** [`exopilot/tools/lineage.py`](exopilot/tools/lineage.py) (**128 portable Python files** match `dev/NGP10` byte-for-byte across `EOP10 → 01M → 02M`).

```mermaid
flowchart LR
  DP["DragonPilot 0.10.0"] --> EDP["EDP10 · comma 3 (ACM/AEM/ALKA/Camera DM + add-ons)"]
  OP["openpilot v0.10.0"] --> NGP["NGP10 · comma 3 (DLON/DLAT/ALCC/SAM/MonoD foundation)"]
  EDP -. "shared pure policies" .-> NGP
  NGP --> EOP["EOP10 · RK3588/RK3576 HAL · C++ Qt 1024×600"]
  EOP --> M1["01M · RK3588 · C++ Qt 1024×600 themed"]
  M1 --> M2["02M · RK3576 · C++ Qt 1600×600 wide"]
```

### Platform, Vehicle Integration & Display

| Capability | openpilot v0.10.0 | EDP10 | NGP10 | EOP10 | 01M | 02M (this branch) |
|---|---|---|---|---|---|---|
<<<<<<< HEAD
<<<<<<< HEAD
| Platform / SoC | comma 3/3X | comma 3/3X | comma 3/3X | **Rockchip RK3588 / RK3576 HAL** | RK3588 default | RK3576 default |
| Vehicle interface | `card` + OpenDBC | `card` + vendored OpenDBC (BYD/Chery) | `card` + pinned OpenDBC | **`socketd` + Tesla DBC + BrownPanda gateway** | Carried | Carried |
| UI backend | Native C++ Qt | DragonPilot C++ Qt | Native C++ Qt (`features_panel`) | **Native C++ Qt (`1024×600`, `exopilot_panel` + `MapdAreaRows`)** | Native C++ Qt (`1024×600` themed) | Native C++ Qt (`1600×600` wide) |
| Driving inference | Tinygrad (QCOM) | Tinygrad (QCOM) | Tinygrad + Phone BigModel | **Split RKNN (`driving_vision` + `driving_policy`) + ONNX PC + Flagship Phone BigModel (iOS Apple Silicon & Snapdragon 8-series: S25/S26, POCO F8/F9 Ultra; one-way RKNN fallback)** | Carried | Carried (RK3576 RKNN) |
=======
| Platform / SoC | comma 3/3X | comma 3/3X | comma 3/3X | Rockchip RK3588 / RK3576 HAL | **RK3588 default (`8 GB` 01M)** | RK3576 default |
| Vehicle interface | `card` + OpenDBC | `card` + vendored OpenDBC (BYD/Chery) | `card` + pinned OpenDBC | `socketd` + Tesla DBC + BrownPanda gateway | **Carried** | Carried |
| UI backend | Native C++ Qt | DragonPilot C++ Qt | Native C++ Qt (`features_panel`) | Native C++ Qt (`1024×600`) | **Themed C++ Qt (`1024×600`, Drive Mode + QSS + `MapdAreaRows`)** | Native C++ Qt (`1600×600` wide) |
=======
| Platform / SoC | comma 3/3X | comma 3/3X | comma 3/3X | Rockchip RK3588 / RK3576 HAL | RK3588 default (`8 GB` 01M) | **RK3576 default (`8 GB` 02M)** |
| Vehicle interface | `card` + OpenDBC | `card` + vendored OpenDBC (BYD/Chery) | `card` + pinned OpenDBC | `socketd` + Tesla DBC + BrownPanda gateway | Carried | **Carried** |
| UI backend | Native C++ Qt | DragonPilot C++ Qt | Native C++ Qt (`features_panel`) | Native C++ Qt (`1024×600`) | Themed C++ Qt (`1024×600`) | **Wide C++ Qt (`1600×600`, Drive Mode + QSS + `MapdAreaRows`)** |
>>>>>>> cf91d6646 (docs(02m): update FrogPilot-style README and 2026-11-28 RK3576/1600x600 verification log)
| Driving inference | Tinygrad (QCOM) | Tinygrad (QCOM) | Tinygrad + Phone BigModel | **Split RKNN (`driving_vision` + `driving_policy`) + ONNX PC + Phone BigModel** | Carried | Carried (RK3576 RKNN) |
>>>>>>> 261f0e723 (docs(01m): update FrogPilot-style README, CLAUDE.md, DLON/DLAT docs, and 2026-11-28 task log)
| Multi-camera & accel card | Front + Wide | Front + Wide | Front + Wide + exp `monod` | **RKNN YOLO (road/tele/side/rear @ 20 Hz) + Hailo-8 / DX-M1M `segd` drivable** | Carried (7 cam) | Carried (8 cam + tele) |
| Phone link | — | — | PLP v5 USB/TCP (`plpd` `:5601`) | **Single-owner NavPilot `PilotLinkManager`: PLP v5 USB/TCP (`:5601`) → legacy NCP cable (`:5598`) → BLE GATT (`0x0602` BlindSpot + `radarUnknown`)** | Carried | Carried |

### Cruise, Braking & Speed Controllers

| Feature | openpilot v0.10.0 | EDP10 | NGP10 | EOP10 / 01M / 02M | Proven Reference / Design |
|---|---|---|---|---|---|
| Longitudinal foundation | Stock ACC / EXP | `ACM` + `AEM` | **Adaptive `DLON`** (ACC↔E2E + force-stop) | **Carried byte-identical** + EOP planner wiring | FrogPilot CEM / Sunnypilot |
| Profiles, adaptive gap & TJA | Stock personalities | `speed_zones` + `dp_tja` | Eco/Normal/Sport + `adaptive_follow_gap` + `TJA` | **Carried** (shared `exopilot/.../tja.py`) + `DriverPrefs` | FrogPilot / ExoPilot |
| **VTSC** (Vision Turn Speed) | ❌ | ✅ opt-in | ✅ `vtsc.py` | **Carried** + learned comfort (`TSCTargetLatAccel*`) | Sunnypilot SCC-V + FrogPilot |
| **MTSC** (Map Turn Speed) | ❌ | ✅ opt-in | ✅ `mtsc.py` + `blend_mtsc_vtsc` | **Carried** + `cslb` learned curve speeds + offline `mapd` | `pfeiferj/openpilot-mapd` |
| **MSLC / NSLC** (Speed Limits) | ❌ | ✅ MSLC | ✅ `SpeedLimitPolicy` (`LOWEST`) + `SLCOffset1..7` | **Carried** + upstream `navd` + spoken pre-announce | FrogPilot SLC + offline `mapd` |
| **TLSC** (Traffic Light Stop) | ❌ | ❌ | ✅ `tlsc.py` + virtual stop-line MPC (`3.0 m` buffer) | **Carried** + RKNN road YOLO HSV classifier (`monod` → `gridd`) | CarrotPilot / FrogPilot stop-line MPC |
| **BRSC** (Bumpy Road Speed) | ❌ | ✅ | ✅ `brsc.py` (`-v[0]` vertical IMU + finite/dropout guards) | **Carried** + `SQSC` surface quality DB (`Paths.persist_root()`) | ExoPilot shared policy |
| **DDSC / RCSC** | ❌ | ❌ | ✅ `ddsc.py` (SAM) + `rcsc.py` | **Carried** + `surfaced` road-condition inputs | ExoPilot |
| **RSS AEB & LHLC** | FCW only | FCW only | — | **Optional RSS AEB** (forward UART `radar3d`) + **LHLC** 500 m `pathd` | ExoPilot |

### Lateral, Monitoring, Radar & Perception Ownership

| Feature | openpilot v0.10.0 | EDP10 | NGP10 | EOP10 / 01M / 02M | Proven Reference / Design |
|---|---|---|---|---|---|
| Lateral foundation | Stock LKAS | `ALKA` + DP `RED` | **Adaptive `DLAT` + `ALCC`** | **Carried byte-identical** + `DesireHelper` live `modelV2` gates | Sunnypilot MADS / DLP |
| **RED / SOC / CAT / LCA** | Basic LCA | RED + CAT + LCA guards | `road_edge` + `soc` + `cat` + `lane_gap` + `lc_lead_handoff` | **Carried** + surround camera/radar inputs | DragonPilot / Sunnypilot / ExoPilot |
| **Blinker Pause & Resume Ramp** | ❌ | ✅ | ✅ `blinker_pause.py` + `steering_policy.py` | **Carried** | Sunnypilot blinker-pause |
| **Driver Monitoring** | Camera DM | Camera DM | **SAM** (`driveractivityd` 20 Hz, no camera DM) | **Carried byte-identical** | ExoPilot SAM |
| **Radar3D / Radar4D / Radar2D** | OEM radar | OEM radar | Planar `radar2d` contract | **77 GHz UART `radar3d` + BLE `radar4d` (`radar2d` view) + 02M Wi-Fi** | ExoPilot |
| **GridD / SegD / PathD / DPP** | ❌ | ❌ | Portable `monod`/`gridd`-lite/`pathd` | **Full BEV `gridd` (`leadsV3` + `DrivableFusion`) + `segd` + `pathd`/`DPP`** | ExoPilot |

---

## 🌟 Highlight Features

| | Feature | Behavior |
|---|---|---|
| 🧠 | **Shared NGP10 Core (`lineage.py` 129/129)** | Adaptive `DLON`, `DLAT`, `ALCC`, `SAM`, `VTSC`, `MTSC`, `MSLC`/`NSLC`, `TLSC`, `BRSC`, `DDSC`, `RCSC`, `TJA`, `DPP`, and PLP v5 companion handlers flow byte-identical from `dev/NGP10` into `EOP10 → 01M → 02M` |
| 🚦 | **End-to-End TLSC Red-Light Stopping** | `monod` road YOLO + HSV lamp classifier → `gridd` `stereoObjects` (`trafficLight`) → `LongitudinalPlanner` virtual stop-line MPC (`3.0 m` stop buffer, full standstill hold, immediate green/gas release) |
| 👁️ | **RKNN Detects, Card Segments** | YOLOv8 runs on on-die RKNN across road/side/rear cameras (20 Hz); optional Hailo-8 or DX-M1M runs TwinLiteNet+ drivable segmentation via `segd` → `gridd` `DrivableFusion` and degrades gracefully if absent |
| 📡 | **Dual-Layer Vehicle Safety, `SideUnits` & Radar** | `socketd` Tesla-DBC adapter + `SafetyManager` (Layer 1) backed by BrownPanda hardware gateway (Layer 2), paired with forward 77 GHz UART `radar3d`, BLE surround `radar4d`/`radar2d` (`SideUnitsCache`), silent-radar LCA blocking (`"Side Radar Not Reporting"` vs OEM CAN BSM), and NavPilot `radarUnknown` telemetry |
| 📱 | **NavPilot Companion (`PLP v5` USB + BLE Parity + Flagship Phone Offload)** | Single-owner break-before-make `PilotLinkManager` (`plpd :5601` → NCP `:5598` → BLE) carrying `core`/`device`/`vehicle`/`drive`/`perception`/`locate` (USB strict superset of BLE GATT `plp_gatt`, [`PLP_SERVICE_INVENTORY.md`](exopilot/docs/PLP_SERVICE_INVENTORY.md)) with zero duplicate sends; phone driving-model offload targets **iOS Apple Silicon** and **Android Snapdragon 8-series (`SM8450+`: Samsung Galaxy S25/S26, POCO F8/F9 Ultra)** with one-way fallback to on-board RKNN |
| 🖥️ | **Unified C++ Qt UI & Rockchip HAL** | Native C++ Qt UI compiled via SCons (`1024×600` on `EOP10`/`01M`, `1600×600` on `02M`) with independent `RK3588Hardware` & `RK3576Hardware` adapters, exact NUL-delimited DT detection, and correct A55 (`0–3`) / A76·A72 (`4–7`) core affinity |

---

### 🧪 Host Simulation & MetaDrive 3D Verification (2026-12-01)

Full telemetry & `/scrutinize` bug log: [`exopilot/tests/METADRIVE_VERIFICATION_LOG.md`](exopilot/tests/METADRIVE_VERIFICATION_LOG.md)

Verified on Linux host PC (Ryzen 7 7840HS + NVIDIA RTX 4050 Laptop GPU EGL + PoCL 5.0 OpenCL + Android 14 AVD):
- **Build & Gate (`dev/02M`)**: `scons -j8 cereal common selfdrive/ui/ui selfdrive/ui/tests/ui_snapshot` clean; `test_02m_profile_and_ui.py` verified `cpp`/`rk3576`/`(1600, 600)`, `Jenkinsfile` targeting `rk3576`, and offscreen `ui_snapshot` rendering of Device, WiFi, Bluetooth, Driving (with Drive Mode), Safety, Display at `1600×600`, plus hidden Advanced panel; `exopilot/tools/lineage.py --parent dev/NGP10` **129/129** match; `./test.sh` **74/74** hardware + lint + shebang passed; `test_boundaries.py` **4/4** passed; `bluetoothd` + PLP companion & `phone_fix`/`crosscheck` unit suites passed.
- **02M & EOP10 Core MetaDrive 3D (`test_eop10_metadrive_loop.py` — 3/3 PASS + 4-camera/tele, `radar4d` costmap & `DlonMode`)**:
  - **VTSC + DLON + DLAT + `CameraSim` (`v4l2d` + `tele_camera`)**: R=60 m curve slowdown & straight exit recovery (`8.65 -> 10.38 m/s`), `320/320` on-lane, OpenCL NV12 VisionIPC (`16` frames), plus `02M` 4-camera/telephoto, Wi-Fi `radar4d` costmap & `DlonMode` verification.
  - **TLSC P0 + MSLC/NSLC + BRSC + Live Tesla CAN + `GridD`**: red-light stop (`41.2 m / 60 m`, `0.11 m/s`) + green release; `SpeedPolicy.LOWEST` (`8.99 m/s`); BRSC vertical `-v[0]` roughness + dropout reset; `SimulatedCar` Tesla CAN checksums; `GridD` `leadsV3` `yRel` flip & `DrivableFusion` ego-motion shift.
  - **3D Perception, RSS AEB, BSD, SQSC, RCSC, LHLC, SAM/DDSC, `SideD`, `AdaptD`, `SafetyManager`**: radar-only RSS AEB stops into `HOLD` (`gap=2.11 m`, `-3.48 m/s²`) & cancels on steering override; pixel-to-brake TLSC (`-1.80 m/s²`); `SideD` BEV + `Radar2D` → `RadarZoneMonitor` BSD/LCA; `AdaptD` derating & `SafetyManager` TX block.
- **ExoPilot HAL / BrownPanda / `SideUnits` MetaDrive 3D (`test_hal_brownpanda_metadrive_loop.py` — 4/4 PASS)**:
  - HAL `SideRearCalibration` → `sensors_tf.yaml` → `hal_geometry()` (`0.0000 m` BEV round-trip error) + HAL BLE `radar_ble`, HAL `Radar3D` UART + `Radar4D` live UDP → `GridD` + `AEB` latched `HOLD`, BrownPanda Tesla CAN `SafetyManager` RX/TX enforcement (`80` allowed / `6` blocked), and `SideUnits` handover + silent-radar LCA blocking + `selfdrived` alert text + `NCPSession` driving→parked→daemon-dead `radarUnknown` loop.
- **Cross-Repo Big-Model / NavPilot / PLP v5 / JetLink v3 & Live Android 14 APK (`6/6` + `2/2` PASS)**:
  - Real ONNX Big-Model TCP + `BigModelFacade(ONE_WAY)` unplug fallback, NavPilot Dart NPBM (`12` bit-exact frames), NavPilot Dart PLP v5 (`MTU=16384` → `MTSC`), `jetlink` v3 (`15` frames, `p50=0.78 ms`), live Flutter `PilotLinkManager` BLE ↔ `plpd` break-before-make failover & capability reconciliation (`dupes=0`, `core_only_locate_null=True`), live Flutter `Client` ↔ `plpd` PLP v5 companion services (`device`/`vehicle`/`drive`/`perception`: `eco=17.28 < sport=17.67 m/s`, `telem=4`, `radar_unknown=True`, `dupes=0`, `failover=ble`) with BLE GATT `plp_gatt` parity, and live Android 14 AOT APK ↔ `adb reverse` ↔ MetaDrive 3D (`48 MB` `arm64-v8a` `--release` APK, `navpilot` **239/239 PASS**).

---

## 🔧 Branches

| Branch | Install | Description | Recommended For |
|---|---|---|---|
| `dev/EDP10` | `git clone -b dev/EDP10` | DragonPilot `ACM`/`AEM`/`ALKA` + Camera DM + BYD/Chery Panda + VTSC/MTSC/MSLC/BRSC | comma 3/3X DragonPilot users |
| `dev/NGP10` | `git clone -b dev/NGP10` | Portable adaptive `DLON`/`DLAT`/`ALCC`/`SAM`/`MonoD` + BigModel + PLP v5 | comma 3/3X ExoPilot users |
| `dev/EOP10` | `git clone -b dev/EOP10` | Shared Rockchip RK3588/RK3576 ExoPilot base (`1024×600` C++ Qt) | ExoPilot developers |
| `dev/01M` | `git clone -b dev/01M` | Shared EOP features with themed `1024×600` C++ Qt UI on RK3588 | ExoPilot 01M owners |
| `dev/02M` | `git clone -b dev/02M` | Shared EOP features with wide `1600×600` C++ Qt UI on RK3576 | ExoPilot 02M owners |

All three EOP branches share one runtime tree; `common/build_profile.py` selects the UI backend, default SoC, and display size. See [docs/eop/SHARED_PIPELINE.md](docs/eop/SHARED_PIPELINE.md).

---

## 🧰 How to Install

```bash
git clone -b dev/02M https://github.com/exo-elec/openpilot.git
```

Install the ExoPilot RK3576 BSP on real 02M hardware first (`sudo ~/pilot/exopilot/scripts/install/setup_rk3576.sh && sudo reboot`).

---

## 📋 Credits & Proven References

- **[commaai/openpilot](https://github.com/commaai/openpilot)**: openpilot v0.10.0 foundation (MIT)
- **[DragonPilot](https://github.com/dragonpilot-community/dragonpilot)**: ROAD edge / UX concepts
- **[sunnypilot](https://github.com/sunnypilot/sunnypilot)**: SCC-V vision curve control, MADS/DLP lateral patterns, blinker-pause, frame conventions
- **[FrogPilot](https://github.com/FrogAi/FrogPilot)**: CEM/DLON dynamic profiles, speed-limit offsets & confirmation, adaptive following gap, lead departure notice
- **[CarrotPilot](https://github.com/sunnyhaibin/carrotpilot)**: virtual stop-line lead MPC pattern for traffic-light stopping
- **[pfeiferj/openpilot-mapd](https://github.com/pfeiferj/openpilot-mapd)**: offline OSM map data daemon (`third_party/mapd/`)

---

## ⚖️ Safety and Legal

- **ExoPilot** is a modified version of **openpilot v0.10.0** by comma.ai (MIT license, see [LICENSE](LICENSE)). It is not made, endorsed, or supported by comma.ai.
- **There is no camera-based driver monitoring on NGP10/EOP10/01M/02M.** SAM (`driveractivityd`) only monitors steering/pedal input; always watch the road and keep hands ready to take over.
- **ALPHA RESEARCH SOFTWARE — NOT ROAD-CERTIFIED. NO WARRANTY EXPRESSED OR IMPLIED.**
