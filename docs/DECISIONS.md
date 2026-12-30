# Owner decisions

Tee's answers, so no agent asks twice. Newest first. Add the date and Tee's words (translated to English).

## 2026-12-30
- Parked guard mode is shelved: "NavPilot powers off with the car" and "EOP10 powers off too". It needs always-on
  12 V, a low-power wake source (radar or accelerometer) and a battery cutoff circuit first. No guard code is built.
- Every new NavPilot-link feature has its own on/off toggle in ExoPilot settings ("an on/off option like VTSC"):
  Wi-Fi share, Wi-Fi link, camera view, reality view, traffic lights, trip replay. All on by default.
- Six follow-ups ("do it"): traffic lights in the 3D view and trip replay are built; lane advice that changes lanes
  moves the car, so it is a plan for Tee's approval only; speed limit stays display only.
- Reality view: "use only the front images, the side cameras' mounting angles are not known". Front cameras (road,
  wide, stereo pair) only; side and rear feed only the blinker and reverse popups.
- Cars beside us: "when there is a car beside us we must track and show it". Placed by CornerPilot radar, one id
  from ahead to beside; side cameras only confirm. Drawn as low-poly icons with the class and colour the front camera
  saw ("use the front image or low-poly icons"). EOP10 and up; NGP10 has no CornerPilot or NavPilot link.
- Wi-Fi share and LAN link: "share the Wi-Fi login so both connect, and use it as an IP LAN channel"; first use: "side
  camera when turning, or the rear view camera" on NavPilot; also a Tesla-style 3D view. Built on EOP10 and up
  (`PLP_V5_SPEC.md` section 13); the plan for the other LAN uses is in `docs/research/LAN_LINK_2026-12-30.md`.
  The driving model never depends on the LAN.

## 2026-12-29
- Skills pack v2: agents use skills without being asked (`AGENTS.md` "Skills"); added `improve-loop` (SIL/replay
  only), the `advisor` subagent, UX/UI checks in `scrutinize`, and "UX notes" for the driving screen.
- Workflow: five rules added to `AGENTS.md` ("How to work"): size tiers, plan approval only for code that moves the car,
  read-only reviewer that never weakens tests, stop after 3 failed fix rounds, handoff at about 60% context. No
  multi-model swarm and no setup wizard.

## 2026-12-28
- OBD code: "change the code now". obd2d, the BLE ELM327 client, the SPP ELM327 bridge and their services,
  params and UI were removed from EOP10/01M/02M. adaptd takes battery values only from NavPilot. `docs/eop/NAVPILOT_SCOPE.md`.
- Scope: "trip plan, SOC, range, charging planning and the OBD2 features all go to NavPilot; openpilot focuses only on
  driving, or at most odometer and trip". Nothing is deleted yet; what is in openpilot today is listed, marked as
  moving, in `docs/eop/NAVPILOT_SCOPE.md`.
- OBD: "pull data from BLE direct connect with ELM327 via BLE and decode here [NavPilot] instead of decode at openpilot;
  we will use a general Chinese ELM327". NavPilot connects to the dongle and decodes OBD itself. openpilot keeps its
  read-only BLE OBD2 client (EOP10+, `system/bluetoothd/obd_ble.py`) but does not need it: a BLE ELM327 takes one
  connection at a time, so pair the dongle with NavPilot only and leave it unpaired in openpilot (openpilot then shows
  "OBD2 not installed"). OBD values that openpilot sends in `vehicle.telemetry` extras simply stay absent.

## 2026-12-23
- EOP10 longitudinal gains: "set as fit properly openpilot behaviour". Uses upstream openpilot's Tesla values (`card.py`).
- Three open questions of the 2026-12-23 handoff: "follow openpilot style". Applied on EOP10+ as:
  - Cruise: `pcmCruise` is set, as in upstream's Tesla port. Engagement and set speed follow the car's cruise.
  - MSLC: unchanged. Upstream has no map speed control, so it stays off by default; when switched on it only lowers the cruise
    target, asks for confirmation of a changed limit (30 s, or a gas press) and a gas press suspends it.
  - ALCC on EOP10+: stays unable to steer on its own. Upstream steers only when the safety layer allows it, and EOP10 runs no
    panda process that could report that.
- Jetlink is retired: "already decided to remove and clean up, no more using". The local checkout is deleted. The design
  notes PLP v5 follows are in the public `zoompilot/jetlink`.
- The local `backup/*` and `story/*` branches were deleted at the owner's request, without a backup. Finished local working branches are
  cleaned up; `dev/*` and remote branches are not touched.
- Braking limit, EOP10+: upstream's -3.48 m/s^2 for ordinary driving (was -2.5), and `DAS_aebEvent` is never sent. pathd stays at -2.5.
  Acceleration limit too: upstream's +2.0 (host safety had 1.6), and no limit on the change between two commands.

## 2026-12-20
- nagasware is reference only: "we don't do nagasware, we only reference it to develop openpilot". Its UI ideas
  are ported to openpilot's C++ Qt5 UI by the lineage plan (`docs/eop/05_Features/NAGASWARE_UI_REFERENCE.md`).
- Driving side: the owner said to go ahead ("just work, I give permission") when asked whether to default to
  left-hand traffic. `DeviceIsRhd` (EOP10's existing "RHD" toggle, now also on NGP10) defaults to 1 (drive on the
  left, as in Thailand). NGP10: `driver_activityd` passes it to modeld as `isRHD`; EOP10+: modeld reads it directly.
  It sets the model's traffic_convention. Set it to 0 for a car driven on the right.
- Git: working branches stay local; fetch first; commit, merge forward and push into `dev/*` without asking; no new
  remote branches; never rebase, force-push or delete. "All repos merge forward."
- Everything written in repos is English. Agents review each other; Tee tests on hardware.
- Four main branches (NGP10, EOP10, 01M, 02M) are intentional. Do not propose merging or reducing them.
- Base first: prove hardware-independent work on `dev/NGP10` (comma 3 clone, no driver camera), then merge forward to
  EOP10 (Tee's RK3588 ExoPilot 01), then 01M/02M (v2 hardware + UI). A feature that only exists on a later branch is
  brought down to NGP10 when it is hardware-independent.
- Driving model: openpilot 1.0.0 (Scarab on board, Springbok on the Chestnut eGPU).
- NavPilot is the brain: it runs as an Android app on the T-Box with its own GPS (no Google or phone services) and does
  all navigation (offline Thailand map, routing, search, guidance, about 1 GB inside the APK). openpilot is the actuator:
  it only receives the route ahead and reports the real road back. Nothing new is installed on openpilot for navigation.
  Long term: HD map.
- BYD Atto 3 on NGP10 through opendbc `claude/ngp10-byd-4b203ff` (`b68a9485`, ALKA removed). That opendbc branch must
  stay.
- Onroad stale-value fix (HUD speed, path, leads, speed limit): use the other agent's UI-expiry version, pushed into
  `dev/EOP10` first; the HUD part comes down to NGP10 afterwards. The `claude/project-thread-uw3uvr` version is paused.
- Left for Tee, not to be applied by agents: GitHub CI, holding safety merges until a road test, and any branch
  reduction (already declined).

## Open for Tee
- Driver activity monitor: below 11 m/s (about 40 km/h) the awareness timer does not run; there is no re-engage
  lockout after repeated final warnings.
- Atto 3 speed control: the gateway (`exo-elec/TC275_BrownPanda`, `com/BYD_ATTO3`) does not forward it until its scale is calibrated.
