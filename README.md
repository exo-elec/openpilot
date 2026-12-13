<div align="center" style="text-align: center;">

<h1>EDP10 🐉</h1>

<p>
  <b>Stable DragonPilot 0.10.0 car-protocol verification baseline for comma 3 — untouched DragonPilot core with ONLY our <code>opendbc</code> car ports, DBCs, and Panda safety modes (BYD Atto 3 & Chery / Omoda / iCaur / JAECOO).</b>
</p>

<h3>
  <a href="#why-edp10-exists">Purpose</a>
  <span> · </span>
  <a href="#car-protocol-ports">Car Ports</a>
  <span> · </span>
  <a href="#-verification">Verification</a>
  <span> · </span>
  <a href="#-branches">Branches</a>
  <span> · </span>
  <a href="#-how-to-install">Install</a>
  <span> · </span>
  <a href="docs/SAFETY.md">Safety</a>
</h3>

[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)
[![Branch](https://img.shields.io/badge/Branch-dev%2FEDP10-blue)](https://github.com/exo-elec/openpilot/tree/dev/EDP10)
[![Scope](https://img.shields.io/badge/Scope-opendbc%20%2B%20Panda%20Car%20Protocol%20Only-0a7ea4)](docs/BRANCH_PURPOSES.md)
[![Baseline](https://img.shields.io/badge/Baseline-DragonPilot%200.10.0%20%28Untouched%29-brightgreen)](docs/tasks/EDP10.md)
[![Latest commit](https://img.shields.io/github/last-commit/exo-elec/openpilot/dev%2FEDP10?label=Latest%20commit)](https://github.com/exo-elec/openpilot/commits/dev/EDP10)

</div>

---

<a id="why-edp10-exists"></a>

## Why EDP10 Exists

**`dev/EDP10` is strictly a clean, stable baseline for verifying each car protocol we port into `opendbc` + Panda safety.**

- **Base:** untouched **DragonPilot 0.10.0** (`549577a29d`) on **original comma 3** (`2160×1080`).
- **Code diff vs DragonPilot 0.10.0:** **ONLY `opendbc_repo/` + `panda/board/drivers/can_common.h`** (32 files, `+3,401/-1`).
- **Zero changes** to `selfdrive/`, `system/`, `common/`, `cereal/`, `third_party/`, UI, or custom ADAS add-ons — so any behavior seen on a car isolates the **CAN protocol, DBC, and Panda safety** with zero extra moving parts.
- All ExoPilot driving add-ons (`DLON`/`DLAT`/`ALCC`/`VTSC`/`MTSC`/`MSLC`/`BRSC`/`SAM`/`Chestnut`) live on **`dev/NGP10`**, all Rockchip RKNN/stereo/AEB/DPP/BLE PLP v5 features start on **`dev/EOP10`**, and all redesigned light UX/UI lives on **`dev/01M`** and **`dev/02M`**.

```mermaid
flowchart LR
  DP["DragonPilot 0.10.0 (untouched)"] --> EDP["EDP10 · comma 3 (opendbc + Panda car protocol verification ONLY)"]
  OP["openpilot v0.10.0"] --> NGP["NGP10 · comma 3/3X (Chestnut eGPU + Comma-3 ADAS add-ons)"]
  EDP -. "verified opendbc / Panda car ports" .-> NGP
  NGP --> EOP["EOP10 · RK3588/RK3576 (RKNN/Stereo/AEB/DPP + BLE PLP v5)"]
  EOP --> M1["01M · RK3588 1024×600 (Light Ambidextrous UX/UI only)"]
  M1 --> M2["02M · RK3576 1600×600 (Wide Light Ambidextrous UX/UI only)"]
```

---

## Using EDP10 for Car Protocol Testing

1. **Device:** original **comma 3** (Snapdragon 845).
2. **Software:** `dev/EDP10` (standalone history; never rebased into `NGP10 → EOP10 → 01M → 02M`).
3. **Vehicle:** BYD Atto 3 or Chery / Omoda 5 / iCaur 03 / JAECOO J7 / Tiggo 8 Pro (or the next vehicle protocol being ported into `opendbc_repo/`).
4. **Safety default:** Factory longitudinal & AEB remain active by default; openpilot lateral/Panda safety checks must pass host `libsafety` tests before any vehicle bench or road test. Read [docs/SAFETY.md](docs/SAFETY.md).

---

<a id="car-protocol-ports"></a>

## Car Protocol Ports (`opendbc_repo/` + `panda/`)

**Reviewed:** 2026-12-13 · **Branch rules:** [`docs/BRANCH_PURPOSES.md`](docs/BRANCH_PURPOSES.md) · **Tasks:** [`docs/tasks/EDP10.md`](docs/tasks/EDP10.md) · **Port audit:** [`docs/upstream-audit/BYD_CHERY_JAECOO_PORT.md`](docs/upstream-audit/BYD_CHERY_JAECOO_PORT.md)

| Platform / Family | DBC & `opendbc` Port | Panda Safety (`C`) | Verification Scope |
|---|---|---|---|
| **BYD Atto 3** | `opendbc/dbc/byd_atto3.dbc`, `opendbc/car/byd/{carstate,carcontroller,bydcan,interface,fingerprints,values}.py` | `opendbc/safety/modes/byd.h` (`SafetyModel.byd`): lateral-active, 8-pt speed-zone backstop LUT, `controls_allowed`-gated forwarding, disengaged angle tracking, `0x11F`+`0x242` ignition guard + `panda/board/drivers/can_common.h` | `opendbc/car/byd/tests/test_byd.py` + `opendbc/safety/tests/test_byd.py` (`libsafety.so`) |
| **Chery / Omoda 5 / iCaur 03 / JAECOO J7 / Tiggo 8 Pro** | `opendbc/dbc/chery_general_pt.dbc`, `opendbc/car/chery/{carstate,carcontroller,cherycan,interface,fingerprints,values}.py` | `opendbc/safety/modes/chery.h`: CRC-8 & `PCM_BUTTONS` checksums, per-20 ms angle-rate limits, platform brake RX checks, `0.832` `wheelSpeedFactor`, iCaur standstill fix, `TorqueSpoof`, clamped inactive `LANE_KEEP` | `opendbc/car/chery/tests/test_chery.py` + `opendbc/safety/tests/test_chery.py` (`libsafety.so`) |

### Strict Scope Boundary (`EDP10` vs `NGP10 → EOP10 → 01M → 02M`)

| Capability | DragonPilot 0.10.0 | **EDP10 (this branch)** | NGP10 | EOP10 | 01M / 02M |
|---|---|---|---|---|---|
| Core driving stack (`selfdrive/`) | Stock DP 0.10.0 | **Untouched DP 0.10.0** | Adaptive `DLON`/`DLAT`/`ALCC`/`SAM` + Comma-3 add-ons | Carried + RKNN/stereo/AEB/DPP | Carried byte-identical |
| Custom `opendbc` + Panda car ports | Upstream | **✅ BYD Atto 3 & Chery/Omoda/iCaur/JAECOO (primary verification jig)** | Pinned OpenDBC | `socketd` + Tesla DBC + BrownPanda | Carried |
| Speed/lateral ADAS add-ons (`VTSC`/`MTSC`/`MSLC`/`mapd`/`BRSC`/`TJA`/`CAT`/`BlinkerPause`) | ❌ | **❌ Deliberately absent (keep baseline clean)** | ✅ Proven on comma 3 | Carried + `TLSC`/`RCSC`/`SQSC`/`AEB`/`BSD`/`LHLC` | Carried byte-identical |
| Chestnut eGPU | ❌ | ❌ | ✅ `USB+AMD:LLVM` | ❌ (RKNN NPU) | ❌ (RKNN NPU) |
| BLE-only PLP v5 (`NavPilot` / `CornerPilot` / `OBD2`) | ❌ | ❌ | ❌ | ✅ `PlpSession` / `plp_gatt` | Carried byte-identical |
| Redesigned Light Ambidextrous UX/UI | ❌ | ❌ (stock DP Qt) | Light `palette.h` only | Stock `1024×600` light | ✅ `1024×600` (`01M`) / `1600×600` (`02M`) |

---

<a id="-verification"></a>

## 🧪 Verification (2026-12-13)

- **Code hygiene vs DragonPilot 0.10.0 (`549577a29d`)**: only `opendbc_repo/` + `panda/board/drivers/can_common.h` (`32` code files) plus branch/protocol docs (`0` changes to `selfdrive/`, `system/`, `third_party/`, UI; `0` `.github/workflows/`).
- **C `libsafety.so` & BYD / Chery Protocol Suite**:
  ```bash
  cd opendbc_repo
  PYTHONPATH=$(pwd) scons -j8
  PYTHONPATH=$(pwd) pytest -q \
    opendbc/car/byd/tests/test_byd.py \
    opendbc/car/chery/tests/test_chery.py \
    opendbc/safety/tests/test_byd.py \
    opendbc/safety/tests/test_chery.py
  ```
  - **Result**: `libsafety.so` compiled cleanly with `-Wall -Wextra -Werror`; **`101 passed, 4 skipped, 0 failed`** (`1.96 s`).

---

## 🔧 Branches

| Branch | Install | Description | Recommended For |
|---|---|---|---|
| `dev/EDP10` **(this branch)** | `git clone -b dev/EDP10` | Untouched DragonPilot 0.10.0 + `opendbc`/Panda car protocol ports ONLY (BYD Atto 3 & Chery/Omoda/iCaur/JAECOO) | Stable car-protocol & Panda safety verification on comma 3 |
| `dev/NGP10` | `git clone -b dev/NGP10` | Comma 3 / 3X Chestnut eGPU + Comma-3 ADAS add-ons (`DLON`/`DLAT`/`ALCC`/`SAM`/`VTSC`/`MTSC`/`MSLC`/`BRSC`) | comma 3 / 3X ExoPilot users |
| `dev/EOP10` | `git clone -b dev/EOP10` | Rockchip RK3588/RK3576 ADAS base (RKNN `monod`, stereo `AEB`/`gridd`/`pathd`/DPP, `TLSC`/`RCSC`/`SQSC`/`BSD`, BLE PLP v5, stock `1024×600` light UI) | ExoPilot platform & ADAS developers |
| `dev/01M` | `git clone -b dev/01M` | **UX/UI-only** ambidextrous Android-style `1024×600` light Qt UI on RK3588 (100% EOP10 ADAS byte-identical) | ExoPilot 01M (`7"`) owners |
| `dev/02M` | `git clone -b dev/02M` | **UX/UI-only** wide ambidextrous `1600×600` light Qt UI (`1080+520 px` dock) on RK3576 (100% EOP10 ADAS byte-identical) | ExoPilot 02M (`9.1"`) owners |

---

## 🧰 How to Install

All vendor trees (`opendbc_repo/`, `panda/`, `msgq_repo/`, `rednose_repo/`, `tinygrad_repo/`) are vendored inline on this branch:

```bash
git clone -b dev/EDP10 https://github.com/exo-elec/openpilot.git
```

Protocol evidence & HIL checklists: [`BYD_CHERY_JAECOO_PORT.md`](docs/upstream-audit/BYD_CHERY_JAECOO_PORT.md) · [`BYD_ATTO3_COMMA3_PORT_PLAN.md`](exopilot/docs/BYD_ATTO3_COMMA3_PORT_PLAN.md) · [`BYD_ATTO3_HIL_CHECKLIST.md`](exopilot/docs/BYD_ATTO3_HIL_CHECKLIST.md) · [`MANUAL_CAPTURE_VALIDATION.md`](exopilot/docs/MANUAL_CAPTURE_VALIDATION.md)

---

## 🐞 Bug Reports / Feature Requests

Open an issue on **[GitHub](https://github.com/exo-elec/openpilot/issues)** with branch, device, vehicle, CAN capture/log, and reproduction steps.

---

## 📋 Credits & Proven References

- **[commaai/openpilot](https://github.com/commaai/openpilot)**: baseline openpilot v0.10.0 & `opendbc` / `panda` safety framework (MIT)
- **[dragonpilot / Rick Lan](https://github.com/dragonpilot-community/dragonpilot)**: untouched DragonPilot 0.10.0 baseline (`549577a29d`)
- **[FrogPilot](https://github.com/FrogAi/FrogPilot)**: README feature-table layout style
- **[CarrotPilot](https://github.com/sunnyhaibin/carrotpilot)**: community BYD Atto 3 CAN/HUD protocol reference cross-checked against hardware captures

---

## ⚖️ Safety & Legal

- **EDP10** is a car-protocol verification branch built on **DragonPilot 0.10.0 / openpilot v0.10.0** under the MIT license (see [LICENSE](LICENSE)). Not affiliated with or endorsed by comma.ai.
- See [docs/SAFETY.md](docs/SAFETY.md). **ALPHA RESEARCH SOFTWARE — NOT ROAD-CERTIFIED. NO WARRANTY EXPRESSED OR IMPLIED.**
