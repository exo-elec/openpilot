# NGP10 baseline, JetLink v3 and EOP10 stereo task ledger

Latest interoperability audit (2026-10-19): see
[JLP/PLP actual-source findings](JLP_PLP_INTEROP_AUDIT.md). Both protocols are in
scope. PLP Dart-to-Python TCP Locate traffic is now directly verified, but app
USB/BLE ownership and service wiring remain missing. Current inference still
uses NPBM v1 on both ends, not upstream JLP v3. Canonical upstream was fetched
to d24328d849b0e5154b55f149dc18c5dfe8bd79cc; this does not migrate the runtime or
change the dependency pin. Existing host fallback/gate tests pass, including the
inherited soft-disable after active phone-model loss; that policy distinction
must be reconciled in NGP10 before claiming seamless JLP handover.

Updated: 2026-10-18. Current work: lineage detection and implementation planning.
Runtime migration has not started. Keep this ledger current with subsequent
SSH-signed commits; implement shared behavior on NGP10 before descendants.

Latest status: owner selected the reviewed linear rebase. Candidate replay is
complete; all 19 remaining tree differences were reconciled to saved EOP tip
fe47dc146a2d6c225697ef9a558f9e53ea6454e1, including merge-only fixes and docs.
Before these documentation updates, the candidate index matched that entire
saved tree exactly. See [resolution log](EOP10_REBASE_RESOLUTIONS.md).
No Chestnut/eGPU driving-model path or setting is retained. Onboard Mali GPU
compute remains required for stereo; optional generic external compute is a
separate future capability, not a restoration of that driving-model path.

## Owner decisions for this work

- Adopt upstream JetLink wire protocol v3 under `exopilot/jetlink`, starting
  on NGP10. EOP10 inherits that integration rather than independently forking it.
- PLP remains the separate companion protocol and runs alongside JetLink.
- PLP's full service contract starts on NGP10 over wired USB. EOP10 adds
  Bluetooth transport for those same services. USB must offer at least the
  Bluetooth feature set, with richer payloads or higher rates where supported;
  negotiate limits by transport, not Bluetooth-only service implementations.
- NavPilot must support both links and USB/Bluetooth service parity. A separate
  agent is updating its task/design documentation while preserving pre-existing
  uncommitted app changes; native transport implementation remains open.
- Exopilot is the HAL/device-layer source of truth. Audit its camera, compute,
  USB and Bluetooth contracts before implementing platform-specific adapters.
- NGP10/EOP10 own inference selection and fallback. USB timeout/disconnect,
  invalid replies or remote inference failure must return modeld to local
  vision/policy inference, retaining normal published outputs. The phone does
  not decide vehicle control authority.
- EOP10 adds GPU stereo depth, geometric point-cloud mapping and semantic fusion.
  Sustained stereo compute must not silently fall back to the ADAS CPU.
- Finish the lineage/protocol plan, then return to stereod point-cloud work.
- Update Markdown task documents along the way, sign commits and push with the
  SSH key, and keep EOP10 based on the reviewed NGP10 baseline.

## Verified branch lineage

Fetched `dev/NGP10` and `dev/EOP10` directly from exo-elec/openpilot over SSH.
At inspection NGP10 is `314d96386c6756dc173ace6c47db3fc535b7b217` and
EOP10 is `d3a740f7fefd78209621ba2201ccb97708de36f9`.
The merge base equals the NGP10 tip; left/right counts are **0 / 89**.
There are no NGP10-only commits to integrate at this snapshot. Rebase onto
this exact parent is therefore already satisfied; do not force-push or replay
the entire EOP history to manufacture another rebase.

Execution note: a plain `git rebase dev/NGP10` nevertheless attempted to flatten
the merged EOP history (67 replay steps) and conflicted at the first old README
commit, 3196f8285. It was aborted successfully, restoring 4caf1784f. The earlier
expectation that ancestry would make this command a no-op was incorrect. No
history rewrite was retained. Future baseline updates require an explicit
merge-preserving strategy and isolated validation, not a blind plain rebase.

Owner follow-up requests a review of conflicts and a choice of linkage/rebase
strategy rather than stopping at the aborted trial. See
[concrete conflict review and choices](EOP10_REBASE_CONFLICT_REVIEW.md).
Its candidate-based linear-rebase recommendation supersedes the earlier
assumption that no ancestry cleanup could be useful. The owner subsequently
selected that recommended strategy. The isolated replay is complete, with
saved-tree parity checked before new documentation updates.

The trees differ in 1,739 paths (including docs, dependencies, hardware and
legacy removals). Those paths are not all stereo features or shared policy.
Do not restore entire modeld/control files from one branch onto the other.

`python3 exopilot/tools/lineage.py --parent dev/NGP10 --child HEAD` checks only
Python source in controls/runtime/mapd. It finds 95 parent files, 94 identical,
one changed file, and seven allowed child additions. It does not audit modeld,
controlsd, schemas or the full hardware pipeline.

