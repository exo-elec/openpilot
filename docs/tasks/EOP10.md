# dev/EOP10 tasks

## 2026-12-20 13:27 UTC · Pilot 02M · tested patch checkpoint

- [Inert Git patch](../../docs/handoff/patches/2026-12-20/OpenPilot-02M-c4e08f54-05e33a5c.patch) for `dev/02M` at `c4e08f54da01633fec8acd28fcaf62f552b6c133`. Local `local/ui-expiry-02M` head `05e33a5c18b2171c80116ed7fc2b1f05a63251ea`.
- SHA-256 `0ae12e38450a3ca2d94f352044577988702e59eb959759ad125dc83fa55b21b0`. Byte-matched against the local commit and reverse-checked. Review independently on its exact clean base with `git apply --check /path/to/patch`. Each branch carries its own complete delta.
- Front view with a floating 400 x 225 side image and no side tabs. Glance and full alerts retained. Missing, stale, wrong-side, hazards, cancellation and recovery checked. Accessory unknown is distinct from not installed.
- Host evidence from this head: `scripts/verify.sh` passed 34 tests, Ruff and 56 lineage files. Targeted native Qt 5 build, isolated synthetic VisionIPC under Xvfb/Mesa, `python3 selfdrive/ui/tests/verify_ui_expiry.py <captures> 1600` passed at 1600 x 600. No full system build or vehicle test.
- touching: selfdrive/ui only inside the patch. No patch applied on this topic. No integration push. Keep the overlapping HUD reservation.
- safe-parallel: work outside these UI files. Next: independent review, then board replay and latency checks before any integration decision.

## 2026-12-20 13:27 UTC · Pilot 01M · tested patch checkpoint

- [Inert Git patch](../../docs/handoff/patches/2026-12-20/OpenPilot-01M-6ebd3e80-96a4531a.patch) for `dev/01M` at `6ebd3e80258d4fc7205d32558fd0e46f1ba76f3a`. Local `local/ui-expiry-01M` head `96a4531a9fc34d890df7f5e1b7d65ff6dbab7770`.
- SHA-256 `2b038378336bfa44f8cc7cef79438ae37e5b17e88d9e5404077df05e97b0a150`. Byte-matched against the local commit and reverse-checked. Review independently on its exact clean base with `git apply --check /path/to/patch`. Each branch carries its own complete delta.
- One fresh indicator replaces only the displayed video. No front projection on side video. Preserved Glance and alert priority. Wrong-side only, dropout, stale feed, hazards, cancellation, popup expiry and recovery passed.
- Host evidence from this head: `scripts/verify.sh` passed 34 tests, Ruff and 56 lineage files. Targeted native Qt 5 build, isolated synthetic VisionIPC under Xvfb/Mesa, `python3 selfdrive/ui/tests/verify_ui_expiry.py <captures> 1024` passed at 1024 x 600. No full system build or vehicle test.
- touching: selfdrive/ui only inside the patch. No patch applied on this topic. No integration push. Keep the overlapping HUD reservation.
- safe-parallel: work outside these UI files. Next: independent review, then board replay and latency checks before any integration decision.

## 2026-12-20 13:27 UTC · Pilot EOP10 · tested patch checkpoint

