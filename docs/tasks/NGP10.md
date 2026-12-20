# dev/NGP10 tasks

Purpose: test firmware jig on the comma 3 (2160x1080). **No BLE, no PLP/NavPilot link,
no Tinygrad YOLO/`monod`, no `gridd`/`pathd`/rule-based pipeline, and no stereo/side-camera
ADAS (`AEB`, `TLSC`, `RCSC`, `SQSC`, `BSD`, `LHLC`) here** — those start on `dev/EOP10`
where stereo camera, RKNN NPU, rear blind-spot cameras, BLE, and SocketCAN hardware exist.
The accelerator for big driving models is the **Chestnut eGPU over USB-C** (`DEV='USB+AMD:LLVM'`).
Comma-3 driving add-ons (`VTSC`, `MTSC`, `MSLC`, `NSLC`, `BRSC`, `DDSC`, `DLON`, `DLAT`,
`ALCC`, `TJA`, `SOC`, `RED`, `CAT`, `DriveMode`, `SAM/driveractivityd`) live here and are
inherited cleanly by `EOP10 -> 01M -> 02M`.
comma 3 hardware limits apply: keep additions inert or cheap when Chestnut is absent.
Rules for every branch: `docs/BRANCH_PURPOSES.md`. Work here directly, then rebase
`EOP10 -> 01M -> 02M` onto it.

