# Whole-stack integration check (2026-12-30)

Owner's ask (Tee, 2026-12-30): a seamless integration check across openpilot, NavPilot, CornerPilot,
MetaDrive, opendbc, the Brown Panda gateway and the BYD Atto 3's own ADAS, plus the end-to-end UX.
Read-only review; nothing here changes actuation. Items that would change actuation are listed as
**plan items for Tee's approval** (AGENTS.md "How to work" rule 2). Status: first full pass done
2026-12-30; written in checkpoints.

Severity: BLOCKER (breaks the drive or is unsafe), HIGH, MEDIUM, LOW, INFO.
Every finding names the repo, the branch and the commit it was read from.

## 1. Which branch runs what (fetched 2026-12-30 01:15 UTC)

| Device / path | Repo and branch (commit) | Car link |
|---|---|---|
| comma 3 clone (NGP10) | openpilot `dev/NGP10` (`bf74f58d1`); `opendbc_repo` = exo-elec/opendbc `b68a9485` (on branch `claude/ngp10-byd-4b203ff`, tip `9d7568e7` is docs only); `panda` = commaai `3dc2138` | Direct to the BYD CAN: bus 0 = car, bus 2 = stock camera (MPC), `SafetyModel.byd` |
| ExoPilot 01 (EOP10, RK3588) | openpilot `dev/EOP10` (`a11275ca8`); no `opendbc_repo`, no `panda` | `system/socketd` speaks the Tesla Model 3 "party" protocol over SocketCAN to the Brown Panda |
| v2 hardware | openpilot `dev/01M`, `dev/02M` (UX/UI on top of EOP10) | same as EOP10 |
| Brown Panda gateway (TC275) | exo-elec/TC275_BrownPanda `com/BYD_ATTO3` (`23ef983`). Other branches (`dev/BYD_DOLPHIN`, `dev/DEEPAL_S05`, `dev/ReBot` default, `dev/OpenArm`, `dev/openarm`, `dev/litekit`) are other targets | Translates Tesla-party frames to BYD frames; sits between the stock camera (MPC) and the car |
| BYD reference | exo-elec/BYD_Atto3 `main` (`adca3e6`), `com/BYD_ATTO3` | DBC + CANape captures, no firmware |
| NavPilot (T-Box) | exo-elec/navpilot `master` | BLE PLP v5 + LAN |
| CornerPilot | exo-elec/cornerpilot `dev/B520` (gateway), `dev/IWR6843` (radar); never merged | BLE to EOP10/01M/02M only |
| MetaDrive host | exo-elec/metadrive `main` | sim only |