- [Inert Git patch](../../docs/handoff/patches/2026-12-20/OpenPilot-EOP10-8e8a0d6b-d7724f70.patch) for `dev/EOP10` at `8e8a0d6b51207d1658f569590861a311de083338`. Local `local/ui-expiry-EOP10` head `d7724f709a771083d6769cb1a65e5330b069d16e`.
- SHA-256 `b3a0d076bed1635ec57d3bffb51be9cad9370ac1a46d6065d02e73ee341e9b87`. Byte-matched against the local commit and reverse-checked. Review independently on its exact clean base with `git apply --check /path/to/patch`. Each branch carries its own complete delta.
- Front view remains on left, right and hazard signals. Kept reverse PIP, buttons and icons intact. Independent car, model, radar and engagement expiry. No Naga asset included.
- Host evidence from this head: `scripts/verify.sh` passed 34 tests, Ruff and 56 lineage files. Targeted native Qt 5 build, isolated synthetic VisionIPC under Xvfb/Mesa, `python3 selfdrive/ui/tests/verify_ui_expiry.py <captures> 1024` passed at 1024 x 600. No full system build or vehicle test.
- touching: selfdrive/ui only inside the patch. No patch applied on this topic. No integration push. Keep the overlapping HUD reservation.
- safe-parallel: work outside these UI files. Next: independent review, then board replay and latency checks before any integration decision.

## 2026-12-20 08:47 UTC · Paused / tested locally · UI expiry + Glance

The existing local UI-expiry worktrees are still reserved. The returning Pilot session hit its usage limit before reporting a code push. Do not recreate these changes or overwrite the local diff. This checkpoint is documentation only.

- Pilot session reports the Qt build, repository gate (34 tests per branch, 56 lineage files), and synthetic pixel checks passed on EOP10, 01M, and 02M. 01M switches the main video to the correct fresh side feed; 02M retains the front video and uses a floating view; EOP10 keeps the front view. Synthetic checks included stale/wrong-side feeds, hazards, recovery and full-screen alerts. No vehicle test.
- Source bases and reservations are below. Recover exact patch SHAs, captures and per-branch test logs from the task workspace. No published application commit is confirmed. No icon/button change is included in these results.
- At resume, refresh remote tips, open PRs and WORKING.md; inspect saved local diffs and the current Glance hunks. Publish the first separately verified patch to an existing authorized topic with its base/head SHA and tests before doing the next chunk or longer build. No new branches, integration push or overwrite. Until then, the independent areas below remain available.

## 2026-12-20 08:26 UTC · Active claim · Pilot UI expiry and Glance integration

Owner is the returning Codex Pilot session in the existing WORKING.md UI expiry row. Recovered all
three local diffs on `local/ui-expiry-{EOP10,01M,02M}`. This is the shared handoff topic at
`6ebe85d5619513bedebcbf503f75e385b33f6401` before this note. No new branches or mainline writes.
Bases checked are NGP10 `0c49b0cc`, EOP10 `8e8a0d6b`, 01M `6ebd3e80`, 02M `c4e08f54`, and
NavPilot master `e0637612`. No open PRs returned for either repo. No new test result yet.

- touching: OpenPilot `selfdrive/ui/{SConscript,qt/home.cc,qt/accessory_view.h,qt/onroad,tests/ui_expiry_snapshot.cc,tests/verify_ui_expiry.py}`,
  specifically retaining Glance in onroad_home, popup expiry and layer order. Preserve existing icon/button work.
  Independent local NavPilot scope on `local/replay-drive-view` is map split placement and telemetry presentation tests.
- safe-parallel: upstream GNSS, map horizon, routing, vehicle control and hardware work outside these UI files.
  Keep the other agent's HUD topic paused. Do not copy its implementation or restart the three patches.
- next: replay the recovered changes against the current source files, run Qt synthetic camera/expiry checks
  and Glance tests, then verify the NavPilot driver preference and PLP display contract with offline fixtures.
  No integration push, new remote branch, device work or NavPilot publication is authorized in this run.

## Cross-agent handoff when a run pauses

`docs/tasks/WORKING.md` on the current integration branch is the shared task ledger. Keep one claim per overlapping change; use this checklist to make that claim and its handoff actionable.

**Before editing**, publish the claim where both agents can read it: use the shared ledger by its approved path, or a small handoff commit on your existing remote topic referenced from the shared handoff. Include `touching:`, `safe-parallel:`, and `next:` (a concrete task or file group, not just “continue development”). A local-only worktree name or a chat on one computer is not a claim the other agent can reliably discover. Push the first reviewable checkpoint early and another before long builds or other expensive steps. An incomplete checkpoint must be labeled WIP, with tests run/not run; do not put raw logs, credentials, or unrelated changes on the branch.

