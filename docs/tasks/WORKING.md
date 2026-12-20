# Who is working on what

Read this before you start; edit it when you claim, hand off or finish a task. Fetch all remote branches first:
another agent may have pushed since. Working branches stay **local**: no new remote branches. Commit locally,
merge the latest `dev/<branch>` in, test, push to `dev/<branch>`, then merge forward (`NGP10 -> EOP10 -> 01M ->
02M`). Never rebase, force-push or delete `dev/*`. Push your claim here before editing code, with `touching:`
(files), `safe-parallel:` and `next:` in the State column. Full rules: `CLAUDE.md` ("Working with other agents").

Remote topic branches made before this rule, kept until the owner decides: `claude/project-thread-uw3uvr` (paused
HUD fix and notes), `claude/determined-ramanujan-tjd3be` (pre-rewrite, superseded), `docs/pilot-ui-drive-view-20261219`
(UI review notes, merged into `dev/EOP10`), and in `exo-elec/opendbc` `claude/ngp10-byd-4b203ff`, which **must stay**:
`dev/NGP10`'s `opendbc_repo` points at its commit `b68a9485`.

| Task | Branch | Agent | Since | State |
|---|---|---|---|---|
| Onroad screen clears values whose source stopped (HUD speed, path, leads, speed limit) | `claude/project-thread-uw3uvr` (EOP10) | Claude, thread "openpilot remaining jobs" | 2026-12-20 | paused (owner, 2026-12-20): the next row's version is used instead |
| UI expiry, engagement badge, unknown accessory states, side-camera view on blinker | local worktrees `local/ui-expiry-{EOP10,01M,02M}` (uncommitted, `/workspace/Pilot/changes`), notes on `docs/pilot-ui-drive-view-20261219` | agent on the owner's machine | 2026-12-19 | chosen for EOP10/01M/02M; **commit it and push it into `dev/EOP10`** (merge forward to 01M/02M) so others can review it. Then the hardware-independent part (HUD speed/path/lead expiry) is brought down to NGP10 and merged forward |
| Agent workflow pack (AGENTS.md, `.claude/` hooks, agents, skills, `scripts/verify.sh`, `docs/DECISIONS.md`) | `dev/NGP10`, merged forward | Claude, thread "openpilot remaining jobs" | 2026-12-20 | done |
| BYD Atto 3 on NGP10 | `exo-elec/opendbc` `claude/ngp10-byd-4b203ff` (`b68a9485`, on `4b203ff`); `dev/NGP10` points `opendbc_repo` at it | Claude, thread "openpilot remaining jobs" | 2026-12-20 | done on host (opendbc tests, panda `3dc2138` F4+H7 firmware builds); not yet run on the clone or the car |
| Scarab drifts left in the MetaDrive closed loop (xfail) | local | Claude, thread "openpilot remaining jobs" | 2026-12-20 | paused, findings in `docs/handoff/2026-12-20-claude.md`: the model asks for a small steady left lateral accel (+0.01 to +0.05 m/s^2) while it sees itself centred, and mirroring the camera image does not change that sign, so the drift does not come from the image; next: traffic-convention / desire / action_t inputs and the curvature-to-steer mapping; safe-parallel: anything else |

Open items for the owner to decide (driver activity monitor, 2026-12-20):
- Below 11 m/s (about 40 km/h) the awareness timer does not run, so hands-off is unlimited in slow traffic.
- No lockout after repeated final warnings; upstream's camera monitor blocks re-engaging after several.