| # | Task | Status | Notes |
|---|---|---|---|
| 1 | Light colour-only theme (`selfdrive/ui/qt/palette.h`) | done | Stock sizes kept; matches NavPilot `CockpitColors.light`; not rendered on a comma 3 |
| 2 | Direct upstream Chestnut eGPU support (USB-C) for the driving model on NGP10 | done (host + MetaDrive verified) | `common/hardware/usb.py`, `system/hardware/chestnut/{flash.py,firmware_wrapped.bin,monitoring.py,status.py}`, wired into `cereal/log.capnp` (`DeviceState @50/@51`, `Event @155/@156`), `cereal/services.py`, `common/params_keys.h`, `modeld.py` (`ModelState(chestnut=True)` + `ChestnutGpuState`), `selfdrived.py` (upstream `big_model_*` gate; `model_hook.py` removed 2026-12-16, see task 7), `hardwared.py` (`ChestnutStatus`). Scrutinized: ignores PC/ADB USB host cables (`not usb_host_connected()`), never passes QCOM OpenCL pointers to AMD (`TICI and not self.chestnut`), uses upstream SMU table transfer. Hardware bench on comma 3 + Chestnut pending |
| 3 | Retire phone-hosted `bigmodel/` and remove `exopilot/system/plp/` (`cable.py`, `plpd.py`, etc.) from NGP10 | done | Retired all 31 `bigmodel/` modules + 26 tests + removed `exopilot/system/plp/` + `bigmodeld`/`plpd` from `process_config.py`; `exopilot/tools/lineage.py --parent dev/NGP10 --child dev/EOP10` now has 0 violations |
| 4 | Longitudinal / lateral / panda firmware work | owner-driven | Closed-loop + MetaDrive 3D verified (`test_ngp10_closed_loop.py`, `test_chestnut.py`) |
| 5 | Clean up retired BigModel param migration, dead fixtures, GitHub CI workflows, and footprint budget | done | Removed dead `ngp_bigmodel_*` migration keys, `policy_queues_openpilot.json`, `.github/workflows/`; `test_param_migration.py` + `test_upstream_footprint.py` PASS |
| 6 | Move `monod` (no Tinygrad YOLO), `gridd`, `pathd`, rule-based DPP pipeline, and `RCSCEnabled` (needs `surfaced`/`segd`) off Comma 3 to `dev/EOP10`; keep `AEB` on `dev/EOP10` (requires stereo camera verification) | done (host + MetaDrive 3D verified) | Removed Tinygrad YOLO compile rule, `monod`/`gridd`/`pathd` daemons, rule-channel/DPP/cut-in modules, and `TLSCEnabled`/`RCSCEnabled` UI toggles from NGP10 while keeping all Comma-3 add-ons (`VTSC`, `MTSC`, `MSLC`, `NSLC`, `BRSC`, `DDSC`, `DLON`, `DLAT`, `ALCC`, `TJA`, `SOC`, `RED`, `CAT`, `DriveMode`, `SAM`); all 53 moved modules/tools/tests live on `dev/EOP10` with RKNN. Verified: `364/364` unit + `4/4` MetaDrive 3D + `features_panel.o` (`-Werror`) + `test_upstream_footprint.py` + `test_param_migration.py` + `test_boundaries.py` PASS |
| 7 | openpilot 1.0 driving model (2026-12-16): Scarab on the comma 3 (tinygrad), Springbok on the Chestnut eGPU, code as upstream v1.0 | done (host-tested; not run on a comma 3 or Chestnut) | One network with recurrent state replaces the vision/policy pair. `modeld.py` is upstream v1.0's (state on the device, one packed upload, tinygrad warp of the raw NV12 frames, inline Chestnut load and fallback, `ChestnutGpuState`); `selfdrive/modeld/helpers.py` as upstream; `selfdrived.py` upstream's inline `big_model_*` gate; `SConscript` builds `driving_tinygrad.pkl` and both `driving_warp_*` (CPU:CLANG on a PC without libLLVM); `fetch_big_model.py` installs Springbok and its warps (sha-checked against upstream's LFS). Removed as superseded: `system/hardware/chestnut/model_hook.py` (ChestnutModelHook/ChestnutGate/fallback wrapper), the OpenCL warp (`models/commonmodel*`, `transforms/`), `exopilot/selfdrive/modeld/tinygrad_model.py`, `get_model_metadata.py`, `runners/tinygrad_helpers.py`. `tinygrad_repo` -> upstream v1.0 pin `9ae5c0bd3d`, `drivingModelData.big @8`. Planner: upstream 1.0 `AccelBoost` + `CurveSpeed` on DLON's model path only; DLON/DLAT and every add-on unchanged. Verified: `test_modeld_v1.py` (ModelState vs ONNX Runtime with an independent numpy warp, 4 stateful frames). Bench: QCOM compile + frame time on the comma 3; Springbok on the Chestnut |
| 8 | History rewritten from v0.10.0 into purpose commits, no git LFS (2026-12-16) | done | 288 commits became 13, one per purpose (repo, cereal/params, monitoring, Chestnut, modeld, navigation, longitudinal, lateral, locationd add-ons, selfdrived/manager, UI, tests, docs), the same final tree. `.gitattributes` keeps only `* text=auto`; upstream's 139 LFS files (icons, fonts, sounds, acados/Qt binaries, `driving_supercombo.onnx`) are stored as their real bytes. Springbok (`big_driving_tinygrad.pkl`, 765 MB) stays a sha-checked download (`fetch_big_model.py`): GitHub refuses files over 100 MB. Dropped as dead: the empty `exopilot/selfdrive/modeld/` package. Old tip kept as `backup/NGP10-pre-restory-20261216` (e3cf0a884) |

## Handoff (2026-12-13)

- **Done (host + MetaDrive 3D only, not run on a physical comma 3):**
  - Strictly comma-3-capable driving stack (`VTSC`, `MTSC`, `MSLC`, `NSLC`, `BRSC`, `DDSC`, `DLON`, `DLAT`, `ALCC`, `TJA`, `SOC`, `RED`, `CAT`, `BlinkerPause`, `GreenLight`, `LeadDeparture`, `DriveMode`, `TurnDesire`, `LCLeadHandoff`, `RoadEdge`, `SAM`/`driveractivityd`, `mapd`, `tripd`, `locationd`) + Chestnut eGPU + light colour palette (`palette.h`).
  - Zero Tinygrad YOLO, zero `monod`/`gridd`/`pathd`/DPP, zero BLE/PLP, zero `.github/workflows/`.
- **Next (requires physical comma 3 / 3X + Chestnut hardware):**
  1. Bench-test Chestnut eGPU attach/detach and selfdrived's big-model gate on physical comma 3 over USB-C (verifying PC/ADB USB cable is ignored).
  2. Road-test Comma-3 driving add-ons (`VTSC`, `MTSC`, `MSLC`, `BRSC`, `DLON`, `DLAT`, `ALCC`, `TJA`, `SOC`, `RED`, `CAT`, `SAM/DDSC`) on target vehicle; any driving-control fixes land here first and rebase down `NGP10 -> EOP10 -> 01M -> 02M`.

Moved off this branch (2026-12-13): all PLP modules, `device.setting_set` / `device.setting_changed`,
`controls.json`, `RCSCEnabled`/`TLSCEnabled` toggles, `AEB` (stereo-camera verified on EOP10), and the
entire `monod` (RKNN) → `gridd` → `pathd` / DPP rule-based pipeline live on `dev/EOP10` (`docs/tasks/EOP10.md`).

Not here: BLE, PLP link to NavPilot, Rockchip, layout, OBD2 dongle, `monod`/Tinygrad YOLO, `gridd`, `pathd`/DPP, `AEB`, `TLSC`, `RCSC`, `SQSC`, `BSD`, `LHLC`, `AdaptD`, `SafetyManager` (EOP10), UX/UI (01M, 02M).

## Handoff (2026-12-20): BYD Atto 3 on the comma 3 clone

- `opendbc_repo` now points at `exo-elec/opendbc` `b68a9485` (branch `claude/ngp10-byd-4b203ff`): the opendbc
  NGP10 already used (`4b203ff`) plus the BYD Atto 3 port from `dev/EDP10`'s vendored opendbc. Panda stays at
  `3dc2138`, which still builds the comma 3's STM32F4 `dos` firmware; every panda new enough for exo-elec
  master dropped F4 (`1ce986f`, 2025-08-26).
- **Control-path changes to test on the car:** the BYD panda safety mode (`byd.h`) allows steering only while
  `controls_allowed`; DragonPilot's ALKA path from EDP10 is removed. BYD steers by angle (openpilot's
  LatControlAngle), safety model `byd @35`, `SAFETY_BYD 35U`. Startup firmware query +0.1 s.
- Host checks: opendbc BYD tests 37 passed; opendbc safety/car/can suites pass (misra not run); NGP10's 84
  opendbc imports resolve as before; panda `3dc2138` builds `panda.bin` and `panda_h7.bin`.
- Bench: flash the clone's panda (pandad does it on signature change), fingerprint the Atto 3, check the
  steering-angle limits and that steering stops when openpilot disengages.
- Driver monitoring (checked 2026-12-20): no driver camera; `driveractivityd` drives `driverMonitoringState`.
  Open for the owner: no countdown under 11 m/s; no lockout after repeated final warnings.
