# Whole-stack integration check (2026-12-30)

Owner's ask (Tee, 2026-12-30): a seamless integration check across openpilot, NavPilot, CornerPilot,
MetaDrive, opendbc, the Brown Panda gateway and the BYD Atto 3's own ADAS, plus the end-to-end UX.
Read-only review; nothing here changes actuation. Items that would change actuation are listed as
**plan items for Tee's approval** (AGENTS.md "How to work" rule 2). Status: in progress, written in
checkpoints so nothing is lost if a session stops.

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

(Sections 3-6: message contracts, UX walk-through, test runs and the road-test card follow.)
