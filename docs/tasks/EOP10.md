# dev/EOP10 tasks

Purpose: **where our hardware starts (Rockchip RK3588, 1024x600), where RKNN/stereo perception (`monod`/`gridd`/`surfaced`/`pathd` + DPP rule-based pipeline + `AEB`/`TLSC`/`RCSC`/`SQSC`/`BSD`/`LHLC`/`AdaptD`/`SafetyManager`) start, and where BLE + BLE-only PLP v5 start.**
Stock openpilot layout, light colours only (`selfdrive/ui/qt/palette.h`). RKNN object detection (`monod`, no Tinygrad YOLO), stereo camera perception (`AEB` stays here — mono camera on Comma 3 is not reliable enough for emergency braking), `gridd`, `surfaced`, `pathd` + DPP rule-based pipeline (`TLSC`, `RCSC`, `SQSC`, `LHLC`, `CutInSpeed`, nudges), `BSD`, `AdaptD`, `SafetyManager`, BLE devices (`CornerPilot` side radars, read-only BLE ELM327 `OBD2` dongle), and protocol/daemon work start here. `dev/NGP10` has no BLE, no PLP, no `monod`/`gridd`/`pathd`, and no stereo/side-camera ADAS (comma 3 Chestnut eGPU + Comma-3 add-ons jig). Rules for every branch: `docs/BRANCH_PURPOSES.md`.
Work on this branch directly, then rebase `dev/01M -> dev/02M` onto it.

The phone link is **BLE only**: no USB cable link any more (owner, 2026-12-13), so `cable.py` / `plpd.py`
/ `bulk.py` are retired.

Hub model: corner radars and the OBD2 dongle connect to openpilot over BLE; NavPilot connects
to openpilot only. openpilot is the product; those three are accessories, so the device must
work fully without any of them. Every openpilot control is operable from NavPilot over BLE PLP v5
so the driver does not need to reach the windscreen mount, with openpilot remaining the single
authority (`controls.json`, parked-only & confirmation guards, disengage never refused).