Access: `exo-elec/TC275_BrownPanda` and `exo-elec/BYD_Atto3` are reachable and were attached on
2026-12-30. `exo-elec/tc275_freertos` (named in older notes) is not attachable; it looks like the
old name of the same project (the Brown Panda's default branch still carries `tc275_freertos Debug.launch`).
`docs/eop/03_Software/Architecture/BROWNPANDA_STEERING_LIMITS.md` still names a `TC375_BrownPanda`
for EOP10; no repo by that name is listed for this account (finding B9).

## 2. Car link and the BYD Atto 3's own ADAS

### 2a. Path 1: NGP10 + opendbc BYD (`b68a9485`)

- Disengaged: `byd_fwd_hook` forwards the stock camera's `0x1E2` (lateral command) and `0x316`
  (MPC state) untouched, so stock LKA, ELK (emergency lane keeping), lane departure warning, HMA and
  the cluster keep working (`opendbc/safety/modes/byd.h:196-206`).
- Engaged: both frames from the camera are blocked and openpilot sends its own; this is upstream
  openpilot's usual "openpilot replaces stock LKA while engaged" (`docs/INTEGRATION.md`). Stock ELK
  does not act while openpilot is engaged. INFO.
- Longitudinal stays stock: `openpilotLongitudinalControl = False`, `0x32E` is never sent
  (`car/byd/interface.py:42`, `carcontroller.py:92`), so stock ACC and AEB are untouched. Good.
- Stock BSD is read from `0x418` (`car/byd/carstate.py:72-73`). Stock AEB/FCW are not decoded. LOW.
- No ALKA: steering only while `controls_allowed` (`byd.h:43`). Matches the owner decision.

### 2b. Path 2: EOP10 socketd + Brown Panda `com/BYD_ATTO3`

Wire map (gateway `docs/architecture.md`, `docs/tesla/TESLA_INTEGRATION.md:80`): gateway CAN1 =
openpilot bus 0 ("party": `0x155 0x108 0x118 0x370 0x257 0x39D 0x145 0x286 0x311`), gateway CAN0 =
openpilot bus 2 ("autopilot party": `0x129 0x39B 0x3C9` plus mirrors of `0x488 0x2B9 0x27D`);
openpilot sends `0x488 DAS_steeringControl`, `0x2B9 DAS_control`, `0x27D APS_eacMonitor` on bus 0
(`system/socketd/vehicle/protocol/teslacan.py`). Counters match (`0x488` 4 bit, `0x2B9` 3 bit,
`0x27D` 4 bit) and both sides use Tesla's sum checksum.

- **B1 BLOCKER (verify on the bench before any road test): steering sign is mirrored.**
  openpilot reads `steeringAngleDeg = -EPAS3S_internalSAS` (`vehicle/car/carstate.py:65`) and sends
  `DAS_steeringAngleRequest = -angle` (`teslacan.py:24`), as upstream Tesla does (Tesla's EPAS angle
  is positive to the right). The gateway copies the BYD SAS angle into `internalSAS` unchanged
  (`DBC/byd_atto3.c:826`, `:523`; `DBC/comma.c:1466`, `:712`) and writes the Tesla request into the
  BYD `MPC_SteeringAngleCmd` unchanged apart from the slip scale (`comma.c:369-376`,
  `byd_atto3.c:1385`). The BYD angle is positive to the left: opendbc's working BYD port uses the SAS
  angle and the command as openpilot's own left-positive angle (`car/byd/carstate.py:43`,
  `bydcan.py:39`). Result: openpilot's loop looks consistent to itself, but the wheel turns the
  opposite way to what openpilot asks. `SCCM_steeringAngle` (`0x129`) and the torsion-bar torque have
  the same problem. Plan item: negate once at the gateway boundary (or in socketd), with a lifted-wheel
  bench test. Needs Tee's approval (moves the car).
- **B2 HIGH: socketd cannot start on the board.** `socketd.py:173` and `:342-351` call
  `HARDWARE.get_can_interfaces()`, `get_can_interface_status()` and `configure_can_interface()`.
  No hardware class defines them, and `git log -S` shows none ever did
  (`RK3588Hardware` checked by import: all three missing, `get_can_bitrate` present). On the board
  (no `SIMULATION`) socketd raises at start, so there is no CAN at all. Not a safety change; can be
  fixed by whoever owns socketd (bring-up of SocketCAN names `can0`/`can1`...).
- **B3 HIGH: no bus 2 with two CAN ports.** socketd numbers buses by interface order
  (`socketd.py:179`, `:351-353`), but the Tesla parsers read the autopilot-party bus as bus **2**
  (`vehicle/tesla/values.py`). With two SocketCAN ports there is no bus 2, so `DAS_status` (stock BSD),
  `DAS_control` (stock AEB echo), `SCCM_steeringAngleSensor` (steering rate) and `DAS_steeringControl`
  (stock LKAS state) never arrive. Needs an explicit interface-to-bus map (gateway CAN1 -> 0,
  gateway CAN0 -> 2).
- **B4 HIGH: openpilot can believe it controls speed when it doesn't.** `CP.openpilotLongitudinalControl`
  follows the `AlphaLongitudinalEnabled` toggle (`vehicle/car/card.py:135`), but the gateway never
  modifies `0x32E` (it is not a modify target, `byd_atto3.c:445`, `:1668`), so openpilot's
  acceleration requests never reach the car. Stock ACC and AEB keep working (good), but openpilot's
  planner, UI and features that expect to brake (TLSC red lights, stop-and-go, SafetyManager) act as
  if they control speed. Plan item: force `openpilotLongitudinalControl = False` for the Brown Panda
  Atto 3, or have the gateway report "no longitudinal" so socketd can.
