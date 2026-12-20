# CLAUDE.md

## Branch purpose

This branch is `dev/NGP10`: **test firmware jig on the comma 3 (2160x1080) — no BLE,
no PLP, no `monod`/Tinygrad YOLO, no `gridd`/`pathd`/rule-based pipeline, and no
stereo/side-camera ADAS (`AEB`, `TLSC`, `RCSC`, `SQSC`, `BSD`, `LHLC`); supports the
direct Chestnut eGPU (USB-C) driving-model accelerator plus Comma-3 driving add-ons**
(`VTSC`, `MTSC`, `MSLC`, `NSLC`, `BRSC`, `DDSC`, `DLON`, `DLAT`, `ALCC`, `TJA`,
`SOC`, `RED`, `CAT`, `DriveMode`, `SAM/driveractivityd`, panda, shared colour-only light
palette `selfdrive/ui/qt/palette.h`). RKNN `monod` → stereo/`gridd`/`surfaced` → `pathd`
and the stereo/rule-based ADAS stack (`AEB`, `TLSC`, `RCSC`, `SQSC`, `BSD`, `LHLC`,
`AdaptD`, `SafetyManager`) start on `dev/EOP10`. Read `docs/BRANCH_PURPOSES.md` for every
branch's purpose and limits before editing; work on the lineage branches directly.

## Working with other agents (owner, 2026-12-20)

- Fetch every remote branch before you start and again before you push: other agents work in parallel.
- Claim your work in `docs/tasks/WORKING.md` (task, branch, agent, date) and push work in progress to
  your own branch (`claude/...`, `codex/...`); nothing stays only in a local worktree.
- Land on `dev/*` by merging forward (`NGP10 -> EOP10 -> 01M -> 02M`); never rebase or force-push them.
- End each session with a handoff in `docs/tasks/<branch>.md`, and record every owner decision in
  `docs/BRANCH_PURPOSES.md` ("Owner decisions") and here, so the owner does not repeat it.
- Base first: prove hardware-independent work on `NGP10` (comma 3 clone, no driver camera), then carry it up.

## Review

These add to any review or model-routing rules above (for example a local inference stack or a deep-review tier); follow those first.

- **Scrutinize (`/scrutinize`).** Skill at `.claude/skills/scrutinize/SKILL.md`. Use it for every review, audit, sanity check or second opinion on a plan, PR, diff or design, and run it on your own non-trivial changes before reporting them done.

## Qt5 UX/UI Design & Review

- **Qt5 Automotive UI (`/qt5-automotive-ui`).** Skill at `.claude/skills/qt5-automotive-ui/SKILL.md`. Follow it for any layout, styling, HUD, settings, theme token, or QSS change under `selfdrive/ui/` or `selfdrive/assets/qss/`. See `docs/BRANCH_PURPOSES.md` and `exopilot/docs/UXUI_MIGRATION_LINEAGE.md` for the single light theme (`selfdrive/ui/qt/palette.h`) and gradual `NGP10 → EOP10 → 01M → 02M` migration contract.
- **Qt5 C++ Review (`/qt5-cpp-review`).** Skill at `.claude/skills/qt5-cpp-review/SKILL.md`. Run its deterministic linter (`python3 .claude/skills/qt5-cpp-review/references/lint-scripts/qt5_ui_lint.py`) and checklist before committing UI changes.
