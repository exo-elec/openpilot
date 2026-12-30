# Handoff 2026-12-30: whole-stack integration check (Claude, thread "integration check")

Read-only review. Report: `docs/integration/INTEGRATION_CHECK_2026-12-30.md` (written in checkpoints).

## Done so far
- Branch map for every repo and which commits the stack pins (report section 1).
- BYD Atto 3 on both paths: NGP10 + opendbc `b68a9485`, and EOP10 socketd + TC275_BrownPanda
  `com/BYD_ATTO3` `23ef983` (report section 2). Top items: B1 mirrored steering sign on the Brown Panda
  path, B2 socketd calls hardware methods that do not exist, B3 no bus 2, B4 longitudinal toggle that
  the gateway ignores, B5 stock LKA/ELK frames dropped in OVERRIDE while openpilot is not steering.

## Verify
Docs only. `scripts/verify.sh` steps 1-3 (merge markers, ruff on changed Python: none, lineage 56/56) pass;
step 4 needs a built tree (`scons`), not built in this cloud session. Test runs: report section 5.

## Claimed files
`docs/integration/INTEGRATION_CHECK_2026-12-30.md`, this handoff, one row in `docs/tasks/WORKING.md`.

- Message contracts (report section 3), UX walk-through (section 4), cloud runs (section 5),
  road-test card (section 6), plan items for Tee (section 7).

## Left
- Re-run the PLP registry diff after the openpilot LAN thread lands service 10 (C1).
- Build openpilot (`scons`) and re-run MetaDrive MD-1..MD-5 + CornerPilot 3D on today's EOP10.
- NavPilot `flutter test` needs a Flutter toolchain (not in this container).

## Decisions for Tee
B1, B4, B5 change what moves the car: plan items, need Tee's OK before anyone codes them.

## Hardware tests for Tee
Lifted-wheel steering sign test on the Brown Panda path before any EOP10 drive (B1).
