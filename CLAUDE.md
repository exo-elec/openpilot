@AGENTS.md

# CLAUDE.md

## How to work (owner, 2026-12-29)
The five rules are in `AGENTS.md` (imported above): size tiers, Tee's plan approval only for code
that moves the car, a read-only reviewer that never weakens tests, stop after 3 failed fix rounds,
and a handoff at about 60% context.
Skills run without being asked (map in `AGENTS.md` "Skills"); UI work follows its "UX notes".

Guidance for Claude Code when working on this openpilot fork.

## Before you claim or resume work

**Branch policy:** Work on a local working branch only; do not push new remote branches. Commit, fetch, merge the latest `dev/<branch>` in, test, push into `dev/<branch>` and merge forward (owner, 2026-12-20; details under "Working with other agents" below). If work overlaps, coordinate ownership or move to a non-overlapping task.

Fetch remote tips, then read `docs/tasks/WORKING.md` on the target branch and the [cross-agent handoff checklist](docs/tasks/EOP10.md#cross-agent-handoff-when-a-run-pauses). Publish the affected files and independent next tasks before editing. Do not duplicate work that is paused and still local to another agent.

## Project Overview

**ExoPilot (EOP)** — Advanced ADAS for Rockchip RK3588.

- **Codebase**: OpenPilot fork + EOP-specific daemons, controllers, UI
- **Platform**: Shared runtime adapters for RK3588 and RK3576. Build defaults
  live in `common/build_profile.py`: every branch builds the native C++/Qt UI;
  EOP10 and 01M target RK3588 at 1024×600, 02M targets RK3576 at 1600×600.
  Board pin maps, camera paths and bring-up data remain board-specific HAL
  data. See `docs/eop/SHARED_PIPELINE.md`.
- **Suffix = RAM**: L=4GB / M=8GB / H=16GB
- **Camera-tier card is standard on 01M and 02M** (2026-09-27): a Hailo-8 or a
  DX-M1M, detected at runtime, chosen on price. It runs semantic segmentation
  for every camera; object detection (YOLOv8) and the driving model stay on
  RKNN — see New Features below
- **Status**: In development — dev PC testing phase (not hardware-deployed)
- **Qt5 UX/UI Skills**:
  - `.claude/skills/qt5-automotive-ui/SKILL.md` — Qt 5.15 C++ Widgets/QPainter/QSS automotive HMI design & gradual migration rules (`exopilot/docs/UXUI_MIGRATION_LINEAGE.md`).
  - `.claude/skills/qt5-cpp-review/SKILL.md` — Deterministic Qt5 C++ & QSS linter (`python3 .claude/skills/qt5-cpp-review/references/lint-scripts/qt5_ui_lint.py`) + manual review checklist.
  - `.claude/skills/scrutinize/SKILL.md` — Outsider end-to-end verification before commits.

## Branch purpose

This branch is `dev/EOP10`: **where our hardware starts (Rockchip RK3588, 1024x600),
where RKNN/stereo perception + rule-based ADAS (`monod`, `gridd`, `surfaced`, `pathd`, DPP,
`AEB`, `TLSC`, `RCSC`, `SQSC`, `BSD`, `LHLC`, `AdaptD`, `SafetyManager`, no Tinygrad YOLO)
start, and where BLE and BLE-only PLP v5 start**, with the **stock openpilot layout** and light
colours only (`selfdrive/ui/qt/palette.h`). RKNN `monod` (`exopilot/selfdrive/monod/rknn.py`
+ pure ranging/light helpers in `monod.py`), stereo/`gridd`/`surfaced`, `pathd` (`SharedPathdHost`,
`CutInSpeed`, `DPP`, `RuleChannelConsumer`, `TLSC`), `AEB` (stereo-camera verified here, never
mono-only on Comma 3), BLE devices (`CornerPilot`; OBD-II moved to NavPilot 2026-12-28),
and BLE PLP v5 companion control (`plp_gatt.py`, `plp_session.py`, `exopilot/system/plp/`,
`system/bluetoothd/device_controls.py`, `accessory_status.py`) start here; `dev/NGP10` is the
comma 3 Chestnut eGPU + Comma-3 add-ons jig with no BLE, no PLP, no `monod`/`gridd`/`pathd`,
and no stereo/side-camera ADAS, and `dev/01M` / `dev/02M` are UX/UI only. openpilot is the
product; NavPilot and CornerPilot are accessories, all connected to openpilot (an ELM327
OBD2 dongle pairs with NavPilot, which reads and decodes it). Read
`docs/BRANCH_PURPOSES.md` for every branch's purpose and limits, and work on the
lineage branches directly.

## Working with other agents (owner, 2026-12-20)

Git workflow, in every exo-elec repo (owner typed "All repos merge forward", 2026-12-20):
- **Working branches are local only.** Do not push new remote branches. Commit on your local working branch,
  `git fetch origin` (no prune; nothing is deleted), merge the latest target branch (`dev/<branch>` here, `master` in most other repos)
  into it, test, then push the result into that branch (fast-forward or merge commit) and merge it forward
  (`NGP10 -> EOP10 -> 01M -> 02M` here). Never rebase, rewrite, force-push or delete a shared branch.
- Fetch before you start, before you resume after a pause and again before you push: other agents work in
  parallel. Claim your slice in `docs/tasks/WORKING.md` and push the claim before editing code, with
  `touching:` (files), `safe-parallel:`, `next:` and a state (`active`, `paused`, `review`, `landed`).
  If a quota pause stops you mid-edit, mark the slice `paused / local-only`; others pick independent work.
- If two agents change the same behaviour, keep one coherent implementation and review the other's.
  Agents review each other's code; the owner tests on hardware.
- End each session with a handoff in `docs/tasks/<branch>.md`, and record every owner decision in
  `docs/BRANCH_PURPOSES.md` ("Owner decisions") and here, so the owner does not repeat it.
- **Everything written into the repo is English** (docs, notes, handoffs, `WORKING.md`, commit messages, code
  comments), though the owner talks with agents in Thai.
- Base first: prove hardware-independent work on `NGP10` (comma 3 clone, no driver camera), then carry it up.

NavPilot architecture (owner, voice call relayed by the main channel, 2026-12-20):
- NavPilot uses its own hardware GPS; no Google or phone location services.
- NavPilot is the brain: it plans and commands openpilot. openpilot is the actuator on the real road and
  reports the real world back to NavPilot. The direction is toward an HD map.
- NavPilot does all navigation as an Android app on the T-Box (offline Thailand map, routing, search, guidance,
  about 1 GB inside the APK). openpilot only receives the route ahead; nothing new is installed on openpilot.
- Scope (2026-12-28): openpilot = driving, plus at most odometer/trip totals. Trip planning, SOC, range, charging
  planning and all OBD-II features (including reading a BLE ELM327) live in NavPilot. Existing openpilot code for
  them is marked as moving, not deleted: `docs/eop/NAVPILOT_SCOPE.md`.
- Workflow files: `AGENTS.md`, `.claude/` (git guard hook, reviewer agent, handoff/merge-forward/peer-review/
  safety-gate skills), `scripts/verify.sh`, `docs/DECISIONS.md`, `docs/handoff/`.

## Prerequisites (on real hardware)

ExoPilot BSP must be installed first before openpilot:
```bash
sudo ~/pilot/exopilot/scripts/install/setup_rk3588.sh && sudo reboot   # ExoPilot 01L/01M
```
The 02M equivalent (`setup_rk3576.sh`) belongs with `dev/02M`.

---

## Code Quality Standards

### When Reviewing/Fixing Code

1. **Feature/quality impact only** — Fix runtime bugs, not cosmetic issues
   - ✅ Missing imports, AttributeErrors, capnp API misuse, SQL constraint violations
   - ❌ Typos in comments, style reformatting, unused imports

2. **Capnp field assignment patterns**
   - `List(Struct)`: Use `init('field', count)` + `[i].attr = val` — never `.add()` or direct assignment
   - `List(primitive)`: Direct Python list assignment OK
   - See `selfdrive/controls/lib/*.py` for examples

3. **Daemon initialization** — All attributes used in `get_state()` must be initialized in `__init__`, not just in `update()` code paths

4. **Testing** — Code is at dev PC stage; hardware bugs lower priority than Python runtime crashes
   - Run `./test.sh` before pushing; it checks lint, shebangs, and the RK3588/Rockchip host-side pytest suites.
   - For the full upstream lint gate, run `./test.sh --full`.
   - There are no GitHub Actions workflows (`.github/workflows/` removed across all Pilot repos); `./test.sh` is the local gate.
   - Install pre-commit hooks: `uv pip install pre-commit && pre-commit install`

### Frame conventions (R5, 2026-09-28) -- match sunnypilot / comma upstream

Checked against current `commaai/openpilot` and `sunnypilot/sunnypilot`
`master` (both `openpilot/...` monorepo layout); they agree:

- **modelV2** (leads, laneLines, roadEdges, position) and anything built on
  it (planned paths, lateral offsets added to a path): calibrated frame,
  [Forward, **Right**, Down] (`common/transformations/README.md`).
- **Every `yRel`** (`RadarData` points, `radarState` leads, `stereoObjects`,
  side/rear detections, radar_zones objects, gridd grids): car frame,
  **left positive** (`log.capnp` `LeadData.yRel`).
- **Flip once, where one feeds the other**, as `radard.py` does:
  `yRel = -lead.y[0]`. Never flip a value twice, never compare across frames.
- **Curvature is positive to the RIGHT** in openpilot (`modelV2.action.desiredCurvature`,
  `controlsState.curvature`: controlsd uses `-VM.calc_curvature(angle)`). EOP's rule channel (`RuleCmd`,
  `pathAdjust.ruleCurvature`) is left positive: `rule_channel.py` converts at the boundary (fixed 2026-12-20, it
  used to steer the wrong way under DPP lateral authority).