- **B5 HIGH: stock LKA/ELK can be dropped while openpilot is not steering.** The gateway's TX hook
  runs whenever it is in OVERRIDE (button on, ignition above 9 V), engaged or not, and a rejected
  frame is dropped, not forwarded (`DBC/gateway.c:582-588`). When openpilot is not steering, the
  `0x1E2` hook still checks the **stock camera's** own command: a non-zero stock angle without
  `controls_allowed` is dropped (`byd_atto3.c` 0x1E2 case, "Steering command without controls"),
  stock LKA active without openpilot cruise is dropped, and a stock ELK swerve beyond the ISO/zone/rate
  limits is dropped. `0x316` is dropped when the cross-core verdicts fail or its counter is not
  synced. So stock LKA/ELK can stop working, and the missing frames may raise EPS/MPC faults on the
  cluster. Path 1 does the opposite (forwards stock untouched while disengaged). Plan item: pass
  stock frames through unchanged whenever openpilot is not actively steering, as `byd_fwd_hook` does.
- **B6 MEDIUM: stock AEB/FCW never reach openpilot.** `stockAeb`/`stockFcw` are read in `comma.c`
  but nothing in the gateway ever sets them; while openpilot's `0x2B9` is fresh the mirror echoes
  openpilot's own `aebEvent` back (`comma.c:1700-1704`). openpilot's `CS.stockAeb` is always false.
- **B7 MEDIUM: a bad `0x488` counter is counted but the frame is still used** and its freshness
  timer refreshed (`comma.c:363-379`). A repeated or frozen frame looks fresh to the gateway.
- **B8 MEDIUM: the "Brown Panda contract" test does not look at the Brown Panda.**
  `exopilot/tests/test_brownpanda_contract.py` only greps openpilot's own files. Nothing compares the
  gateway's hand-written bit positions with `tesla_model3_party.dbc`. Suggested: a host test that
  encodes each frame with the gateway's C (compiled on the host) and decodes it with openpilot's DBC.
- **B9 LOW: stale docs.** `BROWNPANDA_STEERING_LIMITS.md` says EOP10 uses `TC375_BrownPanda` and
  NGP10 uses `TC275_BrownPanda`; NGP10 has talked BYD directly since 2026-12-20.
- B10 INFO: openpilot's Tesla parser also lists `0x3A8 0x3B0 0x3D0 0x700` (`vehicle/tesla/tesla_parser.py:9`),
  which the gateway never sends; the gateway sends `0x155 0x108 0x249 0x3C9`, which socketd does
  not parse. Harmless if those parsers are optional; check no "CAN invalid" event comes from them.
- Good: stock BSD `0x418` is decoded with the corrected bits and sent to openpilot as
  `DAS_blindSpotRearLeft/Right` (`byd_atto3.c:590`, `comma.c:900-903`), once B3 is fixed.

## 3. Message contracts between devices

Read 2026-12-30 ~06:10 UTC: openpilot `dev/EOP10` `a11275ca8`+ (after the merge forward), navpilot `master`,
cornerpilot `dev/B520`, metadrive `main` `7c99b41`.

- **C1 resolved 2026-12-30 ~06:35 UTC, one leftover (LOW).** The openpilot LAN work landed on `dev/EOP10`
  (`fead2613e`): openpilot now has NavPilot's service `net` (10) with the same ids (`wifi_state`, `key`,
  `wifi_offer`, `wifi_result`, `wifi_ask`, `lan_offer`), and every NavPilot message exists in openpilot's
  registry. openpilot still also lists the older `system.wifi_status` (9,4), `system.wifi_share` (9,5) and
  `system.lan_offer` (9,6), which NavPilot does not have; mark them retired so nobody sends them. The two
  copies of `PLP_V5_SPEC.md` (openpilot `exopilot/docs/`, navpilot `docs/architecture/`) still differ;
  navpilot's copy is the owner's single spec (2026-12-30).
- **C2 MEDIUM: trip replay has no NavPilot side.** openpilot serves `system.trip_list` (9,7) and
  `system.trip_chunk` (9,8) (`exopilot/system/plp/trip_log.py`, `link_share.py:38-39`); navpilot's
  registry and app have neither, so the "trip replay" feature cannot be used. Owner: navpilot thread.
- C3 LOW: `dir` differs for `device.setting_set` and `vehicle.obd_setup` (openpilot `both`, navpilot
  `p2d`); only the notes differ elsewhere. Harmless today (both treat the response as a reply).
- Good: the golden frame fixture `plp_golden.json` is byte-identical on both sides and openpilot's
  golden tests pass. It does not cover service 10 yet; NavPilot has `net_seal_vector.json` but openpilot
  has no copy. Add the net messages and the seal vector to the shared golden set once C1 lands.
