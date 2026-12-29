@AGENTS.md

# CLAUDE.md

## How to work (owner, 2026-12-29)
The five rules are in `AGENTS.md` (imported above): size tiers, Tee's plan approval only for code
that moves the car, a read-only reviewer that never weakens tests, stop after 3 failed fix rounds,
and a handoff at about 60% context.
Skills run without being asked (map in `AGENTS.md` "Skills"); UI work follows its "UX notes".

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

Git workflow, in every exo-elec repo (owner typed "All repos merge forward", 2026-12-20):
- **Working branches are local only.** Do not push new remote branches. Commit on your local working branch,
  `git fetch origin` (no prune; nothing is deleted), merge the latest target branch (`dev/<branch>` here, `master` in most other repos)
  into it, test, then push the result into that branch (fast-forward or merge commit) and merge it forward
  (`NGP10 -> EOP10 -> 01M -> 02M` here). Never rebase, rewrite, force-push or delete a shared branch.
- Fetch before you start, before you resume after a pause and again before you push: other agents work in
  parallel. Claim your slice in `docs/tasks/WORKING.md` and push the claim before editing code, with
  `touching:` (files), `safe-parallel:`, `next:` and a state (`active`, `paused`, `review`, `landed`).
  If a quota pause stops you mid-edit, mark the slice `paused / local-only`; others pick independent work.
- If two agents change the same behaviour, keep one coherent implementation and review the other's.
  Agents review each other's code; the owner tests on hardware.
- End each session with a handoff in `docs/tasks/<branch>.md`, and record every owner decision in
  `docs/BRANCH_PURPOSES.md` ("Owner decisions") and here, so the owner does not repeat it.
- **Everything written into the repo is English** (docs, notes, handoffs, `WORKING.md`, commit messages, code
  comments), though the owner talks with agents in Thai.
- Base first: prove hardware-independent work on `NGP10` (comma 3 clone, no driver camera), then carry it up.

NavPilot architecture (owner, voice call relayed by the main channel, 2026-12-20):
- NavPilot uses its own hardware GPS; no Google or phone location services.
- NavPilot is the brain: it plans and commands openpilot. openpilot is the actuator on the real road and
  reports the real world back to NavPilot. The direction is toward an HD map.
- NavPilot does all navigation as an Android app on the T-Box (offline Thailand map, routing, search, guidance,
  about 1 GB inside the APK). openpilot only receives the route ahead; nothing new is installed on openpilot.
- Scope (2026-12-28): openpilot = driving, plus at most odometer/trip totals. Trip planning, SOC, range, charging
  planning and all OBD-II features (including reading a BLE ELM327) live in NavPilot. Existing openpilot code for
  them is marked as moving, not deleted: `docs/eop/NAVPILOT_SCOPE.md`.
- Workflow files: `AGENTS.md`, `.claude/` (git guard hook, reviewer agent, handoff/merge-forward/peer-review/
  safety-gate skills), `scripts/verify.sh`, `docs/DECISIONS.md`, `docs/handoff/`.

## Review

These add to any review or model-routing rules above (for example a local inference stack or a deep-review tier); follow those first.

- **Scrutinize (`/scrutinize`).** Skill at `.claude/skills/scrutinize/SKILL.md`. Use it for every review, audit, sanity check or second opinion on a plan, PR, diff or design, and run it on your own non-trivial changes before reporting them done.

## Qt5 UX/UI Design & Review

- **Qt5 Automotive UI (`/qt5-automotive-ui`).** Skill at `.claude/skills/qt5-automotive-ui/SKILL.md`. Follow it for any layout, styling, HUD, settings, theme token, or QSS change under `selfdrive/ui/` or `selfdrive/assets/qss/`. See `docs/BRANCH_PURPOSES.md` and `exopilot/docs/UXUI_MIGRATION_LINEAGE.md` for the single light theme (`selfdrive/ui/qt/palette.h`) and gradual `NGP10 → EOP10 → 01M → 02M` migration contract.
- **Qt5 C++ Review (`/qt5-cpp-review`).** Skill at `.claude/skills/qt5-cpp-review/SKILL.md`. Run its deterministic linter (`python3 .claude/skills/qt5-cpp-review/references/lint-scripts/qt5_ui_lint.py`) and checklist before committing UI changes.