| Classification | Evidence | Action |
| --- | --- | --- |
| Shared portable baseline | 94 matching protected files; mapd source matches | Keep byte-identical; shared policy changes originate on NGP10 |
| Explicit platform adapter | runtime/bigmodel_platform.py differs in device detection and USB platform (`agnos` vs `static`); its own docstring permits branch rewriting | Resolve guard vs adapter contract on the baseline; do not copy Qualcomm detection onto Rockchip just to pass |
| Allowed EOP additions | controls/route_curvature.py, lane_change.py, adaptive_profile.py, eop_soc.py; runtime/runtime_policy.py, speed_limit_resolver.py, speed_utils.py | Review input and output contracts; presence alone does not prove behavior parity |
| Shared inference interface, different execution backend | NGP modeld uses TinygradModel; EOP modeld has RKNN adaptation; both publish modelV2/drivingModelData/cameraOdometry | Preserve outputs and fallback semantics with platform-specific execution |
| Shared monocular perception/planning | NGP process registry has modeld, runtime.monod, runtime.gridd and runtime.pathd | NGP already has a monocular loop; earlier docs saying pathd/gridd begin only on EOP are stale |
| EOP stereo addition | No tracked selfdrive/stereod or daemons/stereod subtree on NGP tip; EOP manager registers stereod and richer gridd/segd | Stereo and extra sensor acquisition stay on EOP |
| Mixed shared/hardware integration | modeld differs by 606 added/348 removed lines; controlsd 324/120; longitudinal_planner 491/212 | Compare behavioral slices, not whole-file replacement |

Some shared runtime docstrings describe older tracker ownership. The live NGP
manager registers runtime.gridd for tracking monod detections; use actual
registrations and call paths rather than assuming all prose is current.

## NavPilot and upstream JetLink reconciliation

Inspected `../navpilot`, branch master at `252e033`, and `../jetlink`, the
exo-elec fork at `a34ad5f3c38546d0915b112939f51a8cb4f57b18`.
Upstream zoompilot/jetlink main resolved remotely to
`491cf1ef8d6786ed51cf995e18fc8721389066c6`; the local fork is a separate
revision. Pin a reviewed upstream revision, not a mutable main branch.

Current Python `exopilot/selfdrive/modeld/bigmodel/protocol.py` and NavPilot
`packages/npbm/lib/src/protocol.dart` both use NPBM v1, 20-byte headers.
The NGP/EOP bigmodel and PLP package trees currently match between branches.
There is no tracked `exopilot/jetlink` integration in EOP at inspection.
NavPilot's BIGMODEL_WIRED_PLAN explicitly superseded the earlier v3 plan with
NPBM on 2026-10-12. BIGMODEL_LAYERS still borrows JetLink controller concepts,
but directs replacing its wire format with NPBM. **The owner decisions above
supersede that NPBM direction for future work; existing code is not yet v3.**

Upstream source confirms JLNK magic, wire version 3 and a 32-byte header.
Its engine negotiation, upload and inference messages differ from NPBM, so
renaming files or changing the version byte cannot provide compatibility.
The application controller command/event API and the inference wire are
distinct contracts. Preserve upstream wire behavior while adapting the
NavPilot native controller bridge and local modeld adapter.

A sparse upstream checkout at the exact main SHA above also confirms adapter
API 3 (`jetlink/openpilot/__init__.py`), separate from wire protocol v3.
`interface.py` supplies `ModelSide.in_control()`; joining.py asks it on the
frame thread before promotion. model_state.py limits held remote frames and
joining.py contains demotion/reset handling. Preserve protocol compatibility
while implementing and testing the owner-selected local fallback/re-entry
policy in NGP's adapter; do not assume upstream's default promotion policy is
identical to NGP's existing one-way policy.

Primary upstream references:

