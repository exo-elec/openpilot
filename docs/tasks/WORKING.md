# Who is working on what

Read this before you start; edit it when you claim, hand off or finish a task (owner, 2026-12-20). Fetch all
remote branches first: another agent may have pushed since. Push work in progress to your own branch, never
only to a local worktree, so the next agent can see and merge it. Land on `dev/*` by merging forward only.

| Task | Branch | Agent | Since | State |
|---|---|---|---|---|
| Onroad screen clears values whose source stopped (HUD speed, path, leads, speed limit) | `claude/project-thread-uw3uvr` (EOP10), `claude/ngp10-onroad-freshness` (NGP10, local) | Claude, thread "openpilot งานที่เหลือ" | 2026-12-20 | on hold: overlaps the next row; owner to pick one |
| UI expiry, engagement badge, unknown accessory states, side-camera view on blinker | local worktrees `local/ui-expiry-{EOP10,01M,02M}` (uncommitted), notes on `docs/pilot-ui-drive-view-20261219` | agent on the owner's machine | 2026-12-19 | in progress, not pushed |
| BYD on NGP10 via `exo-elec/opendbc` branch on `4b203ff` | none yet | Claude, thread "openpilot งานที่เหลือ" | 2026-12-20 | next |
| Scarab drifts left in the MetaDrive closed loop (xfail) | none | unclaimed | | open |

Open items for the owner to decide (driver activity monitor, 2026-12-20):
- Below 11 m/s (about 40 km/h) the awareness timer does not run, so hands-off is unlimited in slow traffic.
- No lockout after repeated final warnings; upstream's camera monitor blocks re-engaging after several.