**If quota stops a local-only edit**, record `paused / local-only` in the shared handoff when possible. The second agent must keep the affected files reserved and pick an explicitly independent item, such as NavPilot layout/fixture tests while OpenPilot's on-road Qt widget files are reserved. If the reservation is unclear, review evidence or run read-only tests from a clean checkout; do not guess or clear it just because it is old. Release the reservation only when a patch/topic is published and picked up, the owner confirms the local diff is discarded, or the user explicitly authorizes taking over.

1. **Refresh before claiming, resuming or pushing.** Run `git fetch --prune origin`; read the current task ledger, branch-purpose notes, open PRs, and remote base/topic SHAs. Compare local changes and commits with the latest remote diff. If the work already landed, verify it and pick the next task instead of reimplementing it.
2. **Claim or take over one slice.** Record owner, target/base SHA, topic/head SHA, affected files, and state (`active`, `paused`, `review`, or `landed`). Leave an active, overlapping slice with its owner; the other agent can review it or pick independent work. If the owner is quota-paused, continue from the published topic and record the transfer before editing. If the latest diff is only local or branch ownership is unclear, do not overwrite or reconstruct it blindly.
3. **Review before trusting the handoff.** Compare code against the requested behavior and branch purpose; review the diff and rerun the smallest relevant tests. If both agents changed the same behavior, compare the patches and keep one coherent implementation with its tests. Record evidence for each rejected or deferred change.
4. **Checkpoint and land.** Commit a coherent increment, push the same topic branch, and verify the remote SHA. Handoff includes base/head, a short summary, exact tests and results, artifacts, blockers, and the next safe step. Land one tested slice at a time, with the owner's authorization and branch protections, by merging forward along `dev/NGP10` → `dev/EOP10` → `dev/01M` → `dev/02M` where applicable. Never rebase or force-push `dev/*`.
5. **Clean only after verification.** Confirm the target contains the changes, the remote SHA is still expected, and there are no unmerged commits, open PRs, or another agent's edits. Remove only the finished topic that you own; retain paused topics with useful work. For a PLP handoff, record both OpenPilot and NavPilot SHAs and which endpoint and fixture were verified.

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

## Handoff · 2026-12-20 UTC · Offline UI changes and reference captures

**Scope.** The application changes are local, uncommitted worktrees. Only this Markdown update belongs
on `docs/pilot-ui-drive-view-20261219`. Its previous head is `d6d66f003d530401e5ff74a11308424cb484fad2`
and its branch base is `c180a535295cfbc9065727a30ef956e928427f73`. Use the commit containing this
section as the document head. The 19 December review below describes the earlier UI.

### OpenPilot · local working copies

No open PRs were returned for openpilot, navpilot or nagasware at the last check. The NGP10 shared base
remained `c1042e1726e53f5ec392c22954e058c6a1c6e24f`. Only the three UI worktrees changed.
The application HEADs below are the actual bases, before local edits. No application commits were made.

| Upstream | Local worktree branch | Base and HEAD | Device target | Local patch SHA-256 prefix |
|---|---|---|---|---|
| dev/EOP10 | local/ui-expiry-EOP10 | `c180a535295cfbc9065727a30ef956e928427f73` | RK3588 1024×600 | `c54afd48ded0` |
| dev/01M | local/ui-expiry-01M | `89492c4c02b7fdec5a9bd2dbc4f31bd68dfeadbf` | RK3588 1024×600 | `e45dfa1876b2` |
| dev/02M | local/ui-expiry-02M | `e2325a9ebf724c054e9ae1e45f22a71aa6576de2` | RK3576 1600×600 | `f3aece26a217` |

