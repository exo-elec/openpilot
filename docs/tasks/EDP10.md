# dev/EDP10 tasks

Purpose: **stable DragonPilot 0.10.0 baseline for verifying car protocols ported into
`opendbc` + Panda safety ONLY** (original comma 3, `2160x1080`). Own standalone history,
not in the `NGP10 -> EOP10 -> 01M -> 02M` rebase chain. Rules for every branch:
`docs/BRANCH_PURPOSES.md`.

| # | Task | Status | Notes |
|---|---|---|---|
| 1 | Strip all non-protocol ADAS add-ons (`VTSC`/`MTSC`/`MSLC`/`mapd`/`BRSC`/`TJA`/`CAT`/`BlinkerPause`/`dp_panel`/`selfdrive/` edits) back to pure DragonPilot `549577a29d` + `423ea56494` (`opendbc_repo/` + `panda/`) | done | Zero `selfdrive/`/`system/`/`third_party/`/UI diffs vs DragonPilot 0.10.0; `0` `.github/workflows/` |
| 2 | Verify BYD Atto 3 & Chery/Omoda/iCaur/JAECOO `opendbc` + Panda `libsafety.so` suite | done | `101 passed, 4 skipped, 0 failed` (`libsafety.so` `-Wall -Wextra -Werror`) |
| 3 | Add & verify future car protocol ports into `opendbc_repo/` + `panda/` safety | ongoing | Add each new car's DBC, `car/<brand>/`, `safety/modes/<brand>.h`, and host tests here first |
| 4 | Physical comma 3 CAN capture & HIL validation (BYD Atto 3 / Chery / new ports) | pending hardware | Follow `exopilot/docs/BYD_ATTO3_HIL_CHECKLIST.md` & `MANUAL_CAPTURE_VALIDATION.md` |

Not here: `selfdrive/` changes, ADAS add-ons, UI, theme, layout, BLE, PLP, Chestnut.

## Handoff (2026-12-13)

- **Done:** Reset `dev/EDP10` cleanly back to `423ea56494` (untouched DragonPilot 0.10.0 `549577a29d` + 32-file BYD Atto 3 & Chery/Omoda/iCaur/JAECOO `opendbc_repo/` + `panda/` protocol layer), removing all 93 non-protocol add-on/UI/`mapd` files (`-14.6k` lines & `-44 MB` binaries) that already live on `dev/NGP10`. Verified C `libsafety.so` (`-Wall -Wextra -Werror`) + `101 passed, 4 skipped` across BYD & Chery protocol/safety suites, and wrote clean protocol-only `README.md`, `CLAUDE.md`, `docs/BRANCH_PURPOSES.md`, and `docs/tasks/EDP10.md`.
- **Next:** Use `dev/EDP10` strictly to port and verify each new vehicle's `opendbc` DBC/interface and Panda safety mode on comma 3 before promoting verified ports upstream.