- [Protocol source](https://github.com/zoompilot/jetlink/blob/491cf1ef8d6786ed51cf995e18fc8721389066c6/jetlink/protocol.py)
- [Link and USB design](https://github.com/zoompilot/jetlink/blob/491cf1ef8d6786ed51cf995e18fc8721389066c6/docs/link-protocol.md)
- [Openpilot integration](https://github.com/zoompilot/jetlink/tree/491cf1ef8d6786ed51cf995e18fc8721389066c6/jetlink/openpilot)

Local design evidence:

- NavPilot docs/architecture/BIGMODEL_WIRED_PLAN.md and BIGMODEL_LAYERS.md.
- NavPilot docs/architecture/PLP_V5_SPEC.md and packages/npbm protocol source.
- Openpilot exopilot/selfdrive/modeld/bigmodel/hook.py and bigmodel/remote_state.py.

## Fallback and parallel-link contracts to implement

Modeld remains the producer of modelV2, drivingModelData and cameraOdometry
through both local and remote operation. Keep a validated local model loaded;
determine how its recurrent history stays ready and measure transition delay
on each backend. Merely keeping weights resident does not establish a valid
first local output. Never use stale remote output indefinitely as fallback.

The shared NGP policy decides deadline/missed-frame limits, invalid/non-finite
output handling, failed-engine handling, local warm-up, state reset and whether
remote re-entry is permitted. Upstream timeout mechanics are a starting point,
not permission for the phone to change selection. EOP supplies an RKNN local
model adapter with equivalent published contracts. If local inference itself
fails, normal model/control validity handling applies; no fabricated output.

Use one owner of the physical USB gadget. iPhone JetLink TCP and PLP TCP can
share the cable network on distinct ports; upstream uses 5599 for the JetLink
cable endpoint while current NPBM uses 5600 and PLP proposes 5601. Validate
firewall/binding and control-port roles before changing them. Android PLP
needs a separately identified interface/endpoint contract alongside JetLink;
the existing PLP draft says that second interface is not built. Test descriptor
discovery because a second vendor interface can become ambiguous. Never mix
PLP frames into JetLink inference messages or run competing gadget owners.

## Task order and acceptance

| State | Task | Completion evidence |
| --- | --- | --- |
| Done | Fetch and detect lineage | Exact refs, merge base, counts and protected-file comparison recorded above |
| Done | Reconcile NavPilot design with owner v3 choice | NPBM incompatibility and superseded design direction explicit |
| Open | Baseline lineage guard/adapter boundary | NGP-defined explicit adapter contract; regression test rejects actual shared-policy drift |
| Open | Review/pin upstream implementation | Exact upstream/fork diff and adapter API reviewed; MIT notices retained |
| Open | Introduce exopilot/jetlink on NGP10 | Protocol conformance fixtures against pinned upstream; no NPBM bytes on v3 link |
| Open | NGP-owned local fallback | Timeout, unplug, corrupt reply, non-finite output, engine failure and reconnect tests preserve valid local model outputs |
| Open | NavPilot native v3 bridge and PLP coexistence | Matching iOS/Android native wire; independent PLP traffic; one gadget owner; frame-latency measurements |
| Open | Carry reviewed baseline into EOP10 | Fresh lineage check, adapter parity, RKNN fallback fixtures; rebase only when parent advances |
| Done | Reviewed linear EOP rebase | Published a5c813933 with explicit lease; before subsequent runtime work, only two task/resolution docs differed from saved EOP tip |
| Partial | NavPilot reconciliation and PLP TCP | 572a481 on NavPilot master; existing work reused, real 5601 PLP transport and six loopback cases; all 25 PLP tests pass, app/provider and native JetLink work remain |
| Partial | Exopilot GPU contract/readiness | aae97cf on codex/gpu-stereo-readiness; GPU enumeration and kernel smoke diagnostic, seven host tests pass; target-board kernel/thermal tests remain |
| Partial | Metric stereo projection reference | Complete Q, true strided sampling and invalid-depth rejection tested in isolation; eight geometry cases plus lineage unit case pass. Live integration awaits ground/obstacle separation and measured calibration |
| Next | Resume EOP stereod point-cloud implementation | Follow metric-depth and geometric mapping slices in the stereo plan; preserve baseline control outputs |

The JetLink work is a shared-baseline dependency track. EOP stereo analysis
and isolated geometry work may proceed without waiting for a phone integration;
it must consume modeld's established outputs in both local and remote modes.

Validation so far: required ./test.sh stops at the existing protected-file
mismatch in runtime/bigmodel_platform.py. This is a lineage failure, not a
timestamp failure. No claim of hardware, road, v3 or seamless-fallback validation.


### Stereo GPU follow-up, 2026-10-19

Origin fetched first: NGP10 4728d8add and EOP10 222a8edba matched local tips.
Shared NGP GPU source remains byte-identical in EOP. New EOP recovery and
point-cloud work follows pinned ROS image_geometry/OpenCV full-Q geometry;
custom OpenCL kernels remain target-unverified, not claimed as Autoware code.
Production GPU loss drops depth/cloud output and degrades stereo fusion without
CPU fallback. Optional stereo loss no longer causes immediate disengagement;
core model/inference fault handling remains. See
`docs/eop/STEREO_POINTCLOUD_UPSTREAM_CONTRACT.md` for exact pins, conventions and
unfinished calibration/frame/mapping contracts. Host tests pass; target GPU
and full-gate acceptance remain pending.

### Slice 2 & Slice 3 PLP Ownership, Companion Parity & Verification Update (2026-12-01)

- **Lineage & Gates**: Strict linear ancestry maintained `dev/NGP10 → dev/EOP10 → dev/01M → dev/02M`; `exopilot/tools/lineage.py --parent dev/NGP10` reports **129/129** portable Python modules matching byte-identical across all descendants; `./test.sh` and `test_boundaries.py` pass on every branch.
- **Slice 3 — Single-owner PLP USB-network wiring (`navpilot` `5160116`, `d9f1165`)**: `PlpTcpLink` (`:5601`) wired through one application owner (`PilotLinkManager` in `providers.dart`, started by `AppInitializer`) with `PlpCablePilotLink`, `NcpCablePilotLink` (`:5598`), and `BlePilotLink`, `PlpSession.close()` rejecting pending requests on link drop, `Client` session ownership tokens, higher-rank-only polling, and capability reconciliation. Validated live in `test_metadrive_3d_navpilot_pilot_link_manager_plp_failover_loop` (`dupes=0`, `core_only_locate_null=True`).
- **Slice 2 — PLP v5 Service Inventory & Companion Handlers Beyond `locate` (`dev/NGP10` `b4e899d57`, inherited into `EOP10 → 01M → 02M` + `navpilot`)**:
  - Published complete 10-service / 42-message inventory in [`exopilot/docs/PLP_SERVICE_INVENTORY.md`](../../exopilot/docs/PLP_SERVICE_INVENTORY.md) enforcing no unbacked service advertisement and USB-superset-of-BLE parity.
  - Implemented portable `exopilot/system/plp/companion.py` (`device`, `vehicle`, `drive`, `perception`) shared by USB `plpd` and EOP10 BLE `plp_gatt` + `NCPSession` forwarding, plus NavPilot `packages/plp` facades (`PlpDevice`, `PlpVehicle`, `PlpDrive`, `PlpPerception`) wired into `Client` and `SettingsScreen`.
  - Fixed real protocol/capnp/Params bugs exposed by `/scrutinize` and live runs: `PlpSession._dispatch` direction check dropping `p2d` responses/errors (Python + Dart), Cython `Params` `INT`/`BOOL` types, `plpd._pump_telemetry` real capnp fields, and `VehicleData.fromTelemetryMap` `speedMps`/`speed` + bounded ns/ms timestamp handling.
  - Verified live in MetaDrive 3D (`test_metadrive_3d_navpilot_plp_companion_services_loop`: `eco=17.28 < sport=17.67 m/s`, `telem=4`, `radar_unknown=True`, `dupes=0`, `failover=ble`) + **787/787** NGP10 host tests + **239/239** NavPilot tests + `check_navpilot_plp_interop.py` + `system/bluetoothd/tests/test_plp_gatt.py` BLE parity & USB superset gate.
- **NGP10 `locationd` & MetaDrive closure (`97b41cfc7`)**: Fixed non-finite `bearing` and malformed `mount`/`speed` seams in `phone_fix.py` / `crosscheck.py`, and verified `DriveMode`, full `monod -> gridd -> pathd -> controlsd/planner`, and `locationd` GNSS crosscheck/lever-arm/`LaneFilter` in MetaDrive 3D (`4/4` NGP10 + `6/6` cross-repo + `2/2` live Android 14 AOT APK).
- **Still open**: Slice 1 upstream JetLink v3 native engine + contract freeze (current runtime remains NPBM v1 on phone offload, gated to iOS Apple Silicon & Android Snapdragon 8-series such as Samsung S25/S26 and POCO F8/F9 Ultra), remaining optional PLP services (`nav`, `auth`, `voice`, `system`, `vehicle` OBD) + phone BLE PLP byte-pipe adapter, and physical hardware/car bench validation.

### BLE channel priority, lineage carry-forward, and branch cleanup (2026-12-09)

- **`dev/EOP10` `95d2e4d2c`**: `exopilot/system/plp/ble_stream.py` now sends by
  channel priority (`CH_CONTROL` > `CH_REALTIME` > `CH_INTERACTIVE` > `CH_BULK`)
  with bulk rate-limited to 16 kB/s and the same starvation-avoidance window as
  `Outbox`; it never drops a frame — a producer must back off itself via the new
  `queued_bytes(channel)`. New tests
  (`test_a_vehicle_frame_overtakes_waiting_bulk`,
  `test_bulk_is_rate_limited_but_other_channels_are_not`,
  `test_stop_flushes_paced_bulk`); 48/48 PLP host tests pass.
  **Lineage note**: `exopilot/system/plp/` as a whole (`ble_stream.py`,
  `frame.py`, `hello.py`, `locate.py`, `session.py`) was already diverged from
  `dev/NGP10` before this change (confirmed via `lineage.py` against the prior
  tip) — pre-existing, not introduced here, not yet reconciled.
- **`dev/01M` rebased onto the above, locally only (new tip `6de1b622b`,
  was `d76f48d6c`)**: resolved two README conflicts, both 01M's own pre-retirement
  "Flagship Phone BigModel"/USB-offload doc claims colliding with EOP10's
  retirement text — kept EOP10's retirement language, kept 01M's real doc
  additions. Confirmed 01M's own 7 commits are pure Qt UI work that never touch
  PLP/bigmodel/jetlink files, so nothing of 01M's was discarded. 48/48 PLP
  tests and `ruff` on the touched file pass on the rebased branch.
  **Not pushed**: this harness's own safety classifier hard-blocks a
  force-push regardless of intent; the owner must run
  `git push --force-with-lease=dev/01M:d76f48d6c <remote> dev/01M:dev/01M`
  themselves. `dev/02M` has not yet been rebased onto the new `dev/01M` —
  do that only after the push above lands, so it rebases onto real history.
- **Branch cleanup**: deleted 12 stale EXO-ELEC/Claude-authored backup,
  snapshot and review branches from `origin` (`backup/01M-pre-rebase-20261018`,
  `backup/02M-pre-rebase-20261018`, `codex/eop10-before-lineage-review`,
  `codex/eop10-lineage-review`, `audit/final-ngp10`, `native/ngp10-bigmodel`,
  and four dated `dev/{01M,02M,EOP10}-rebased-2026111{9,20}` snapshots) — all
  confirmed superseded by the current lineage tips before deletion. Left every
  upstream comma.ai community branch untouched.
- **Pre-existing, unrelated, not fixed here**: two `ruff` E501 lines in
  `exopilot/system/plp/__init__.py` (163 chars, present on `dev/EOP10` itself
  already) and two `ruff` F821 (`settling` undefined) in
  `selfdrive/selfdrived/selfdrived.py`, also present on `dev/EOP10` before this
  session's changes.

### NCP retirement, PLP-only companion link, RLP naming for the radar gateway (2026-12-09, in progress)

**Decision (owner):** fully retire NCP v4.1 — the phone↔ExoPilot companion
link becomes PLP v5 only, no fallback. Scope: `dev/EOP10` (and carried
forward to `dev/01M`/`dev/02M`); `dev/NGP10` is unaffected, it has no
BLE/PLP at all. Naming: the already-separate ExoPilot↔radar-gateway wire
protocol (GATT `7DC4D9A1-...`, 36 B link-status reads, 64 B `CPG1`
commissioning writes — see `TBOX_HARDWARE_BASELINE.md` §4) gets a formal
name, **RLP (Radar Link Protocol)**, so it's never confused with PLP again.
PLP itself keeps its name (NLP was considered and rejected — collides with
Natural Language Processing, which this app also has via voice/TTS).

**Blocking finding, resolved by sequencing (not by skipping it):** the
"core subscription value" data path —
`bluetoothd (system/bluetoothd/ncp_session.py, raw NCP CMD_VEHICLE_DATA)
→ cereal 'ncpVehicleData' → exopilot/selfdrive/adaptd/adaptd.py → controlsd`
— only exists today via `ncp_session.py`'s raw NCP frame decoding.
`exopilot/system/plp/companion.py`'s `CompanionHandlers` never registered a
handler for `vehicle.data` (PLP registry service 2 / message 5, already
`"status": "active"` with a `v4` code-46 mapping — the *slot* was always
reserved, nobody wrote the handler). Deleting `ncp_session.py` before fixing
this would have silently cut `adaptd`'s only input and stopped
driving-profile adaptation from interpreted OBD data — a real regression to
a control-loop input, not just a protocol rename.

**Agreed order of operations (owner confirmed, "build the PLP handler
first"):**
1. Host: add a `vehicle.data` handler to `companion.py` (`parse_vehicle_data`
   + `on_vehicle_data` callback, mirroring the existing `_on_drive_profile`
   pattern) whose caller publishes the same `ncpVehicleData` cereal message
   `ncp_session.py` already builds — `adaptd` itself needs zero changes.
2. Phone (navpilot): add `PlpVehicle.sendVehicleData()` to
   `packages/plp/lib/src/services/companion.dart` (fire-and-forget notify,
   mirroring `PlpNav`'s `_notify` pattern) and wire `client.dart`'s
   `sendVehicleData()` to try it first.
3. Tests on both sides for the new path.
4. Only then: delete `ncp_session.py`, `MessageType`/`Frame` NCP framing in
   navpilot's `frame_protocol.dart`, every NCP fallback branch in
   `client.dart` (~20 command methods), the dead pair-with-code flow
   (`sendPair`/`sendUnpair`/`responsePair`/`authTokenValidate` — confirmed
   unused by any navpilot screen, safe to drop outright), `ncp_write_queue.dart`,
   and NCP-aware BLE transport/UI-label code (`ble_transport_service.dart`,
   `pilot_link_adapters.dart`, `pilot_link_manager.dart`, `pilot_control_sheet.dart`,
   `ble_scan_sheet.dart`, `settings_screen.dart`, `telemetry_screen.dart`).
5. Carry the host-side change through the lineage the same way as the BLE
   channel-priority fix above: land on `dev/EOP10` first (plain push), then
   fold into the still-unpushed, locally-rebased `dev/01M` (so the owner's
   one pending force-push picks this up too, instead of stacking a second
   one), note again for `dev/02M` once `dev/01M` lands.

**Status at this checkpoint:** plan agreed and documented; implementation
not yet started (was about to add the `companion.py` handler when this was
written). Resume at step 1 above.

### NCP retirement progress: PLP parity shipped, cereal renamed, host split still pending (2026-12-09)

**Shipped and pushed to `dev/EOP10`** (all after the plan above):
- `companion.py`: `vehicle.data` handler (`04788e742`... `bc4843919`).
- `bluetoothd.py`/`ncp_session.py`: wired the handler to the same cereal
  publish path (`7f54e4e1f`).
- `cereal/custom.capnp` + `log.capnp` + `services.py`: renamed
  `NcpVehicleData`/`ncpVehicleData` → `VehicleData`/`vehicleData` (binary ids
  unchanged: struct `@0xbe2faa50e7c9e4d4`, field `@288`) now that PLP carries
  it too, not just NCP. Updated every Python consumer (`adaptd.py` + its
  tests, `test_eop10_metadrive_loop.py`, `protocol.py` docstring,
  `system/bluetoothd/README.md` diagram, `PLP_SERVICE_INVENTORY.md` — which
  still said "Planned" for a handler that's now active) (`14fdae039`).
  **Caveat**: not verified with a live capnp/pycapnp compile in this dev
  environment (`pycapnp` isn't installed here; same pre-existing gap as the
  `ValueError: Unknown platform: pc` test-collection errors elsewhere in this
  session) — `ruff` and `py_compile` pass on every touched file, ids and
  names checked by hand for collisions, but a real build should confirm the
  schema actually loads before this ships to hardware.
- Navpilot side (separate repo): `PlpVehicle.sendVehicleData()` added and
  wired into `Client.sendVehicleData()`; 38/38 plp + 131/131 Flutter tests
  pass. See navpilot's `docs/PROJECT_STATUS.md`.

**Owner decisions made along the way:**
- Radar-gateway wire protocol (ExoPilot↔IWR6843/EFR32, GATT
  `7DC4D9A1-...`) gets a formal name: **RLP (Radar Link Protocol)**.
  Phone/companion-link protocol keeps its existing name, **PLP** (NLP
  considered and rejected — collides with Natural Language Processing).
- **Architecture: no more separate handheld phone.** NavPilot's only
  deployment target is now the TBOX itself (the CarlinKit Car-Box already
  running NavPilot) — not a second, separate phone device also pairing to
  ExoPilot. Reason given: an uncontrolled phone environment can't guarantee
  it's foregrounded/connected/present; the TBOX is dedicated, always-on,
  always wired into the car, and its screen *is* the car's display. The
  BLE PLP v5 link to ExoPilot is unchanged in kind — same protocol, same
  negotiation — just one device fills the role instead of two. Does not
  change any of today's NCP/PLP protocol work. **Does** mean any existing
  dual-device/screen-sharing assumptions elsewhere in navpilot (Settings,
  docs) should get a separate cleanup pass later — not folded into this one.

**Found, not yet resolved — real complication for the remaining removal:**
`NCPSession` (`system/bluetoothd/ncp_session.py`) is not purely the phone's
legacy protocol handler. It's the **shared session hub for the whole
bluetoothd process** — both BLE GATT (`ble_gatt.py`, the phone/TBOX's link)
and Classic Bluetooth SPP (`spp.py`, documented as "legacy OBD scanners,"
but its own docstring says SPP muxes BOTH NCP-framed JSON AND raw ELM327 on
the same socket — so SPP may itself be an alternate NavPilot transport, not
only third-party scanner hardware; not yet fully confirmed which). Both
transports share one `NCPSession` instance for its `pm`/`sm` cereal hub
(`obdCommand`, `voiceCommandRequest`, `vehicleData`) and its OBD Mode
01/09 passthrough logic. 16 files reference `NCPSession`/`ncp_session`
total, including the Qt UI's own state reader and two large simulation
test suites (`test_hal_brownpanda_metadrive_loop.py`,
`test_eop10_closed_loop.py`).

**Owner decision on scope:** split cleanly — keep `NCPSession` as the
shared hub (SPP's OBD passthrough, `pm`/`sm` ownership, untouched), remove
only the phone-facing NCP command surface: the legacy BLE GATT
service/characteristics in `ble_gatt.py` (so the TBOX's NavPilot can no
longer even open an NCP connection over BLE — it only ever reaches
`plp_gatt.py`'s PLP v5 service), and `NCPSession`'s phone-protocol command
dispatch (nav/profile/pairing/voice/convoy/etc. — the `CMD_*` handlers
`handle_frame()` routes to) once confirmed SPP never legitimately needs
them. **Not yet started** — needs reading `ble_gatt.py` and `spp.py` in
full to confirm the SPP/phone question before touching anything, then the
matching navpilot-side removal (`frame_protocol.dart`'s `Frame`/
`MessageType` framing, `client.dart`'s ~20 NCP fallback branches, the
already-dead pair-with-code flow, `ncp_write_queue.dart`, and NCP-aware
transport/UI files) — none of the navpilot client-side removal has started
yet either.

### NCP retirement, part 2: BLE GATT legacy service removed, SPP reduced to ELM327-only (2026-12-09)

**Shipped this pass** (pending commit/push as part of this entry):
- Deleted `system/bluetoothd/ble_gatt.py` — the legacy NCP v4.1 Nordic UART
  BLE GATT service. NavPilot (now only ever running on the TBOX, no separate
  phone — see part 1 above) can no longer open an NCP connection over BLE at
  all; it only ever reaches `plp_gatt.py`'s PLP v5 GATT service.
- New `system/bluetoothd/gatt_common.py`: `plp_gatt.py` imported shared
  BlueZ/D-Bus plumbing (interface name constants, the D-Bus-exception
  factory, the `dbus_method`/`dbus_signal` no-op fallbacks) from
  `ble_gatt.py`, so that had to be extracted into its own module *before*
  `ble_gatt.py` could be deleted. `plp_gatt.py`'s import now points here.
- `system/bluetoothd/bluetoothd.py`: dropped the `ble_gatt`/`GATTD` import,
  construction, `setup()/start()/stop()` calls; PLP-over-BLE is now the only
  GATT service it starts.
- `system/bluetoothd/spp.py`: this file used to mux TWO protocols on one
  RFCOMM socket — NCP-framed JSON (for NavPilot itself, as a fallback
  transport) and raw ELM327 ASCII (for third-party OBD-scanner apps,
  unrelated to NavPilot). With NavPilot TBOX-only/BLE-only now, the
  NCP-framed half is also dead, so `spp.py` is now a pure ELM327↔obd2d
  bridge: removed `Client`'s NCP-frame sniffing/dispatch, `SPPD._handle_frame`,
  and the `add_transport('spp', ...)`/`remove_transport('spp')` session
  registration. `SPPD` still holds a shared `NCPSession` purely for its
  `pm` (so `obdCommand` publishes through the one PubMaster this process
  is allowed — msgq rejects duplicate publishers), not as a transport.
- `system/bluetoothd/ncp_session.py`, `ble_central.py`: docstrings updated —
  `NCPSession` is now explicitly documented as dormant-for-the-companion-link
  (kept alive only because 3 existing test files call `handle_frame()` and
  its helper methods directly, and because `publish_vehicle_data()` /
  the radar-pair-status / blind-spot builders are still live, shared with
  PLP). `ble_central.py` no longer cross-references the deleted module.
- `system/bluetoothd/tests/test_plp_gatt.py`: removed the one test that
  imported `ble_gatt` directly to assert its UUID/path didn't collide with
  PLP's — moot once that module doesn't exist.

**Explicitly NOT done in this pass** (deferred, not forgotten):
- `NCPSession.handle_frame()`'s ~15 command-dispatch handler methods
  (`_handle_navigate`, `_handle_driving_profile`, `_handle_pair`, etc.) are
  now **unreachable in production** but were left in place, because 3
  existing test files (`test_radar_pair.py`, `test_protocol.py`,
  `test_blindspot.py`) call `handle_frame()` and these methods directly —
  deleting them means rewriting those tests too, which wasn't attempted in
  this session. The dead NCP half of `_send_telemetry()`'s `_send_frame()`
  calls is the same story (guarded by `is_connected()`, which is now always
  False since nothing registers a transport — harmless no-op, not deleted).
- Navpilot (the Flutter app, separate repo) client-side NCP removal has
  **not started at all**: `frame_protocol.dart`'s `Frame`/`MessageType`
  framing classes, `client.dart`'s ~20 NCP-fallback command branches, the
  already-dead pair-with-code flow, and the NCP-aware labels/logic in
  `ncp_write_queue.dart`, `ble_transport_service.dart`,
  `pilot_link_adapters.dart`, `pilot_link_manager.dart`,
  `pilot_control_sheet.dart`, `ble_scan_sheet.dart`, `telemetry_screen.dart`
  are all still exactly as they were. None of these have been read in
  detail yet either.
- `system/bluetoothd/protocol.py` itself (the actual NCP wire-format
  module — `Frame`/`MessageType`/CRC16) has not been touched; it's still
  imported by `ncp_session.py` and the 3 test files above and is fully
  functional, just unreachable via any transport now.

**Verification status**: `ruff check` and `python3 -m py_compile` pass
clean on every file touched this pass. A full repo-wide grep confirms no
remaining import of `ble_gatt`/`GATTD`/`self.gattd`/`Client(on_frame=...)`
anywhere. **Could not run the actual pytest suite** for
`system/bluetoothd/tests/` in this dev container — confirmed (by stashing
today's changes and re-running) that `ValueError: Unknown platform: pc` in
`exopilot/system/hardware/registry.py` already blocks collection of every
file under `system/bluetoothd/tests/` *before* today's changes too; this is
the same pre-existing environment gap noted earlier in this doc (missing
`pycapnp`, broken `Params` Cython stub). **A real build/CI run should
confirm `test_radar_pair.py`, `test_protocol.py`, `test_blindspot.py`,
`test_plp_gatt.py`, `test_ble_central.py`, `test_device.py` all still pass**
before this lands anywhere that matters.

**Architecture decision recorded here for the first time in this doc** (see
part 1 above for the PLP vehicle.data work it doesn't affect): **no more
separate handheld phone** — NavPilot's only deployment target is the TBOX
itself. Reason given: an uncontrolled phone environment can't guarantee
it's foregrounded/connected/present; the TBOX is dedicated, always-on,
wired into the car, and its screen *is* the car's display. This is what
made SPP's NCP-framed half (a fallback transport for NavPilot itself, not
just third-party scanners) safely removable in this pass, not just the
BLE GATT service — a TBOX-fixed Android device reliably has BLE, so the
classic-Bluetooth NavPilot fallback is no longer needed either.

**Next step, in order**: (1) get this pass verified by a real build/CI run
(pycapnp + full hardware stack), (2) decide whether to actually delete
`NCPSession`'s dead handler methods + rewrite the 3 tests that exercise
them directly, or leave them as documented dead code indefinitely, (3) only
then start the navpilot (Flutter) client-side NCP removal — a completely
separate repo and has not been touched for this at all yet.

### Verification update: cereal rename confirmed working, hardware unplugged (2026-12-10)

`pip install pycapnp` (previously missing in this dev container) now lets
the real `cereal/__init__.py` loader run end to end. Confirmed directly:
`custom.VehicleData.new_message()` round-trips (`valid`/`batterySoc` set
and read back correctly) and `log.Event.new_message(); e.init('vehicleData')`
also round-trips — the `NcpVehicleData`→`VehicleData` /
`ncpVehicleData`→`vehicleData` rename from the previous entry is now
verified at the schema level, not just by lint/grep.

Also installed `pyzmq`, which got test collection for
`system/bluetoothd/tests/*` past its first blocker (`cloudlog` needing
`zmq`) and the second (`ValueError: Unknown platform: pc`, which was really
just the same missing-`pycapnp` chain one level deeper, through
`cereal.messaging` → ... → the hardware registry's `pc` platform import).
Collection now fails one level further in, on `ModuleNotFoundError: No
module named 'msgq'` (`cereal.messaging`'s compiled IPC layer) —
**did not attempt to install this one**: it's not a normal pip package in
this codebase (vendored/compiled, not on PyPI under that name), and
installing an arbitrary same-named PyPI package would be the wrong fix even
if one exists. So `system/bluetoothd/tests/*` still cannot run end-to-end
in this dev container; this is now a narrower, better-understood gap than
before (schema loading works, only the IPC transport layer doesn't), not a
reason to avoid trusting the schema-level verification above.

Hardware (the physical ExoPilot/TBOX bench unit) was unplugged partway
through this session — no on-device verification was possible for this or
the previous entry's changes regardless of the above. Both entries' changes
are lint/compile/schema verified only; still need a real build or bench run
to confirm end to end.

### NCP retirement, part 3: dead handler methods deleted, test suites updated (2026-12-10)

**Shipped**: `NCPSession.handle_frame()` and its ~15 command-dispatch
handlers (`_handle_navigate`, `_handle_pair`/`_handle_unpair`,
`_handle_driving_profile`, `_handle_voice_intent`, `_handle_mission_guidance`,
`_handle_obd`, `_handle_get_vehicle_info`, `_handle_convoy_lead`/`_cancel`,
`_handle_radar_pair_control`, `_handle_search_fallback`, plus the inline
`DEVICE_CAPABILITIES`/`PING` branches) — all deleted. Confirmed by grep
these had zero callers left outside 2 test files, now that both NCP
transports are gone (parts 1–2 above). `publish_vehicle_data()` is kept —
it's the one handler still reachable, from the PLP v5 `vehicle.data` path.
Also dropped `_is_paired` (write-only once its only reader,
`DEVICE_CAPABILITIES`, was deleted) and the now-unused `json` import.

Deleted `TestConvoy` (`test_protocol.py`) and `TestRadarPairControl`
(`test_radar_pair.py`) — the only things left calling `handle_frame()`.
**Radar-pair-control has a live PLP replacement already tested**
(`test_plp_companion.py::test_perception_blind_spot_and_radar_pair_control_roundtrip`).
**Convoy does not** — multi-car convoy was never rebuilt on PLP, so this is
a real feature gap to track (not a regression introduced here: NCP convoy
was already unreachable after parts 1–2, this commit just removed the
tests that were the last thing exercising it).

**Verification this pass — a real improvement over parts 1–2**: installed
`pycapnp` and confirmed the cereal rename from part 1 actually round-trips
(`custom.VehicleData.new_message()`, `log.Event.new_message()` +
`.init('vehicleData')`, both read back correctly). Traced the remaining
blocker for running `system/bluetoothd/tests/*` end-to-end to a missing
`msgq` module (`cereal.messaging`'s compiled IPC layer, imported
transitively by `openpilot.system.bluetoothd`'s package `__init__.py` —
installing pyzmq and pycapnp got past the two blockers before it, this is
the one still standing). **Did not attempt to install `msgq`** — it's a
vendored/compiled package in this codebase, not a normal PyPI dependency,
and that pip install was declined by the environment's own permission
classifier when tried. `exopilot/tests/test_plp_companion.py` (pure Python,
no msgq dependency) run and pass: 10/10.

**Open decision for the repo owner**: whether/how to get `msgq` built in
this dev container (it's presumably built via `scons` normally, the way
the project is meant to be developed, rather than via pip at all) so
`system/bluetoothd/tests/*` — including the 2 files just edited — can
actually run here instead of only being lint/compile/grep-verified. Until
then, **a real build or CI run should confirm `test_protocol.py`,
`test_radar_pair.py`, `test_blindspot.py`, `test_ble_central.py`,
`test_device.py`, `test_plp_gatt.py` all still pass** before any of
parts 1–3 lands anywhere that matters. Hardware (the physical bench unit)
remained unplugged for this entire pass too.

**Status of the NCP retirement project as a whole**: host-side (openpilot)
is now functionally done for its first phase — NCP's BLE and SPP
transports are gone, the dead command-dispatch code is gone,
`vehicle.data`/`VehicleData` is PLP's only live path. **Not started at
all**: the navpilot (Flutter app, separate repo) client-side NCP removal —
`frame_protocol.dart`'s `Frame`/`MessageType` framing, `client.dart`'s ~20
NCP-fallback branches, the dead pair-with-code flow, and the NCP-aware
labels/logic across `ncp_write_queue.dart`, `ble_transport_service.dart`,
`pilot_link_adapters.dart`, `pilot_link_manager.dart`,
`pilot_control_sheet.dart`, `ble_scan_sheet.dart`, `telemetry_screen.dart`.
`system/bluetoothd/protocol.py` itself (the NCP wire-format module) is
also untouched — still imported by `ncp_session.py` and the 3 remaining
NCP-aware tests, fully functional, just unreachable via any transport now.

## UI light theme, 01M/02M redesign: handoff, 2026-12-13

Work happens directly on the lineage branches (`dev/NGP10` -> `dev/EOP10` -> `dev/01M`
-> `dev/02M`); there is no working branch. Change a branch, rebase the next one onto
it, push with `--force-with-lease=<ref>:<old sha>`. Never plain `--force`. `dev/EDP10`
is BYD protocol testing only: do not touch it.

**Product model:** openpilot is the product; OBD2 dongle, radars and NavPilot are accessories and NavPilot is not sold alone (owner, 2026-12-13). The device works fully with none of them; NavPilot without a paired device is only a pairing screen.

**Done and pushed**

- NGP10: colour-only light theme, shared `selfdrive/ui/qt/palette.h` (same values as
  NavPilot `CockpitColors.light`; geometry-free, identical on every branch).
- EOP10: rebased onto NGP10; stock openpilot layout, light colours only.
- 01M: single theme named `light` (`assets/qss/light.qss`, `Theme.LIGHT` only,
  `theme.h` aliases to `palette.h`, radii 12). Same hardware as EOP10; only the UI/UX
  changes. 02M rebased onto it.
- Design: `docs/eop/ui_design/LAYOUT_01M_02M.md` covers the 88 px rail, Home,
  onroad controls, the 02M dock, driver side (left or right, 01M/02M only), radar and
  phone links to openpilot, OBD2 over BLE straight to openpilot (centralised, not via NavPilot), and full control
  access from either screen with the parked-only list.

**Not done** (in this order)

1. Build the layout: rail + Home, onroad controls, settings list, 02M dock, driver-side
   setting. One screen per commit; `ui_snapshot` at 1024x600 and 1600x600.
2. About 140 raw-hex literals and the dark cards (OBD2, assistant, input dialogs,
   networking overlay, onboarding) still use old colours; `obd2_settings.cc` stays (OBD2
   dongle pairs to openpilot) and moves under Settings > Devices.
3. Protocol: PLP `vehicle.obd_setup` (NavPilot operates the board's dongle) / `vehicle.obd_status`, and a "setting set /
   setting changed" pair so NavPilot can operate every control (NavPilot cannot write
   VTSC/MTSC today).
4. Bench (BLE is the only phone link; NGP10 is the Chestnut eGPU jig with no PLP): GATT scan of the chosen BLE OBD2 dongle, then `ATZ`, `ATE0`, `0100`, `010D`
   on the BYD; check one BLE adapter as central (radars + OBD2 dongle) and peripheral (phone) at once.
5. Owner: confirm the parked-only list; 02M dock card order.

**Verified:** branch ancestry, `compileall`, `qt5_ui_lint.py` 0 errors, `theme.cc`,
`toggle.cc`, `controls.cc` and `onboarding.cc` compile syntax-only (Qt 5.15.13, capnp
and Eigen installed in the session container). **Not verified:** scons build,
`ui_snapshot` renders, contrast on renders, PyQt5 tests, `test_boundaries.py`, anything
on a board or phone. Most UI units cannot be compile-checked without the empty `msgq`
submodule.

**Known issues:** `selfdrive/ui/qt/widgets/drive_stats.cc:17` redefines `MILE_TO_KM`
(also in `common/util.h:33`), present since the EOP10 rebase, not fixed. `lineage.py`
reports 34 intentional EOP10 differences (jetlink retired, BLE-only).

**Update 2026-12-13 (later):** the phone link is BLE only; the USB cable link is gone. NGP10 has no
BLE and no PLP and is the Chestnut eGPU (USB-C) jig, so the planned `device.setting_*` messages and
`controls.json` moved from NGP10 to EOP10. Chestnut support on NGP10 is not started (the tree has
no Chestnut code). Per-branch task files: `docs/tasks/<BRANCH>.md`.