Local work is in `/workspace/Pilot/changes/<branch>`. The corresponding complete patches are
`changes/patches/OpenPilot-<branch>-<base8>-local.patch`. Each applies independently to the given base.
The earlier freshness-only snapshots are intermediate versions. Do not stack them. Checked the patches
against clean copies of the changed files from each Git head, verified byte equality after applying and
checked reverse application in each worktree. Changes stay under `selfdrive/ui`.

- The EOP10 display helper gates by start frame, validity, liveness and local receipt age. Car and
  selfdrive status expire at 100 ms, model and radar at 500 ms. The HUD uses dashes for lost speed.
  Expired model geometry and its lead projection disappear. Radar loss leaves a fresh, unshortened path.
  The disengaged path is neutral, with an explicit badge separate from the personality control. Status loss
  clears green engagement styling. Replayed source timestamps need a shared clock for true end-to-end age.
- 01M and 02M Home use the last accessory report. Missing or malformed status is unknown. An explicit
  absent radar report needs zero installed and zero reporting. A partial count cannot identify a corner.
  The current publisher writes on change, so these labels are not a live heartbeat. No unconditional
  readiness claim remains. The old 02M card is still tested independently of the on-road screen.
- EOP10 retains its existing camera layout. No new side-view feature was added there. On 01M the matching
  side stream replaces the front video inside the 964×540 road area, without projecting front lanes over it.
  On 02M the 1540×540 road area remains centered at x=800. A 400×225 window sits at x=50 or 1150, y=337
  on the 1600×600 panel. It clears the turn HUD. The old fixed 520 px tab strip is no longer mounted on
  the road surface. Trip, accessory and maneuver data providers remain intact. Alerts render above video.
- The two UI branches read the existing `SideCamerasEnabled` preference on show. With a fresh single
  blinker, subscribe only to the matching `uvcd` BGR stream. A worker keeps one image. It checks the
  current selection, frame ID, format and monotonic timestamps. Expire at 250 ms, reject old frames after
  switching and keep front video with a no-video label on loss. Both blinkers, cancellation and stale car
  data return to the front view. Reverse retains the existing rear path. These are local display choices.
  The UI never enables cameras on a device. There is no NavPilot Reality View on any OpenPilot display.

### OpenPilot · test evidence and reproduction

Used an isolated Ubuntu 24.04 x86_64 container without networking, Qt 5.15, Xvfb and Mesa software GLES.
The test runs the branch OnroadWindow, synthetic cereal readers and VisionIPC servers. Gray bands are
the forward fixture, blue is left and magenta is right. No camera footage or vehicle logs were used.
The real source lists were compiled through the targeted Make wrapper described below. The unchanged
build-copy workaround for common/util.cc is still required here. Full SCons, translations, Android
deployment and target timing were not tested.

- EOP10 passed 15 on-road captures. 01M and 02M each passed 28 on-road captures plus two Home views.
  The 02M test also saved six standalone report-widget PNGs. Pixel checks cover car/model independence,
  invalid messages, radar loss, recovery, navigation, the engagement border, a synthetic full alert,
  left to right switching, stream loss, an old timestamp, recovery, both signals, stale car input,
  cancellation, disabled cameras and full alert priority over side video. Boundary checks cover 100/500 ms.
- In the prepared Pilot workspace, run `bash review/update-build.sh EOP10` and
  `bash review/buildside.sh 01M 02M`. From each local worktree run
  `python3 selfdrive/ui/tests/verify_ui_expiry.py <capture-dir> <width>` with the proper native width.
  Capture directories are under `/workspace/Pilot/review/native/after/EOP10` and
  `/workspace/Pilot/review/native/side/{01M,02M}`. The optional SCons target is
  `selfdrive/ui/tests/ui_expiry_snapshot`. Run only on a disconnected host under Xvfb with a temporary
  HOME and a dedicated `OPENPILOT_PREFIX=ui-expiry-<name>`. The fixture writes isolated Params.