| # | Task | Status | Notes |
|---|---|---|---|
| 1 | Rebased strictly linearly onto `dev/NGP10` (`0` merges; bigmodel retired, Tinygrad YOLO retired; all 53 `monod`/`gridd`/`pathd`/DPP rule-based modules + `RCSCEnabled` moved cleanly from NGP10 to EOP10 with RKNN, `AEB` stays here for stereo verification); light colours on stock layout; `lineage.py` 0 violations | done (host + MetaDrive 3D) | `58/58` portable NGP10 files match; `0` moved files dropped; `monod.py` stripped of `TinygradYolo` (RKNN `monod/rknn.py` owns detection); fixed `cutin_adapter.py:31` `measurement_sigma(d_rel)[0]` crash; `ui_snapshot` compiles with `-Werror`; `qt5_ui_lint.py` 0 errors |
| 2 | Active PLP v5 registry (`vehicle.obd_setup`/`obd_status`, `device.setting_set`/`setting_changed`, `perception.scene`/`radar_roster`/`radar_commission`, `voice.mic_control`/`transcript`); shared control list `exopilot/system/plp/controls.json` & `controls.py` | done (host verified) | Added `dlon_mode`, `wide_dock_card`, `driver_side`, VTSC/MTSC/MSLC/BRSC/AEB/BSD/`speed_limit_offset`; fixed `BleStream` priority-channel scheduling + bulk pacing (`test_plp_ble_stream.py` 9/9) |
| 3a | Read-only BLE OBD2 helpers (`system/bluetoothd/obd_ble.py`): GATT property selection (FFF0/FFE0/18F0/NUS/ISSC), mode-01 whitelist, space/multi-ECU/error-safe ELM327 parser, bounded `Reply` buffer | done (host verified) | Stdlib only; mode-01 reads only (`0400`/UDS/AT write commands rejected) |
| 3b | `ObdBleManager` state machine + PLP `vehicle.obd_setup`/`obd_status` wiring in `bluetoothd.py` & `companion.py` | host done; bench GATT pending | Scan, parked-only pair/forget, read-only PID list, AT init sequence, PID polling; needs real dongle GATT bench verification |
| 4 | Unified `AccessoryStatus` (`system/bluetoothd/accessory_status.py`) for CornerPilot, OBD2 dongle, and NavPilot | done (host verified) | Written to `AccessoryStatus` param on change; plain neutral wording (`"CornerPilot not installed"`, `"NavPilot not paired"`, `"OBD2 not installed"`); never errors |
| 5 | Full NavPilot remote control (`device.setting_set`/`setting_changed` + `system/bluetoothd/device_controls.py` + `selfdrived.py` `RemoteDisengageRequest`) + live `PlpHorizonFallbackProxy` in `longitudinal_planner.py` + CornerPilot `IWR6843+EFR32` roster/link-status/CPG1 commissioning | done (host + MetaDrive) | Tested against real compiled Cython typed `Params` (`test_device_controls.py`); disengage never refused; bidirectional 1 Hz device→phone change sync; `device.info` carries live `settings` + `accessories` + `parked` |
| 6 | Retire dead NCP v4.1 transport (`protocol.py`, `device.py`, `_send_frame`), rename `ncp_session.py` → `plp_session.py` (`NCPSession` → `PlpSession`), `obd2d` `to_ncp_json` → `to_plp_json` (`plpVersion 5.0.0`), add `test_no_legacy_ncp_names_in_code()` guard, remove dead `mapData` from `cereal/services.py`, fix remaining 7 host tests, prune dead Qt5 widgets/docs, and bring `DlonMode` down from `01M` | done (host + MetaDrive 3D) | `01M`/`02M` strictly UX/UI-only (`0` non-UI diffs vs `EOP10`); full host pytest suite (`0` failures) + `8/8` MetaDrive 3D tests + `test_upstream_footprint.py` + `test_param_migration.py` + `test_boundaries.py` PASS |
| 7 | Check one BLE adapter as central (`CornerPilot` + `OBD2` dongle) and peripheral (`NavPilot`) simultaneously | bench | Not run on physical board (RTL8822CE / AP6275S); main hardware risk with no cable fallback |
| 8 | OBD2 bench: `ATZ`, `ATE0`, `0100`, `010D` on BYD with chosen BLE dongle | bench | BYD software versions may restrict third-party dongles; read-only data only |
| 9 | Stereo-camera AEB validation (`stereod` + `gridd` + `aeb.py`) and RKNN `monod` → `gridd` → `pathd` on-board FPS/latency bench | bench | Requires physical RK3588 (`01M`) / RK3576 (`02M`) with calibrated stereo + road cameras |
| 10 | openpilot 1.0 driving model on the NPU (2026-12-16): Scarab on RKNN, KA2 fallback, Springbok on the Chestnut eGPU | done (host-tested; no RKNN build run on a board, no Chestnut) | `modeld.py` keeps upstream v1.0's structure with three model states: `ScarabModelState` (RKNN via `runners/supercombo_runner.py`, host-side recurrent state), `Ka2ModelState` (the split pair, blip guard kept), `BigModelState` (Springbok, upstream's packed upload). CPU warp `warp.py` (matches upstream's compiled tinygrad warp). `tools/supercombo_to_rknn.py` prepares (image tensors flattened to 2-D; `check` = 0 difference), converts and validates per SoC. Chestnut restored upstream-style (USB, firmware flashing, `chestnutState` @308 / `chestnutGpuState` @309, offroad alerts, selfdrived gate; this also defines the `settling` selfdrived used undefined). Removed: the `commonmodel_pyx.py` stub, which fed KA2 raw unwarped frames. Tests: `selfdrive/modeld/tests/test_scarab_model.py` (modeld vs ONNX Runtime over 4 stateful frames). Bench: `supercombo_to_rknn.py convert/validate` on x86-64 with rknn-toolkit2, frame time on RK3588/RK3576, Springbok on the Chestnut |
| 11 | Nothing published `deviceState` on EOP10 (found 2026-12-16, also on the pre-1.0 backups) | done (host-tested; not run on a board) | The manager goes onroad from `deviceState.started`, but no daemon sent it, so a real board never went onroad; MetaDrive publishes it, which hid this. `exopilot/system/hardwared` now publishes it at 2 Hz as upstream's hardwared does: `started` = `IgnitionOn` and not cycling (`OnroadCycleRequested`, 1 s) and no excessive-actuation lockout and not uninstalling; `deviceType`, free space, memory, per-core CPU, `chestnutPresent`/`usbState`. selfdrived reads `deviceState.chestnutPresent` as upstream. Test: `system/hardware/tests/test_hardwared_rails.py::test_device_state_follows_ignition_and_onroad_cycle`. No process writes `IgnitionOn` and it defaults to `1`, so a board goes onroad at power-up, the same assumption the process list's ignition gating already makes (unit power switched with ignition). Bench: wire a real ignition source (GPIO or CAN) into `IgnitionOn` |

## Handoff (2026-12-16, updated 2026-12-17): openpilot 1.0 model port, for the next agent

**Start here:** all four branches are pushed and in lineage. What is left is item 6 (Scarab drifts in the
MetaDrive loop, test is xfail), item 5 (everything on hardware), and the BYD steer-type check in item 7.
The NGP10 worktree has another agent's uncommitted work (controls lib, services, param migration): ask before touching it.

**State of the lineage** (history rewritten from v0.10.0 as short purpose commits; no git LFS, files stored directly):

| Branch | Remote tip | Local tip | Backup of the pre-rewrite history |
|---|---|---|---|
| `dev/NGP10` | `c1042e172` | same, plus another agent's uncommitted edits in its worktree (services.py, param_migration.py, controls/lib) | `backup/NGP10-pre-restory-20261216` = `e3cf0a884` |
| `dev/EOP10` | see `git log`; 2026-12-17 adds RKNN builds, 1.0 single-camera warp, CurveSpeed/AccelBoost, MetaDrive model loop | same | `backup/EOP10-pre-restory-20261216` = `736dfffca`, `backup/EOP10-pre-op1.0-20261216` = `3ba16557d` |
| `dev/01M` | 3 UX commits on top of `dev/EOP10` (`git log origin/dev/EOP10..origin/dev/01M`) | same | `backup/01M-pre-restory-20261216` = `e90282134` |
| `dev/02M` | 4 commits on top of `dev/01M` (local name `story/02M`) | same | `backup/02M-pre-restory-20261216` = `522b045a0` |

EOP10 worktree: `/mnt/c/Wsl/Pilot/.worktrees/openpilot-eop10`. The main checkout `/mnt/c/Wsl/Pilot/openpilot`
is still on the **old** local `dev/02M` (`522b045a0`) with three untracked files the owner keeps
(`exopilot/tests/test_chestnut.py`, `exopilot/tests/test_ngp10_closed_loop.py`, `system/manager/process_config.py`):
do not touch them; to move it, the owner sets them aside then runs `git fetch && git checkout -B dev/02M origin/dev/02M`.

**Done (host-tested only; nothing has run on a comma 3, a Chestnut, or an RK3588/RK3576):**
- Rows 10 and 11 above. Scarab (`selfdrive/modeld/models/driving_supercombo.onnx`, 69.7 MB, stored directly)
  through `modeld` equals onnxruntime; the numpy warp equals upstream's tinygrad warp; KA2 fallback keeps 0.1 s
  lateral smoothing; Springbok (765 MB pkl) stays a `fetch_big_model.py` download (over GitHub's 100 MB limit).
- hardwared publishes `deviceState` (`started` from `IgnitionOn`, onroad cycle, lockout, uninstall).
- Per-commit audit of all 31 rewritten commits: no syntax/undefined-name errors, no merge markers, no LFS pointers,
  no file over 100 MB. `exopilot/tools/lineage.py` passes NGP10→EOP10→01M→02M.
- Host suite in a scratch build: the remaining 10 failures + 3 errors are the same set as the pre-port baseline
  (environment: no `.git`, MPC/params_pyx not built), not regressions.

**Open, in order:**
1. (done 2026-12-17, repeated after every EOP10 commit that day: no conflicts, lineage passes)
   **Carry EOP10's new commits to 01M and 02M.** 01M = 3 commits on `ae5730e98`, 02M = 4 commits on 01M.
   git here is 2.34 (no `git replay`): `git rebase --onto dev/EOP10 ae5730e981 dev/01M` in a worktree, then 02M
   onto the new 01M (`git rebase --onto <new 01M> 2bdb2dfe6 <02M>`). Re-run `lineage.py` for each pair, push with
   `--force-with-lease=<branch>:<old sha>` (never plain `--force`).
2. **Unguarded `std::stoi`** (linter warnings), decided 2026-12-17: no change. `installer.cc`'s is upstream
   openpilot's own code and only parses git's `NN%` progress lines. `home.cc` `safeStoi`, `exopilot_panel.cc`
   and `drive_stats.cc` are already inside try/catch: the linter flags them anyway, no change needed.
3. **RKNN builds of Scarab** (`tools/supercombo_to_rknn.py prepare | check | convert --target rk3588|rk3576 | validate`).
   2026-12-17: rknn-toolkit2 2.5.0 installs (scratch venv; it needs `setuptools<70` for `pkg_resources`). It loads
   ONNX opset <= 19 and Scarab is opset 20, whose only opset-20 op is `Gelu` (37 nodes: 19 erf, 18 tanh): `prepare`
   now writes each Gelu out as its formula (float16 ones computed in float32, as ONNX Runtime does) and declares
   opset 19. `check`: worst difference relative to the output's scale 7.5e-4 on `outputs`, <= 1e-6 on the state
   outputs (below float16 precision, which the RKNN build uses).
   Also needed: Scarab's one GatherND as a Gather (rknn-toolkit2's own rewrite of it crashes) and its uint8 image
   tensors as float16 (RKNN aborts on uint8 in a float build; the image path only moves pixels, 0-255 is exact).
   **Built 2026-12-17**: `driving_supercombo_rk3588.rknn` / `_rk3576.rknn`, ~115 MB each, over GitHub's 100 MB,
   so git holds them as `.rknn.xz` (~62 MB) and modeld unpacks one on first use (`_resolve_model`). RK3588 in
   rknn-toolkit2's simulator vs ONNX Runtime, worst relative error: outputs 7e-4, next_state_feat_q 1.5e-3, image
   and desire state 0. Unverified until a board runs it: NPU speed, and RKNN's data_format for the 3-D state inputs.
4. **MetaDrive** (done 2026-12-17): `exo-elec/MetaDrive` `3763154`, NGP-8 checks Chestnut through
   `selfdrive/modeld/helpers` (ChestnutGate is gone); NGP-8 run against `dev/NGP10`: PASS.
6. **Scarab in MetaDrive closed loop** (2026-12-17, `exopilot/tests/test_eop10_metadrive_model_loop.py`, xfail):
   MetaDrive road + wide cameras -> CameraSim NV12 -> `ScarabModelState` -> `get_action_from_model` -> steer/pedal.
   Runs at ~21 ms/frame (ONNX Runtime, this PC) and sees its lane, but drifts left on the straight and then stops.
   Checked against upstream 1.0: warp (bit-exact), lens intrinsics (road 40 deg, wide 120 deg), steer sign (left
   steer -> model sees the left line come closer), action_t, desire pulse, traffic convention. Found and fixed:
   the bridge's `C3_POSITION` puts the camera 1.76 m above the road (1.22 m above the car origin, which is 0.54 m
   up), and MetaDrive's steer gain is 0.275 1/m per unit. Open: whether this is MetaDrive's domain gap; next step is
   the same loop with the 0.10 models (not on this PC) or upstream's own sim bridge.
   Run: `DISPLAY=:0 OCL_ICD_VENDORS=~/exo-sim/pocl/etc/OpenCL/vendors PYOPENCL_CTX=0 pytest -s exopilot/tests/test_eop10_metadrive_model_loop.py`