- Good: `perception.scene` actors are y-right on both sides (`exopilot/system/plp/scene.py` flips
  `yRel` once). LOW: NavPilot's `perception_scene_model.dart:67` falls back to a raw `yRel` key as if it
  were y-right; drop that fallback so a left-positive value can never be drawn mirrored.
- Good: map horizon life is 30 s and NavPilot resends every 15 s (`routing/map_horizon_publisher.dart:32`).
- **CornerPilot BLE: matches.** `tools/test_openpilot_protocol_parity.py` (cornerpilot `dev/B520`) with
  `OPENPILOT_DIR` set to `dev/EOP10` and to `dev/01M`: 3 passed each (service and characteristic UUIDs,
  points, link status v3, CPG1, vehicle-state layouts). LOW: the 14-byte track record is parsed
  inline in `system/bluetoothd/ble_central.py`, not as a named `struct`, so the parity test cannot
  check it; name it (`OBJECT_RECORD_STRUCT`) and add it to the test. Missing radar is published as
  stale (unknown, never clear) in `exopilot/system/radar4d/radar4d.py:124`.
- NGP10 has no BLE or PLP by design, so on the comma 3 clone there is no NavPilot link at all (INFO).
- MetaDrive: its lineage labels say "58/58 vs NGP10" (`development/metadrive_host/lineage.py:89`), the
  current `lineage.py` reports 56. LOW, label only. `test_hal_brownpanda_metadrive_loop.py` drives a
  Python model of the gateway, not the TC275 C code, so it passes even with B1; it cannot stand in for
  the bench test.

## 4. The drive end to end (UX)

Walked through in code: navpilot `master` (`src/lib/src`), openpilot `dev/01M` UI (`selfdrive/ui/qt`).

1. Car on: NavPilot starts itself (`BootReceiver.kt`, `BOOT_COMPLETED` and `LOCKED_BOOT_COMPLETED`).
   openpilot's home screen shows "NavPilot not paired / searching" (`qt/home.cc:941-959`). Good.
2. Suggestion card -> route -> engage: horizon reaches openpilot as above.
3. Driving, alerts:
   - **U1 HIGH: openpilot's alerts never reach the T-Box.** NavPilot has a `drive.alert` banner
     (`features/cockpit/safety_alert_banner.dart`, shown in `features/map/osm_map_screen.dart:1220`), but
     nothing in openpilot sends `drive.alert` (no sender under `exopilot/`, `system/`, `selfdrive/` on
     `dev/EOP10`). A takeover request is shown only on openpilot's own screen while the driver may be
     looking at NavPilot. Proposal (display only, no actuation): openpilot sends `drive.alert` for its
     current alert (text, severity, sound) and NavPilot shows it on top of everything, including the
     camera popup and PiP.
   - **U2 HIGH: spoken alerts have no speaker.** `voice.tts` (device asks the T-Box to speak) is received
     into `voiceTtsStream` (`protocol/client.dart:215`, `:406`) but nothing listens to that stream, and
     openpilot never sends `voice.tts`. NavPilot's `VoiceService.speak` has no priority: a turn
     instruction and a safety line can talk over each other. Proposal: one speech queue on NavPilot,
     safety first, guidance second, assistant last, each spoken once.
   - Good: the side/rear camera popup is drawn under the alert banner and speed cards
     (`osm_map_screen.dart:1522`, comment "drawn before the HUD").
   - Both screens show the side camera on the blinker (openpilot's UI-expiry work and NavPilot's popup):
     fine, but the driver gets two moving pictures. Suggest: when NavPilot shows it, openpilot keeps its
     own view small or off (one toggle, owner's choice).
4. Link loss: openpilot drops the horizon after its 30 s life (`exopilot/system/plp/locate.py:90-91`).
   U3 MEDIUM: NavPilot's cockpit pill says "STANDBY" when openpilot is not connected
   (`features/cockpit/cockpit_hero_cluster.dart:97-100`) while the cruise label right next to it says
   "Offline" (`:294-297`). "Standby" reads as "ready"; use "openpilot not connected" in both places.
5. Arrive, car off: NavPilot's trip recorder checkpoints every 30 s and finishes a drive the power cut
   ended on the next start (`trips/trip_recorder.dart:6-24`). Good. openpilot powers off with the car;
   whether params and logs survive a hard cut is a road-test item.
6. Words and language:
   - U4 MEDIUM: the Thai translation file `selfdrive/ui/translations/main_th.ts` (`dev/01M`) has 222
     messages, 23 unfinished, and no NavPilot or CornerPilot string; the 01M/02M code has about 450
     distinct `tr()` strings. A Thai driver sees English on openpilot and Thai voice on NavPilot.
   - U5 LOW: NavPilot's cockpit states are English only ("Engaged", "Standby", "Disengaged",
     "ALCC Only"); openpilot says "engaged"/"openpilot Unavailable". Pick one word list for both screens,
     in Thai and English.