- Selected Library PNGs use `OpenPilot-<branch>-<SoC>-<base8>-local-Qt-<size>-<scene>.png`.
  Compare car-stale, model-stale, all-stale and recovered. The 01M/02M sets also include left, right,
  drop, side-alert and home. SoC in a filename identifies the target, not the test host.

### Nagasware · reference only

`exo-elec/nagasware main d2deb2069392e90cb1f9c1531e91aa3ab074d0f7`. The shallow main checkout and
tag v0.44.2 showed no tracked PyQt panel .ui assets. No history reconstruction was attempted.
`pyqt5/main.py:190-222,448-458` lowers the road backdrop, then stacks bars and the selected center
page, warning borders and popups. The on-road mode requests a full-height page while also showing the
bars. `config/dark_style.qss` is referenced even though the documentation describes a light palette.
`src/ui/views/onroad_view.py:256-320,342-426` has two paths. A content layout can get a placeholder.
The independent panel path measured 400/600/400 px at x=100/500/1100, y=50, height 500. The YAML
500 px columns are different. Do not treat the geometry as proof of the deployed look.

The full import fails at `src/core/__init__.py:21` on hardware. The offline adapter aliases moved
vehicle/logger modules, supplies inert repositories and missing enums, and invokes the original
OnroadView panel setup. Missing .ui files trigger widget fallbacks. The time fallback returns before
creating its timer. The Library PNGs `Nagasware-d2deb206-fallback-*.png` document only this path.
Obtain the matching panel assets or a verified build before further visual matching.

### NavPilot · BYD center infotainment only

`exo-elec/navpilot master 387ae6527bb2e91aeecafc142b8712ada73f9ea8` (4.1.0+1). Also checked the
newer topic `6c189d7d61576016e866b9d20de8018231f8705a` for overlapping work. Its route preview
and capture test changes are separate. The baseline uses master. No APK, signed release, workflow
artifact or attached SM6225 unit was available for a build match. The scene is still painted by
`RealityViewCanvas` using CustomPaint. `OsmMapScreen` composes StatusIsland, CockpitHeroCluster
and the split Reality view. Keep the existing navigation layout. Any future display-only renderer
belongs inside that client surface. The map and the time-bounded perception scene have separate
lifetimes. No new renderer, BLE traffic, control dependency or application design was introduced.

Flutter 3.47.9 and Dart 3.13.7 ran master test cases 01, 02, 03, 04, 11, 18 and 19. All seven passed.
The path package `src/packages/pgw_sdk` was missing. In an isolated archive only, used the official
pub.dev 1.0.1 package at that path and adjusted the test-only font path to the SDK. The application
Dart sources and pubspec.lock match master byte for byte. `flutter pub get --enforce-lockfile` passed.
Run `bash review/mobile/capture.sh` from Pilot for the same offline Flutter tests. The location plugin
reported MissingPluginException on the host. No location or real BLE evidence is implied. The Library
PNGs prefixed `NavPilot-BYD-infotainment-387ae652-Flutter-fixture-` show IdleMap and Cockpit at
1280×720 and SplitReality at 1920×720. These are RHD test viewports with generated tiles and telemetry.
The on-screen LIVE/3D wording comes from that UI. Physical panel size and orientation remain unknown.

### Next checks on an authorized bench

Verify camera mapping, mirroring and field of view, left/right and reverse arbitration, disconnects,
real frame age, reconnect and alert visibility. Measure UI p95/p99 latency, drops, thermal load and
ADAS deadlines on each RK target. Verify the SM6225 app build, physical viewport, Android location,
BLE concurrency and CarPlay separately. No road-readiness conclusion follows from these captures.

## Handoff · 2026-12-19 UTC · Native Qt review and NavPilot Drive View

**Decision pending owner review.** Keep the OpenPilot UI independent. Treat Drive View as a read-only
subscriber with its own rendering budget. No renderer was installed, no vehicle was connected and no
application changes are included.