7. **openpilot 1.0 core changes reviewed (2026-12-17)** against `v0.10.0`..`v1.0`: modeld matches 1.0 (action
   decode, smoothing, action_t, desire pulse, output parsing). Ported: 1.0's single-camera warp (big_img uses the road
   lens when there is no wide camera). Ported to EOP10's planner as on NGP10: 1.0's CurveSpeed and AccelBoost on the
   model's acceleration when DLON picks the model. Not ported: 1.0's separate cruise candidate (it replaces the
   MPC's cruise handling that DLON/VTSC/TLSC build on). Not ported: 1.0's torque lateral controller (jerk lookahead using the lateral
   delay): the Tesla port steers by angle; check the BYD port's steer type before porting it.
5. **Bench, on hardware**: Scarab/KA2 FPS on the NPU; Springbok on a Chestnut; who writes `IgnitionOn` on the car
   (nothing does; default `1` = unit power follows ignition); the earlier bench items (BLE coexistence soak,
   BYD OBD2 mode-01, on-board `monod`/stereo `gridd`/`AEB` latency).

Scratch helpers (may be wiped by a reboot): `/tmp/claude-1000/s/351898406234/story/` (`group.py`, `build.py`,
`overlay.py` 3-way branch overlay, `audit.py` per-commit audit) and `/tmp/claude-1000/s/351898406234/scratchpad/`
(`eop10build` scratch tree + `sync_eop.sh`, `eop10base` pre-port baseline).

Not here: layout and visual redesign (`dev/01M`, `dev/02M`), Tinygrad YOLO (retired).
Verification is host-compiled + pytest + MetaDrive 3D simulation only; nothing has run on a physical board or dongle.
