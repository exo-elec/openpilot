# CLAUDE.md

## Branch purpose

This branch is `dev/EDP10`: **stable DragonPilot 0.10.0 car-protocol verification baseline ONLY** (original comma 3, `2160x1080`).

- **Allowed:** `opendbc_repo/` car ports, DBCs, Panda safety modes (`byd.h`, `chery.h`, and new car ports), `panda/` CAN driver hooks, protocol/safety tests, CAN capture/HIL logs, and synced branch docs.
- **NOT allowed:** ANY change to `selfdrive/`, `system/`, `common/`, `cereal/`, `third_party/`, UI, theme, layout, ADAS add-ons (`VTSC`/`MTSC`/`MSLC`/`mapd`/`BRSC`/`TJA`/`CAT`/`BlinkerPause`/etc.), BLE, PLP, or Chestnut. Keep the DragonPilot 0.10.0 core completely untouched so car-protocol tests stay clean and isolated.
- Standalone history — not part of the `NGP10 -> EOP10 -> 01M -> 02M` rebase chain. Read `docs/BRANCH_PURPOSES.md` for every branch's rules.

## Review

- **Scrutinize (`/scrutinize`).** Skill at `.claude/skills/scrutinize/SKILL.md`. Use it for every review, audit, sanity check or second opinion on a plan, PR, diff or design, and run it on your own non-trivial changes before reporting them done.