### Source and scope

The documentation topic is `docs/pilot-ui-drive-view-20261219`, based on `dev/EOP10`. The table records the
fetched source heads, before the documentation commit. All five review worktrees were clean. No open PR was
returned for either repository. The NGP10 → EOP10 → 01M → 02M history was linear at these heads.

| Source | Reviewed head | Scope |
|---|---|---|
| openpilot dev/NGP10 | `c1042e1726e53f5ec392c22954e058c6a1c6e24f` | Shared logic baseline, comma 3. Source comparison only |
| openpilot dev/EOP10 | `c180a535295cfbc9065727a30ef956e928427f73` | Review base, RK3588, stock 1024×600 layout, device-side PLP |
| openpilot dev/01M | `89492c4c02b7fdec5a9bd2dbc4f31bd68dfeadbf` | RK3588, 1024×600 ambidextrous UI |
| openpilot dev/02M | `e2325a9ebf724c054e9ae1e45f22a71aa6576de2` | RK3576, 1600×600 wide UI |
| navpilot master | `387ae6527bb2e91aeecafc142b8712ada73f9ea8` | Flutter client and PLP registry, source review only |

### What rendered and what failed

- Compiled the native C++ Qt 5.15 Widgets sources in isolated copies on Ubuntu 24.04 x86_64. Used the branch
  source lists and display defines in `selfdrive/ui/SConscript:20,76-82` and `common/build_profile.py`, a small
  Make wrapper, GCC, moc, rcc, Cap'n Proto and pinned msgq `0e1ec5eb`. The build copy reordered the named `tm`
  initializers in `common/util.cc:317` for GCC without changing their values. This was a targeted native build.
  Full SCons, translations and deployment remain untested.
- Settings used `selfdrive/ui/tests/ui_snapshot.cc` offscreen with synthetic telemetry. Bare invocation raised
  a Cap'n Proto DEVICE_STATE union error. Feed a typed deviceState before first paint. For 01M and 02M Home and
  Quick Controls the local harness seeded that event before constructing the widgets. Include
  `selfdrive/selfdrived/alerts_offroad.json` or the sparse build can crash at
  `qt/widgets/offroad_alerts.cc:75,114`.
- On-road used each branch's real `OnroadWindow` with Qt/Xvfb, Mesa llvmpipe GLES 3.2, synthetic NV12 gray
  bands through VisionIPC and in-memory cereal readers. The 02M `--wide-cockpit` option draws a road
  placeholder at `tests/ui_snapshot.cc:81-99` and was excluded from the comparison. No camera footage, vehicle
  logs or driver data were used.
- Same test for each branch. Disengaged, 72 km/h, set speed 85, limit 80, straight lanes, lead at 32 m and a
  synthetic turn in 350 m. Keep supplying the camera fixture, advance SubMaster time by two seconds without new
  messages, and refresh the view. **All three failed the freshness check.** carState and modelV2 reported dead.
  The lead marker disappeared, but speed, set speed, limit, lane lines and green path remained. This isolates
  widget behavior with a fixed UI scene. It does not exercise the full process watchdog or prove what the
  vehicle does.
- EOP10 retains its Settings sidebar. 01M shows six categories in one column and replaces the on-road wheel
  with a personality badge. 02M shows two columns, with a 520 px right dock on-road. In the captured 1600×600
  frame the 30 px border leaves a 1020×540 camera area and a 520×540 dock. Speed is centered on the camera. The
  bright dock draws the eye even without data. Rear camera chips are labels, not actions
  (`onroad_home.cc:162-171`).
