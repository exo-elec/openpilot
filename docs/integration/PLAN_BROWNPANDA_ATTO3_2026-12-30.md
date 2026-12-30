# Plan for Tee's approval: BYD Atto 3 through the Brown Panda (EOP10)

Status: **waiting for Tee's approval. No code is written for these three items.** They change what moves
the car (AGENTS.md "How to work" rule 2). Findings B1, B4, B5 in
`docs/integration/INTEGRATION_CHECK_2026-12-30.md` section 2b. Read from openpilot `dev/EOP10`
(`system/socketd`) and exo-elec/TC275_BrownPanda `com/BYD_ATTO3` (`23ef983`).

**EOP10 through the Brown Panda is NOT ready for any road test** until B1 is fixed and passes the bench
test below. NGP10 (comma 3 clone, opendbc BYD) is the path to road-test first.

## B1: steering sign (BLOCKER)

Problem: openpilot uses Tesla's sign (EPAS angle and request positive to the right, `carstate.py:65`,
`teslacan.py:24`); the gateway passes the BYD left-positive angle through unchanged both ways, so the
wheel turns opposite to openpilot's request.

Choice (pick one, the other side stays as it is):
- **Option A (recommended): fix it in the gateway**, one negation in each direction at the Tesla
  boundary: `0x370 EPAS3S_internalSAS` and `0x129 SCCM_steeringAngle` (and rate) written as
  `-BYD angle`; the `0x488` request read as `-DAS_steeringAngleRequest` before
  `Safety_TranslateTeslaSteerAngle`; torsion-bar torque in `0x370` negated too. Reason: socketd then
  stays byte-for-byte upstream Tesla, and the gateway is the one place that knows the BYD frame.
- Option B: negate in socketd's Tesla layer. Smaller diff, but socketd would no longer match a real
  Tesla, and the gateway's own limit checks would still see openpilot's angle mirrored.

Tests before the car moves:
1. Host test in the gateway repo: encode `0x370`/`0x129` from a known BYD angle, decode with openpilot's
   `tesla_model3_party.dbc` through socketd's `CarState`: +10 deg BYD (left) must read as +10 deg in
   openpilot.
2. Host test: openpilot requests +10 deg (left), socketd packs `0x488`, the gateway's decode and
   translate must produce a positive BYD `MPC_SteeringAngleCmd`.
3. Bench, wheels off the ground or car stopped: hand-turn left, openpilot shows a positive angle; a
   +2 deg request from a test tool turns the wheel left.

## B4: openpilot longitudinal on a car where the gateway never sends it

Problem: `CP.openpilotLongitudinalControl` follows `AlphaLongitudinalEnabled` (`card.py:135`); the
gateway never modifies `0x32E`, so openpilot's speed requests never reach the car while openpilot
behaves as if they do.

Proposal: socketd sets `openpilotLongitudinalControl = False` and `alphaLongitudinalAvailable = False`
for the Brown Panda Atto 3 (the toggle then cannot be turned on), until the gateway's `com/BYD_ATTO3`
really writes `0x32E` and a separate plan for that is approved. Stock ACC and AEB keep working.
Test: with the toggle set on, `CarParams` still reads long off and the UI shows stock ACC.

## B5: stock LKA/ELK frames dropped while openpilot is not steering

Problem: in OVERRIDE the gateway's TX hook checks the stock camera's own `0x1E2`/`0x316` and drops them
when a check fails (`gateway.c:582-588`), even when openpilot is not steering.

Proposal: in `BYD_ATTO3_TxHook`, when openpilot is not actively steering (`lateralActive` false and
`madsLateralActive` false), return `TRUE` for `0x1E2` and `0x316` before any check, so the stock frame
is forwarded unchanged, exactly as opendbc's `byd_fwd_hook` does on NGP10. The checks stay in force for
frames the gateway itself rewrites. Test: host test of the hook with OVERRIDE on and openpilot
disengaged: a stock `0x1E2` with a large ELK angle and a stock `0x316` with LKA active both pass
unchanged; on the bench, no EPS/LKA fault on the cluster with the gateway in OVERRIDE and openpilot off.

## What Tee decides

1. B1: Option A or B.
2. B4: lock longitudinal off for the Brown Panda Atto 3 now (yes/no).
3. B5: forward stock frames unchanged whenever openpilot is not steering (yes/no).

Answers go to `docs/DECISIONS.md`.
