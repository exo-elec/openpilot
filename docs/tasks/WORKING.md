# Who is working on what

Read this before you start; edit it when you claim, hand off or finish a task (owner, 2026-12-20). Fetch all
remote branches first: another agent may have pushed since. Push work in progress to your own branch, never
only to a local worktree, so the next agent can see and merge it. Land on `dev/*` by merging forward only.

| Task | Branch | Agent | Since | State |
|---|---|---|---|---|
| Onroad screen clears values whose source stopped (HUD speed, path, leads, speed limit) | `claude/project-thread-uw3uvr` (EOP10) | Claude, thread "openpilot งานที่เหลือ" | 2026-12-20 | paused (owner, 2026-12-20): the next row's version is used instead |
| UI expiry, engagement badge, unknown accessory states, side-camera view on blinker | local worktrees `local/ui-expiry-{EOP10,01M,02M}` (uncommitted, `/workspace/Pilot/changes`), notes on `docs/pilot-ui-drive-view-20261219` | agent on the owner's machine | 2026-12-19 | chosen for EOP10/01M/02M; **push it to its own branch** so others can review and merge it. Then the hardware-independent part (HUD speed/path/lead expiry) is brought down to NGP10 and merged forward |
| BYD Atto 3 on NGP10 | `exo-elec/opendbc` `claude/ngp10-byd-4b203ff` (`b68a9485`, on `4b203ff`); `dev/NGP10` points `opendbc_repo` at it | Claude, thread "openpilot งานที่เหลือ" | 2026-12-20 | done on host (opendbc tests, panda `3dc2138` F4+H7 firmware builds); not yet run on the clone or the car |
| Scarab drifts left in the MetaDrive closed loop (xfail) | none | unclaimed | | open |

Open items for the owner to decide (driver activity monitor, 2026-12-20):
- Below 11 m/s (about 40 km/h) the awareness timer does not run, so hands-off is unlimited in slow traffic.
- No lockout after repeated final warnings; upstream's camera monitor blocks re-engaging after several.