- Keep one light palette. Against white, primary text is 15.85:1, muted text 5.41:1, action blue 5.38:1,
  warning 3.92:1 and neutral 2.86:1 (computed from `qt/palette.h:25-47`). Use dark text with status icons,
  especially for small warnings and unknown values. Video contrast varies. Backlight dimming cannot be inferred
  from PNGs. The hardware call is commented out at `selfdrive/ui/ui.cc:226`. Confirm the actual HAL path,
  sunlight, night glare and left/right-hand reach on the panels. There is one symmetric layout, no separate
  mirrored capture.

### Three changes to test in order

1. **Expire by source.** Under `selfdrive/ui/qt/`, compare EOP10 `onroad/hud.cc:18,68`,
   `onroad/model.cc:19-28,52,173` and `onroad/bev_widget.cc:34-44`. Frame since start alone does not guarantee
   freshness. Require alive, valid, bounded age and valid geometry. Clear expired speed to a dash, hide old
   paths and navigation, and add an explicit unavailable state. Test missing, invalid, delayed and recovered
   messages separately. Put shared checks in the earliest branch that owns each input.
2. **Separate engagement from personality.** The path color follows throttle permission. A green path with a
   disengaged border and AGGR label can be misread. Reserve an unambiguous shape and short text for engagement,
   with a neutral path while disengaged. Preserve alert priority. See `onroad/model.cc:157-181` and 01M
   `onroad/buttons.cc:36-73`. Keep layout changes on UI branches.
3. **Separate unknown from confirmed absent.** 01M `home.cc:597-611,1014` and 02M `home.cc:598-612,1042` can
   show unconditional readiness. 02M `onroad/onroad_home.cc:315-375` defaults missing accessory data to not
   installed and can retain old guidance. Use waiting, unavailable, absent and fresh states. Show no unverified
   readiness or clearance. Reduce inactive dock contrast and distinguish labels from touch controls. Verify the
   48 px Back control and shade gestures from both seats.

### Drive View proposal · no implementation

```text
OpenPilot read-only cereal subscriber
    -> time alignment, source health, ego-frame conversion, latest complete snapshot
    -> bounded low-priority publisher -> PLP v5 BLE -> NavPilot session and age checks
    -> fresh scene cache -> independent 3D surface beside the map or Canvas fallback
```

**Source inventory.** `selfdrive/modeld/fill_model_msg.py:82-117,184` and `modeld.py:685-687` provide position,
lane and road-edge polylines, uncertainty, frame identity and camera odometry.
`selfdrive/locationd/locationd.py:337` publishes livePose. `exopilot/system/radar4d/radar4d.py:81-106`
publishes tracks and source coverage. Check `cereal/custom.capnp:1320-1357` for IDs, polar bearings,
dimensions, source and confidence. `exopilot/selfdrive/gridd/occupancy.py:851-856` and
`surfaced/surfaced.py:834` supply gridObjects and drivableArea when active. These are candidate inputs, not
proof of live coverage. Align logMonoTime and timestampEof, account for source age, and convert positive-left
radar bearing into forward/right metres exactly once. Validate sign, sensor pose, units, confidence scale and
identity before fusion. Do not infer clear space from missing coverage.

**Transport gap.** Both registries define device-to-phone perception.scene (5,4). EOP10
`system/bluetoothd/bluetoothd.py:159-165` advertises perception. `plp_gatt.py:193-196` delegates to
`exopilot/system/plp/companion.py:651-658`, which negotiates and serializes arbitrary JSON on the realtime
channel. No periodic production caller was found. `system/bluetoothd/plp_session.py:146,184,271,295` sends
other messages. An active registry entry and the 10–20 Hz Canvas comment establish neither live cadence nor
payload size.

NavPilot `src/lib/src/protocol/client.dart:383-385,584-588` forwards the scene.
`perception_scene_model.dart:63-83,112-152` reads actors (id, kind, x, y, vRel, lead, alert), curvature, speed
limit, lane probabilities and optional lead distance. Timestamp is receipt wall time, missing lane confidence
defaults to 1 and unknown actor types can become cars. `features/cockpit/reality_view_canvas.dart:741-837`
constructs perspective road geometry. Explicit sampled edges, coverage, source time, sequence, per-track age
and confidence need an agreed contract. Never represent a guessed road or actor as a measurement.