EOP code that broke this, fixed 2026-09-28: `desire_helper._evaluate_gap`
and `lc_lead_handoff._pick_adjacent_lead` (model lead y read as left),
`aeb._collect_objects` (negated an already-left `yRel`), gridd
`_fuse_modeld_detections` stereo check (`X + y`), pathd `lat_nudge` (y-left
offset added to a y-right path), SOC (read `yRel` as right),
`path_corridor_fusion` (y-left fallback/validation on y-right model edges).

### Build & Platform

- **SConstruct**: RK3588 maps to `aarch64`
- **launch_openpilot.sh**: Detects RK3588/RK3576 and prepares the selected UI backend
- **Architecture decisions**: Prefer minimal overlays—revert to upstream, then re-apply only EOP additions

## Key Files

| File | Purpose |
|------|---------|
| `docs/eop/` | Feature documentation |
| `exopilot/docs/PLP_V5_SPEC.md` | Authoritative BLE-only PLP v5 protocol specification (replaces retired NCP v4.1) |
| `docs/upstream-audit/DELTA_AUDIT.md` | Audit trail + revert plan |
| `docs/BRANCH_PURPOSES.md` | Authoritative 5-branch rules and lineage limits |
| `docs/tasks/EOP10.md` | Branch task tracker |
| `test.sh` | Local dev gate before pushing |
| `.pre-commit-config.yaml` | Pre-commit hooks |
| `cereal/{log,custom}.capnp` | Message definitions |
| `common/core_config.py` | CPU affinity mapping |
| `system/bluetoothd/plp_gatt.py` | BLE GATT server (PLP v5 over BLE, NavPilot companion link) |
| `system/bluetoothd/device_controls.py` | Authoritative `device.setting_set` / `setting_changed` ↔ typed `Params` bridge |
| `system/bluetoothd/accessory_status.py` | Unified CornerPilot/NavPilot status (`AccessoryStatus` param) |
| `selfdrive/adaptd/adaptd.py` | Adaptive driving daemon (renamed from elm327d) |