## 5. What ran in the cloud (2026-12-30)

| Run | Branch | Result |
|---|---|---|
| openpilot PLP, session, BLE stream, Brown Panda contract, NavPilot state matrix, map horizon (`pytest --noconftest`) | `dev/EOP10` | 95 passed, 1 failed (needs `msgq`, not built here) |
| openpilot `system/bluetoothd/tests`, `test_plp_companion.py`, `test_navpilot_horizon_e2e.py` | `dev/EOP10` | 54 passed, 1 skipped, 2 failed (need built typed `Params`) |
| openpilot `system/socketd/tests` | `dev/EOP10` | not run: needs `msgq` |
| CornerPilot BLE parity vs live openpilot | `dev/B520` vs `dev/EOP10`, `dev/01M` | 3/3 passed each |
| `RK3588Hardware` CAN methods (import check) | `dev/EOP10` | `get_can_interfaces`, `get_can_interface_status`, `configure_can_interface` missing (B2) |
| MetaDrive MD-1..MD-5 and CornerPilot 3D | metadrive `main` | not re-run: needs openpilot's full `scons` build and the 3D wheel (last run 2026-12-21, 25/25 on EOP10 `2c6ebcc`; EOP10 has changed since) |
| NavPilot `dart test` / `flutter test` | navpilot `master` | not run: no Dart/Flutter in this container |

## 6. Road-test card

**EOP10 through the Brown Panda is NOT ready for a road test** (B1 steering sign, B2/B3 socketd, B5).
Only the bench steps 1-3 below apply to it, after B1 is fixed. Road-test NGP10 first.
Fix plans waiting for Tee: `docs/integration/PLAN_BROWNPANDA_ATTO3_2026-12-30.md`.

Car: BYD Atto 3. Order: bench first, then an empty car park, then a quiet road. Stop the test at the
first unexpected steering movement; stock systems must keep working the whole time.

Bench (wheels off the ground or car parked, ignition on):
1. EOP10 + Brown Panda: does `socketd` start? (expected today: no, B2). Note the CAN interface names.
2. EOP10 + Brown Panda: turn the wheel left by hand; openpilot's screen must show a positive
   (left) angle. Then a tiny left request from a test tool must turn the wheel left (B1).
3. Gateway in OVERRIDE, openpilot not engaged: stock LKA and lane departure warning still work, no
   EPS/LKA/ACC fault on the cluster (B5).
4. NGP10 clone: openpilot engaged and disengaged, check the cluster for faults when the camera's
   `0x1E2`/`0x316` stop being forwarded.

Car park / quiet road (NGP10 first, it has the fewest open items):
5. Stock AEB and FCW still trigger with openpilot engaged (soft target only, never a real obstacle).
6. Stock BSD lights match openpilot's blind-spot state; with CornerPilot fitted, compare both.
7. Driver takes over by steering and by braking: openpilot hands back at once, no tug-of-war.
8. At the end of the drive switch the car off normally (both units lose power) and check that
   openpilot's params, NavPilot's trip and the logs survived.
9. NavPilot: a takeover alert on openpilot shows on the T-Box too (expected today: no, U1).

Results go to `docs/DECISIONS.md` (owner answers) and the next handoff.

## 7. Plan items waiting for Tee (code that moves the car, no code written)

Details and test steps: `docs/integration/PLAN_BROWNPANDA_ATTO3_2026-12-30.md`.

1. B1: fix the steering sign on the Brown Panda path (one negation at one boundary), then the bench test.
2. B4: openpilot longitudinal off on the Brown Panda Atto 3 until the gateway really sends `0x32E`.
3. B5: the gateway forwards stock `0x1E2`/`0x316` unchanged whenever openpilot is not steering.

Owners for the rest: B2/B3 socketd bring-up (openpilot, not a limit change); C1/C2 the openpilot LAN
thread and the NavPilot thread; U1/U2 display and sound only (openpilot sends `drive.alert`, NavPilot
shows and speaks it); U3-U5 wording.