**Budget.** In-memory Python sender and receiving PLP session, compact JSON, payload CRC on, 512 B frame
payload, 24 B framing per frame. The synthetic eight-actor sample used 738 B JSON and 786 B across two frames.
Per-frame splitting at ATT MTU minus three yielded 40/5/5/3 chunks for MTU 23/185/247/517. At MTU 247 and 10 Hz
that is 7,860 B/s PLP or 8,010 B/s with ATT headers alone. Sender thread p95 was 238 µs over 500 x86 samples
after warm-up, excluding radio and display. A paused sender accepted 64 frames and dropped 36 of 100. Real BLE
timing and capacity are unknown.

For comparison only, negotiate a versioned compact snapshot before changing the JSON contract. Budget 32 B for
version, epoch, sequence, time, age, coverage, scales and counts, 8 × 12 B for session-local tracked actors and
5 × 8 × 2 B for lateral offsets on fixed forward samples (path, two boundaries, two edges). Total 208 B payload
plus 24 B framing fits one MTU 247 notification, or 2,350 B/s including ATT at 10 Hz. Reserve invalid
sentinels, bound quantization error, and fall back to JSON or unavailable on incompatible peers. No video, raw
sensor data, tensors or weights.

**Isolation and lifecycle.** Start at 5 Hz, evaluate 10 Hz, render independently at up to 30 fps. Use one
replaceable complete snapshot upstream of fragmentation. Skip publishing under pressure, avoid preempting
alerts and telemetry, and never block ADAS. Reject duplicate, partial, old or out-of-order scenes. Estimate
clock offset with uncertainty, carry source age and track elapsed time locally. Initially test expiry after
three source periods capped at 500 ms. Invalidate immediately on link loss, pause or permission loss. On resume
or reconnect reset epoch and IDs, renegotiate and wait for a full fresh scene. No scene-to-control callbacks.

**Renderer decision.** Keep the existing Qt5 QOpenGLWidget/GLES camera and QPainter overlays on the RK boards.
A small mesh pass there minimizes framework changes but shares ADAS resources. Qt Quick 3D would introduce a
separate scene graph and version/embedding work. For SM6225, evaluate native Filament Android plus glTF first
after approval, in a Flutter platform view with a dedicated surface. Compare texture composition if map
overlays, resizing or CarPlay surface ordering fail. Retain Canvas as fallback. Godot adds an engine lifecycle
and integration footprint. This is semantic geometry. Tesla's [release notes as
transcribed](https://tesla-info.com/release/2026.44.25.8) describe a generative virtual camera. A [public
account of the model](https://www.teslarati.com/tesla-fsd-v15s-reality-drive-one-complaint-musk-solution/)
describes a separate roughly 1B diffusion model sharing encoder features. Exact architecture, weights and
measured end-to-end latency are unverified. Keep any learned view research offline on authorized, calibrated
multi-camera replay.

**Next gate.** Review the schema and stale-state policy before implementation. Compare identical read-only
replay with display disabled, Canvas, candidate native surface, then map and CarPlay together. Confirm SM6225
SKU, Adreno driver and clocks on the unit. At up to 720p test a 33.3 ms frame budget, p95/p99 frame pacing,
missed frames, scene-to-pixel age, CPU/GPU, peak RAM, thermal throttling and reconnect behavior. Repeat
baseline and load tests with CornerPilot and OBD2 sharing the adapter, recording notification counts, loss,
jitter and alert delay. Compare RK3588/G610 and RK3576/G52 with and without rendering for ADAS latency and
deadline misses. Reject retained stale geometry, increased deadline misses or interference with alerts. No
Android, Mali, RF, touch or thermal results are claimed.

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