## Branch model

All three branches inherit the same runtime tree. Variant changes belong in
`common/build_profile.py`, not copied controllers, managers or board checks:

```
dev/NGP10 → dev/EOP10 → dev/01M → dev/02M
comma 3 baseline → cpp / RK3588 / 1024×600 → cpp / RK3588 / 1024×600 → cpp / RK3576 / 1600×600
```

Both independent board adapters are always present and inherit from
`RockchipHardware`; neither subclasses the other. Native Qt sources remain
shared across `EOP10` (stock layout), `01M` (ambidextrous Android-style `1024×600`),
and `02M` (wide `1600×600` bar).

Write shared code on NGP10 first, EOP-hardware code on EOP10, then merge NGP10
forward into EOP10, EOP10 into 01M and 01M into 02M (owner, 2026-12-20: never rebase
or force-push a `dev/*` branch; keep lineage). `exopilot/tools/lineage.py` (run
by `./test.sh`) fails if a shared NGP10 file is edited on an upper branch.
Keep board measurements and vendor bring-up data in the matching HAL modules.
Do not resolve a merge by discarding backend fixes or deleting another
board's independent adapter. See SHARED_PIPELINE.md for tests and limitations.

## Daemon Naming

| Old name | New name | Note |
|----------|----------|------|
| `elm327d` | `adaptd` | Renamed 2026-05-30 — never implemented ELM327; is a driving policy daemon |
| `radar3d.py` (camera+radar fusion) | `radard.py` | Renamed 2026-08-16 — matches upstream openpilot's name. `radar3d.py` (now `system/radar3d/`, the sensor-producer layer like `ubloxd`) is the long-range UART radar *producer* daemon, not the fusion daemon; see New Features below |

## New Features

**RKNN detects, the card segments (2026-09-27):**
- **RKNN runs YOLOv8 object detection for every camera** — road (monod, 20 Hz),
  02M telephoto (monod), side left and right (sided), rear (reard), all at
  the 20 Hz foundation rate — nothing is rate-reduced — through `selfdrive/sided/yolo_detector.py`.
  Side/rear/tele use NPU core 1, freed when segmentation left RKNN; road uses
  the last core. RKNN is on the die, so what BSD, RCTA and the front object
  list are built from cannot disappear with a card. RKNNLite's `core_mask` is
  a bit mask: pass `1 << core`, never the index (01M monod passed 2 = core 1).
