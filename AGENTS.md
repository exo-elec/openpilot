# AGENTS.md

Read by every coding agent (Claude Code, Codex, others). `CLAUDE.md` starts
with `@AGENTS.md` and adds branch-specific notes. Keep this file short; move
detail to `docs/`.

## Project
exo-elec/openpilot: the owner's openpilot 1.0 fork. openpilot is the actuator:
it drives the car on the real road and reports what it sees. NavPilot (an
Android app on the car's T-Box, its own GPS, no Google or phone services) does
all navigation: maps, routing, search, guidance. openpilot only receives the
route ahead from NavPilot; nothing for navigation is installed on openpilot.
Scope (owner, 2026-12-28): openpilot does driving only, plus at most odometer
and trip totals. Trip planning, battery state of charge, range, charging
planning and every OBD-II feature belong to NavPilot. Do not add them here;
the ones still in openpilot are listed in `docs/eop/NAVPILOT_SCOPE.md`.

Four main branches, carried by merge forward `dev/NGP10 -> dev/EOP10 -> dev/01M -> dev/02M`:
- `dev/NGP10`: base. A Chinese comma 3 clone (no driver camera; driver
  monitoring is steering/pedal activity). Hardware-independent work lands here
  first and is proven on the clone.
- `dev/EOP10`: the owner's RK3588 ExoPilot 01 (1024x600).
- `dev/01M`: v2 hardware (RK3588) and UI.
- `dev/02M`: v2 hardware (RK3576, 1600x600) and UI.
The four branches are intentional. Do not propose merging or reducing them.
`exo-elec/nagasware` is reference only (owner, 2026-12-20): its PyQt5 HMI is the design reference for this UI;
nobody develops nagasware. Map: `docs/eop/05_Features/NAGASWARE_UI_REFERENCE.md`.
`dev/EDP10` is a separate, untouched DragonPilot car-protocol baseline.
Details: `docs/BRANCH_PURPOSES.md`.

## Owner
Tee tests on real hardware and does not review code. Agents review each
other. Ask Tee only for hardware results or decisions; record every answer
in `docs/DECISIONS.md` so nobody asks twice.

## Commands
- Verify (must pass before every push): `scripts/verify.sh` (needs a built tree)
- Build: `scons -j$(nproc)`
- Tests: `python3 -m pytest <path>`; the local gate is `./test.sh` where present

## Git rules (hard rules, also enforced by `.claude/hooks/guard-git.sh`)
1. At start and on every resume: `git fetch --all` (no prune), read
   `docs/tasks/WORKING.md` and the latest note in `docs/handoff/`, then claim
   your files in `WORKING.md`.
2. Work on a local working branch. Do not create new remote branches.
3. Before push: fetch again, merge the latest `dev/<branch>` into your branch,
   run `scripts/verify.sh`, then merge into `dev/<branch>` (fast-forward or
   merge commit), push, and merge forward to the later branches.
   No rebase of pushed commits.
4. Never force-push. Never delete anything: no branch or tag deletion,
   no `reset --hard`, no `clean -f`.
5. Push small, at least once per work session, so the other agent sees it.
6. Review-only work never merges or pushes.
7. New shared code goes on `dev/NGP10` first; `exopilot/tools/lineage.py`
   fails if a portable NGP10 file is edited on a later branch.

## How to work (owner, 2026-12-29)
1. Size: a 1-2 line fix is done directly. Bigger work gets a short plan first (a few lines in the
   handoff or the chat), to save credits.
2. Tee approves the plan before coding only for code that moves the car: opendbc/panda safety,
   control and actuation limits, driver monitoring, and commands from NavPilot to openpilot.
   Everything else keeps going without asking.
3. The reviewer is read-only and never deletes, skips or weakens a test to make it pass.
4. Circuit breaker: after 3 failed fix rounds on the same problem, stop, write the handoff
   (what was tried, what failed, the next idea) and move on.
5. Context: at about 60% of the context window, write the handoff and continue in a fresh session.

## Skills: use them without being asked
- Start of session, resume, after compact: `resume-work`
- Before any non-trivial approach, after 2 failed tries, before "done": ask the `advisor` subagent
- Task names a metric, or "faster / smaller / more accurate": `improve-loop` (SIL or replay only;
  never improve a metric by loosening a limit or a test; `safety-gate` still applies)
- Ready to push: `merge-forward` (it calls `peer-review`, `scrutinize` for UI changes, `safety-gate`
  for ADAS safety paths)
- Before stopping or at ~60% context: `handoff`
- Repo-specific: `safety-gate` (vehicle motion, driver monitoring), `road-test-card` (anything that
  needs the real car), `qt5-automotive-ui` and `qt5-cpp-review` (anything under `selfdrive/ui/`)

## UX notes
The screen is used by the driver, in the car, while driving. Everything onroad must be readable at a
glance in under 2 s. Never hide or cover a safety warning, an alert or the driver-monitoring state;
add no new alert that distracts. Offroad screens are used parked, often by voice-first owners: plain
words, large touch targets.

## Review
Before merging forward, a fresh-context reviewer (subagent `reviewer`, or
the `peer-review` skill) checks the diff. Approve when it clearly improves
code health; fix any blocking finding first.

## Handoff (write before stopping)
File: `docs/handoff/YYYY-MM-DD-<agent>.md`, using the `handoff` skill.
Must list: what changed (commits), verify output, claimed files released,
what is left, decisions needed from Tee, hardware tests for Tee.

## Language
Everything in the repo is in English: code, comments, commits, docs.

## Safety
See `docs/SAFETY.md`. Changes to safety paths need the `safety-gate` skill
before merge forward. Never weaken driver monitoring or actuation limits.
Signs: modelV2 positions are y-right; every `yRel` is y-left; openpilot's desired curvature
(`modelV2.action.desiredCurvature`, `controlsState.curvature`) is positive to the RIGHT. Convert once at the
boundary when mixing with left-positive geometry (a 2026-12-20 mix-up made the rule channel and the MetaDrive
test steer the wrong way).