- **The camera-tier card (Hailo-8 or DX-M1M, standard on 01M and 02M, chosen
  on price) runs drivable-area segmentation for every camera**:
  TwinLiteNet+ Large 384x640 (BDD100K drivable area + lane lines, MIT,
  1.94 M params — one context on a Hailo-8), the same network compiled from
  one ONNX for both cards by `tools/card_drivable_model.py` (export → calib
  → `compile-hailo` with Hailo's DFC / `compile-dx` with DeepX's DX-COM;
  both compilers need vendor logins, x86-64). Neither vendor zoo ships it.
  The export folds the two heads into one `[drivable, lane]` score output
  and scales 0-255 input itself, so no compiler can reorder outputs.
  `inferenced` letterboxes each frame and returns a 540x960 OTHER/DRIVABLE/
  LANE map (`system/inferenced/drivable.py`); the DX backend adapts to a
  `.dxnn` taking NHWC uint8 or NCHW float. Chosen 2026-09-27 over the
  Cityscapes networks (consumers only asked "where is the road") and over
  YOLOPv2 (24.8 M params, multi-context on Hailo-8, too big to fine-tune).
- **Building the card artifacts is one command** on an x86-64 machine with
  the vendor compilers: `tools/card_drivable_model.py all --images <frames>`
  (fetches `large.pth`, or `--weights` a fine-tune; skips a compile whose
  compiler is missing, and says so; installs into `models/`).
- **Side/rear camera positions (2026-09-27)**: `SideCameraGeometry.R_cv`
  was not a vehicle→camera rotation (identity at yaw 0: optical axis on
  vehicle +z), so every ray pointed up and sided's BEV positions — which
  `radar_zones` pairs with BLE radar tracks — were never right. Fixed, and
  a box whose bottom is at/above the horizon is ranged by class width
  instead of a negative ground intersection. `reard` now uses the same
  ground-plane reprojection instead of `400 / box height`, and publishes
  lateral offset in metres — it used to publish a −1..1 image position as
  metres. Tests: `sided/tests/test_ground_plane.py`.
- **Side/rear calibration lives in exopilot (2026-09-27)**. The old 6-DOF
  epipolar `side_camera_calibrator.py` reported "converged, 0.0 px" on
  wrong mountings (pitch −58.5° for a real −10°) and is deleted, along with
  the `SideCameraCalib_*` params it wrote.
- **`camera_calibrationd.py` wraps `calibrationd.Calibrator`, one per camera,
  instead of reinventing block averaging/moving-average decay/validity
  checks (its old `CameraCalibrationState`).** Only `road` is ever fed
  cameraOdometry (openpilot's egomotion is single-camera), so it is the
  only one that actually moves; `liveCalibration` is exactly that
  Calibrator's own `get_msg()` -- upstream's format, unmodified, including
  fields the old code silently dropped (`wideFromDeviceEuler`,
  `roadTransformTransStd`). `calibrationState` (EOP's own multi-camera +
  side/rear summary) is published on top, unchanged in shape. Tests:
  `selfdrive/locationd/test/test_camera_calibrationd.py`.
  exopilot's `hal.calibration` owns side/rear calibration; openpilot only
  feeds it. `camera_calibrationd` (`side_rear_calibration.py`) hands it the
  front camera's `cameraOdometry` (scaled by wheel speed, moved to base_link),
  the road camera's own calibration, and the uvcd frames. It stores each
  camera's link in `sensors_tf.yaml` once it reads calibrated, and reports
  progress in `calibrationState.cameraCalibrations` (ROS roll/pitch/yaw with
  pitch positive down, and height above the road). sided/reard place their
  cameras from that tf tree (`bev_reprojector.hal_geometry`). Without hal (a
  dev PC) they fall back to the nominal mounting in `bev_reprojector.py`.
  - **Cameras**: 1 MP AHD, 1280x720, behind AHD-to-UVC bridges. M12
    fisheyes (equidistant): side 2.8 mm (98° H; the vendor's "120°" is
    diagonal), rear 1.8 mm (153° H; the vendor's "170°" is diagonal). The
    lens is a spec, as for the front camera, and is never solved.
  - **tf**: base_footprint → base_link (**the ExoPilot unit's centre**) →
    `camera_<name>_link` → optical frame (ROS REP-103/105).
  - **Where parts go**:
    - the unit is on the **front** windshield behind the rear-view mirror;
    - the sides are at the old-style side turn-lamp / side-badge spot on each
      front fender, looking back and turned a little outward;
    - the rear camera is inside, behind the **back glass** (rear windscreen),
      top centre, under the high-mounted stop lamp.

    Calibration starts from these and is clamped to the HAL's `MOUNT_LIMITS`.
  - x/y cannot be seen from motion and stay nominal. The Device panel's
    "Side/Rear Camera Calibration" row (dev/01M, dev/02M) shows per-camera
    status and resets via `SideRearCalibReset`.
  - **Camera ↔ BLE radar association has one owner: `controlsd`'s
    `radar_zones._associate_camera_objects`** (reads `sideDetections`/
    `rearDetections` directly, same-side and rear gating, noisy-OR
    confidence). Side-camera handover (left↔right) is `sided`'s
    `HandoverManager`. gridd does not ingest side/rear detections: a second
    association there (tried 2026-09-28, reverted) duplicated every object
    and, via a `-y` sign slip, mirrored side cameras onto the wrong side.
  - Tests: `selfdrive/locationd/test/test_side_rear_calibration.py`
    (uses `../exopilot/hal` when present, skips otherwise).
- **Off-road / Thai roads**: BDD100K is paved US roads.
  `tools/finetune_drivable.py` fine-tunes on BDD100K + IDD (unmarked rural
  roads) + ORFD (off-road) + ExoPilot's own labelled drives; sets without
  lane labels train the drivable head only. IDD is non-commercial research —
  check licences before shipping weights. See `DRIVABLE_FINETUNE.md`.
- New daemon `segd` is the card's only segmentation client and feeds it by
  what the drive needs, not round-robin (`segd/schedule.py`: road always,
  wide/tele by speed, side cameras with a blinker / blind-spot flag / side
  detection, rear in reverse or with a rear detection; an idle tick runs no
  job). It publishes `monoSegments` (one `MonoSegment` per camera, for `rcd`)
  and `drivableBev` (each camera's map on gridd's BEV grid, one camera per
  message). `gridd` fuses the maps (`gridd/drivable_fusion.py`: log-odds by
  camera reliability, decays to unknown, moves with the car) into its cost
  layer and no longer touches the card or the road frame. SceneSeg and
  PP-LiteSeg no longer run on RKNN. With no card, segd idles.
- **Card failure degrades, nothing takes over** (user decision, 2026-09-27):
  no RKNN substitute, no stepping down to another model, no moving to the
  other card. A card that cannot load its model is marked degraded in
  `inferenced` and its ids answer "not available"; gridd runs without a road
  mask and sets `gridStatus.segmentationDegraded` (custom.capnp @9) -- never
  `fault`, which would disable openpilot. surfaced's drivable-area costmap
  needs no card and carries on. The artifact lists per card are install
  preference (first file on disk), not a failover chain.
- **DX-M1M, not DX-M1**: M.2 2242, 25 TOPS INT8, 2 GB LPDDR4x, PCIe Gen3 x2,
  3 W typical, -40..85 °C. Needs a 42 mm standoff in the 2280 socket.
- Bugs fixed on the way: monod crashed in `__init__` (`messaging.SubManager`
  does not exist) and its road YOLO never returned anything (read a
  `detections` key RKNN does not produce, fed an unresized frame); monod's
  `monoSegments` set a `timestamp` field the schema lacks; `rcd` read
  `hasRoad` off the segments list instead of an entry; `inferenced` ran one
  job per 10 Hz tick (SubMaster returns one message per update).
- **Traffic lights (TLSC) come from monod's road YOLOv8**, COCO class 9 on
  the road camera only (`ROAD_COCO_CLASSES`): HSV lamp colour
  (`monod/traffic_light_classifier.py`), ranged by the box's long side
  (~1 m head), sent in `monoDetections` (`trafficLightState`/`Confidence`,
  new custom.capnp fields @20/@21), passed on by gridd in `stereoObjects`
  as `obstacleType = trafficLight`. Before this TLSC only ever acted in
  simulation: its detector, `gridd/yolo_objdet.py`, was never imported
  (now deleted). Lights skip monod's fusion, never de-duplicate a lead in
  gridd, and `radar_zones` ignores them.
- **gridd crashed on its first detection**: it wrote class names (`"car"`,
  `"lead"`) into the `ObstacleType` enum, which capnp rejects. `obstacle_type()`
  maps them. The planner now holds TLSC's target between `stereoObjects`
  updates (dropped after 0.5 s) instead of applying it only on frames where
  one arrived.
- **Only inferenced opens the card**: `HALConfig(own_exclusive_devices=True)`
  is set there alone. Any other process's local HAL (the RKNN detectors in
  monod/sided/reard, gridd) skips Hailo/DX — before this, every
  `get_hal()` also grabbed the card.
- Plan, budget and bench list: `docs/eop/05_Features/CAMERA_ACCEL_TIER.md`.

**Driving model: openpilot 1.0 (commaai/openpilot `v1.0`, 2026-12-16):**
- One network with recurrent state replaces the 0.10 vision + policy pair. `modeld.py` keeps upstream
  v1.0's structure (action head, desire pulse, inline Chestnut load and fallback, `ChestnutGpuState`).
- **Scarab** (the 1.0 small model) runs on the NPU: `driving_supercombo_<soc>.rknn` + `driving_supercombo_rk.json`,
  built per SoC by `tools/supercombo_to_rknn.py` (prepare -> check -> convert -> validate) from
  `driving_supercombo.onnx` (upstream v1.0's file, sha 962396e7). All are stored in git in
  `selfdrive/modeld/models/`: no git LFS in these repos.
  `runners/supercombo_runner.py` runs it through inferenced; modeld keeps the recurrent state on the host.
  On a PC it runs the ONNX through ONNX Runtime. Never reuse an RKNN binary across SoCs.
- **KA2** (Bukapilot's split pair, `driving_vision.rknn` + `driving_policy.rknn`) only runs on a board without a
  Scarab build, or if Scarab fails to load. A mid-drive failure of the on-board model raises, as upstream.
- **Springbok** (the 1.0 big model) runs on a Chestnut AMD eGPU over USB when one is attached
  (`selfdrive/modeld/fetch_big_model.py` installs it). The Chestnut layer is upstream's: `common/hardware/usb.py`,
  `system/hardware/chestnut/`, the `Chestnut` firmware class in `exopilot/system/hardwared/hardwared.py`, and
  selfdrived's `big_model_*` gate. `exopilot/system/hardwared` publishes `deviceState` (started from `IgnitionOn`,
  the onroad cycle, `chestnutPresent`/`usbState`), as upstream's hardwared does.
  Any big-model failure hands back to the on-board model, which stays loaded.
- Frames are warped on the CPU (`selfdrive/modeld/warp.py`): upstream's tinygrad warp is compiled for the
  comma 3 cameras and the NPU reads host memory. It matches upstream's compiled warp exactly.
- `tinygrad_repo` is at upstream v1.0's pin `9ae5c0bd3d` (Springbok only). The deployed runtime must use
  Python 3.11+ (EOP `.venv` is 3.12).
- Camera and rule-based models (detection, segmentation) are not the driving model: detection is on RKNN,
  segmentation on the Hailo-8 / DX-M1M card (`BackendType.ACCEL`). DLON/DLAT pick model or rules; there is
  no Experimental toggle.

**PLP v5, the Pilot Link Protocol, replaces NCP (2026-10-13):**
- `exopilot/system/plp/` (shared, flows down from NGP10): registry (`registry.json`, 42 messages in 10 services, mapped from the NCP v4 type numbers), framing (16-byte
  header + header CRC-32C + payload + payload CRC only where the link needs it), four priority channels with fragmentation, hello/negotiation, `PlpSession`,
  `cable.py` (iPhone USB network, TCP 5601, started as `plpd`), `ble_stream.py` (chunking/pacing), `locate.py` (GNSS fix and map horizon handlers). Spec:
  `exopilot/docs/PLP_V5_SPEC.md`. Design follows Jetlink: header-only CRC on USB/TCP, padding rule on bulk, the NCM iPhone gadget.
- **PLP v5 over BLE only (2026-12-13)**: the phone link is BLE GATT PLP v5 (`system/bluetoothd/plp_gatt.py`, `system/bluetoothd/plp_session.py`); `NGP10` (comma 3 Chestnut eGPU jig) has no BLE and no PLP. Legacy USB cable links and legacy NCP v4.1 transports are retired.

**radar3d — long-range UART radar replaces the never-wired OEM CAN radar (2026-08-16):**
- The vehicle has no real forward OEM radar — only a 2D blind-spot corner
  radar (`radar2d`, unchanged). `card.py` used to source the `radar3d`
  socket from `opendbc.car.tesla.radar_interface.RadarInterface`, decoding
  a Continental ARS4-B/TC375-BrownPanda CAN stream that was never actually
  wired to real hardware — a second, more complete decoder
  (`continental_interface.py`) existed alongside it and was never imported
  either. Both removed; `card.py` no longer touches radar at all.
- New standalone producer `system/radar3d/radar3d.py` (`Radar3DD`,
  Class-D pattern) reads a long-range UART radar sensor directly (77GHz,
  up to 120m, onboard CFAR/AoA — no local DSP needed) and publishes
  `car.RadarData` on the `radar3d` socket at 20Hz. No capnp changes —
  `RadarPoint`'s existing fields covered everything the sensor provides.
- `radar3d` feeds two independent, complementary consumers: `radard.py`
  (renamed from this repo's old `radar3d.py` — see Daemon Naming above)
  for ACC ego-lane lead tracking, and `gridd.py`'s pre-existing
  `_fuse_radar3d()` for forward adjacent-lane (merge/cut-in) awareness —
  the latter already existed and needed zero changes.
- Driver lives in `../exopilot/hal/hal/drivers/radar/radar3d.py` (`Radar3D`,
  `Radar3DConfig`) — low-level sensor porting can't live in this public
  repo, same ownership split as BGT60TR13C. See
  `docs/eop/04_Integration/TC375_RADAR.md` for the full wire contract,
  sign-convention bench-verify items, and file map.
- `radar4d` (`exopilot/system/radar4d/radar4d.py`, registered in `process_config.py`) is the canonical
  surround producer on every board: BLE `radarCornerTracks` (from `system/bluetoothd/ble_central.py`)
  becomes `radar4d` objects plus the planar `radar2d` view (`Radar2DReturn.stale` = this side is not
  reporting, never clear). The WiFi point-cloud receiver only runs on RK3576 (02M).
- **Side units** (`selfdrive/controls/lib/side_units.py`): one side = side camera + front radar + rear
  radar (corners 0/2 left, 1/3 right). The pair set `BLECornerPairs` (counted only while `BluetoothRadarEnabled` is on) says which radars are installed and
  which sides are served by one gateway (front and rear corner under one BLE address, as the CornerPilot
  gateway does). An installed radar that is not reporting makes its side UNKNOWN and
  `RadarZoneMonitor` blocks the lane change toward it; a side with no radar is unaffected. To clear
  a removed radar, clear `BLECornerPairs`. Tests: `selfdrive/controls/tests/test_side_units.py`.
- 01M WiFi (2026-09-24): the RTL8822CE PCIe card serves only the vehicle LAN
  (no corner-node hotspot), so `wlan0` uses 5GHz. exopilot's
  `setup_wifi_lan.sh` (run by `setup_rk3588.sh`) writes
  `/etc/exopilot/wifi-band.conf` (`LAN_BAND=a`); the WiFi screens pin new
  networks seen on 5GHz to band `a` through `common/wifi_band.py` (with a
  5GHz BSSID when one is pinned); 2.4GHz-only networks stay joinable.

**BRSC — Bumpy Road Speed Controller (2026-08-03):**
- Reduces cruise speed / positive accel on rough pavement, detected from vertical
  IMU acceleration (`accelerometer` service, not vision — complements VTSC/MTSC
  which only see path curvature). Real-world tuned: isolated single-spike events
  (railroad crossing, one pothole) don't trigger a slowdown; sustained roughness
  (washboard/broken pavement) does; recovery ramps back over a few seconds instead
  of stepping, and a retriggerable hold (capped) rides out closely-spaced bumps.
- Pure policy lives in `exopilot/selfdrive/controls/lib/brsc.py` (`BRSC` class, zero
  cereal/Params deps) so the identical file ports to `dev/NGP10` and `dev/EDP10`.
  Switch: `BRSCEnabled`, the same key on every branch (no product prefix on any
  name since 2026-11-12, `exopilot/docs/NAMING_WITHOUT_PREFIX.md`) — see
  `docs/eop/03_Software/Controllers/BRSC.md`.
- EOP10 wiring: `selfdrive/controls/plannerd.py` (subscribes `accelerometer`) +
  `selfdrive/controls/lib/longitudinal_planner.py` (same `_apply_speed_limit`
  pattern as SQSC/RCD/TLSC — applied after VTSC/MTSC's curve-speed blend).
- capnp: `LongitudinalPlan.brscActive/brscSpeed/brscRoughness` (`log.capnp` @66-68).
- Tests: `exopilot/tests/test_brsc.py` (pure-Python, no capnp/build needed).

## Recent Bug Fixes

**`opendbc_repo` pin predated the BYD port — submodule (2026-09-21):**
- **Superseded (2026-12-20):** EOP10 no longer has `opendbc_repo` or `panda`; socketd speaks its own
  Tesla-party protocol. BYD on `dev/NGP10` (comma 3 clone) goes through an `exo-elec/opendbc` branch on
  `4b203ff`, because pandas new enough for the BYD port dropped the comma 3's `dos` panda. See
  `docs/BRANCH_PURPOSES.md` (Owner decisions, 2026-12-20).
- The `opendbc_repo` gitlink sat at `49d4849` (2026-08-23), 56 commits behind
  `exo-elec/opendbc` master and *before* `2236aeb`, the commit that adds BYD. At that
  pin the submodule has no `opendbc/car/byd/`, no `byd_*.dbc` and no
  `safety/modes/byd.h`, so none of the BYD protocol work was reachable from an
  openpilot build — the car simply did not exist as far as this tree was concerned.
  Bumped to `6c0fbcd`. `49d4849` is an ancestor, so it was a stale pin, not a divergence.
- Found by a cross-repo protocol audit covering `BYD_Atto3`, `opendbc` and this tree;
  see `opendbc/docs/BYD_ATTO3_QZWF_REFERENCE_PORT.md` and
  `BYD_Atto3/DOC/protocol_consistency_audit.md`. **When changing anything that depends
  on an opendbc car port, check the gitlink is recent enough to contain it.**

**Duplicated vehicle-identification tables drifted — obd2d/bluetoothd (2026-09-21):**
- `VEHICLE_WMI_MAP`, the VIN→type lookup and `is_chinese_ev()` were defined twice, in
  `selfdrive/obd2d/vehicle_db.py` and `system/bluetoothd/protocol.py`. The maps stayed
  identical but the *fallbacks* diverged: `protocol.py` returned `generic_ev` for an
  unlisted `L` WMI where `vehicle_db.py` returned `generic_ice`, so the same VIN
  selected a different Mode 22 PID table over BLE than over OBD.
- `vehicle_db.py` owns them now (`detect_vehicle_type_from_wmi()`), `protocol.py`
  imports, and the EV fallback applies on both paths.

**`_FuseHost` test double out of sync with `GridD` — gridd (2026-08-10):**
- `fix(gridd): wire up load_corner_poses()` (c9b5df77f) moved
  `_fuse_radar2d_objects`'s corner-pose lookup from the `_R2D_CORNER_POSE`
  class constant to `self._r2d_corner_pose`, an instance attribute set in
  `GridD.__init__()`. `test_fuse_radar2d.py`'s `_FuseHost` — a deliberate
  lightweight stand-in that mirrors `GridD`'s class-level constants without
  running its (heavy) `__init__` — was never updated, so every test using it
  hit `AttributeError: '_FuseHost' object has no attribute
  '_r2d_corner_pose'`. Fixed by adding `_r2d_corner_pose = GridD._R2D_CORNER_POSE`
  to `_FuseHost`, matching the same placeholder-table fallback
  `GridD.__init__` itself falls back to when the shared registry is absent.

**Hailo-8 multi-process VDevice race — sided/reard (2026-08-10):**
- `sided` (side_left/side_right) and `reard` (rear) run as separate concurrent
  processes but share one physical Hailo-8 over the same USB hub. Both used to
  call `InferenceClient.hailo()` directly, each creating its own `VDevice()`;
  HailoRT only grants one process exclusive ownership (no multi-process
  scheduler service running), so whichever daemon started second failed
  `initialize()` silently and its CPU fallback returned `[]` — only one of
  side/rear ever actually got YOLO detections.
- Fixed by routing `HailoSideDetector` (`selfdrive/sided/hailo_side_detector.py`,
  shared by `sided.py`/`reard.py`) through `InferenceClient(daemon_name,
  use_ipc=True).submit_job(BackendType.HAILO_8, ...)` so only `inferenced`
  ever touches `Hailo8Backend`/`VDevice`; added `yolo_side` → `models/hef/
  yolov8n.hef` to `inferenced.py`'s `MODEL_REGISTRY` (its path resolver
  previously assumed every model was `{fmt}/{ext}` templated for rknn/onnx,
  which doesn't apply to fixed-format `.hef` files). Also made
  `InferenceClient._hal` lazy (`system/inferenced/client.py`) so constructing
  a client no longer eagerly initializes every local backend — the
  side-effect that caused the eager per-process `VDevice()` grab in the first
  place. See `docs/INFERENCED_ARCHITECTURE.md` "Hailo Backend" for the
  IPC-only rule.

**BLE / Bluetooth stack (2026-05-31):**
- `plp_session.py`: multiple `PubMaster` instances for same service crashed msgq on boot — fixed with one shared session per process
- `plp_session.py`: `PlpSession.start()` not idempotent (spawned duplicate telem threads); fixed with guard
- `plp_session.py` / `spp.py`: missing `voiceCommandRequest` in `cereal/services.py` — PubMaster construction crash
- `spp.py`: socket write race — `Client._send_lock` and `_send_locked` were independent; fixed with shared lock per connection
- `ble_gatt.py`: GATT TX chunk interleave — `PropertiesChanged` emitted outside `_lock`; fixed
- `ble_gatt.py`: `StartNotify`/`StopNotify` not wired to session — route state never reset between connections
- `bluetoothd.py`: `int(bytes)` TypeError for `BluetoothPairWindow` param
- `protocol.py`: command codes 0x22–0x2F did not match Dart `frame_protocol.dart` — all NCP commands silently misrouted

**Earlier (2026-05-30):**
- `spp.py`: missing `import struct`, missing `_handle_voice_intent` / `_handle_driving_profile` handlers
- `pairing_agent.py`: wrong BlueZ capability (`DisplayYesNo` → `DisplayOnly`), missing `DisplayPasskey`
- `bluetoothd.py`: GLib main loop never ran
- `adaptd`: not in `process_config.py`; `AdaptdEnabled` undefined in `params_keys.h`
- `BluetoothPairingPin/Addr/Active`, `DeviceName`, `AdaptdEnabled` missing from `params_keys.h`

See `docs/upstream-audit/DELTA_AUDIT.md` Step 15 for earlier Python runtime bugs (thermald, sqsc, camera_calibrationd, surface_quality_db, speed_utils).

## Lint & Code Quality (2026-08-12)

A focused lint cleanup landed on `dev/EOP10`:

- `./test.sh` (focused gate) is green.
- `./test.sh --full` is green for ruff, shebang, large-file, merge-marker, and codespell checks; only mypy debt remains (553 errors in 149 files, down from ~740/203).
- Real runtime bugs fixed: `gridd/yolo_objdet.py` wrong result attributes, `surfaced/surfaced.py` missing `CellState` aliases, `system/hardware/rk_device_id.py` mixed bytes/str reads.
- ~200 shebang files marked executable; pre-existing large assets excluded from the 120 KB gate; codespell ignore-list expanded for EOP/Rockchip domain terms.

See `docs/eop/CODE_QUALITY_LINT_CLEANUP.md` for the full report and recommended next steps.

---

**Last updated**: 2026-12-13  
**Branch**: dev/01M (UX/UI only on RK3588 7" 1024×600; dev/EOP10 merged forward into it, carried to dev/02M by merging forward)
