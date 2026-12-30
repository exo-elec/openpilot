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
| Nagasware UI reference map + glance overlays (set-speed popup, blinker arrows, edge alert border) | map on `dev/NGP10`; code on `dev/01M` b7752e820, `dev/02M` 79b018c73 | Claude, thread "openpilot remaining jobs" | 2026-12-20 | review: the UI-expiry agent checks the `onroad_home` hunks (handoff 2026-12-20); needs a full UI build and screenshots |
| NavPilot -> openpilot map-horizon link check | `dev/NGP10` (`map_horizon.py`), `dev/EOP10` (`plp/locate.py`), merged forward | Claude, thread "openpilot remaining jobs" | 2026-12-20 | done on openpilot; NavPilot side: resend the window before its 30 s life ends (handoff) |
| BYD Atto 3 on NGP10 | `exo-elec/opendbc` `claude/ngp10-byd-4b203ff` (`b68a9485`, on `4b203ff`); `dev/NGP10` points `opendbc_repo` at it | Claude, thread "openpilot remaining jobs" | 2026-12-20 | done on host (opendbc tests, panda `3dc2138` F4+H7 firmware builds); not yet run on the clone or the car |
| Scarab drifts left in the MetaDrive closed loop | `dev/EOP10` | Claude, thread "openpilot remaining jobs" | 2026-12-20 | done: the test had openpilot's curvature sign backwards (right positive); fixed with the same mix-up in the rule channel; the test passes, xfail removed |
| NGP10 audit port, EOP10 pathd/rule-channel fixes, closed-loop fault simulation | `dev/NGP10`, merged forward | Claude | 2026-12-23 | done on host, not on a car (handoff 2026-12-23) |
| NavPilot LAN contract (net service 10, sealing, TLS 5601/5602), feature x state matrix, T-Box SIM uplink, speed-limit display | `dev/EOP10`, merged forward to 01M/02M | Claude, thread "openpilot LAN link, matrix, speed" | 2026-12-30 | landed (EOP10 e25c44c, 01M 99bcd3e, 02M 829c127). Next, free to claim: lane advice part A display + phase 1 suggest-only (approved by Tee 2026-12-30, `docs/eop/05_Features/LANE_ADVICE_PLAN.md`); settings UX refactor (`docs/eop/05_Features/UX_SETTINGS_REFACTOR_PLAN.md`, 01M first) |
| Whole-stack integration check (openpilot, NavPilot, CornerPilot, MetaDrive, opendbc, Brown Panda, BYD stock ADAS, UX) | report + plan in `docs/integration/` on `dev/NGP10`, merged forward; B2/B3 code on `dev/EOP10` | Claude, thread "integration check" | 2026-12-30 | active; touching: `docs/integration/INTEGRATION_CHECK_2026-12-30.md`, `docs/integration/PLAN_BROWNPANDA_ATTO3_2026-12-30.md`, `docs/handoff/2026-12-30-integration.md`, and on `dev/EOP10` `system/socketd/socketd.py`, `system/hardware/rockchip_base.py`, new `system/socketd/tests/test_can_interfaces.py` (B2 CAN interface methods, B3 interface-to-bus map); asked the openpilot thread before touching `exopilot/system/plp/companion.py` (U1 drive.alert); safe-parallel: everything else; next: B2/B3, MetaDrive re-run |
| Lane advice part A (display) + phase 1 suggest-only (chime, blinker prompt), then settings UX refactor (01M first) | `dev/EOP10` (lane advice), `dev/01M` then `dev/02M` (UX) | Claude, thread "openpilot lane advice + settings" | 2026-12-30 | active; touching: `exopilot/selfdrive/navigation/lane_advice.py` (new), `system/bluetoothd/bluetoothd.py` (wiring), `selfdrive/soundd/soundd.py` (one prompt tone), `selfdrive/ui/qt/onroad/hud.*`, `selfdrive/ui/qt/offroad/exopilot_panel.cc`, `common/params_keys.h`, `selfdrive/ui/settings/descriptor.py`, `exopilot/common/param_names.py`, lane advice/UX plan docs; safe-parallel: everything else; next: UX tab bar on 01M |

Open items for the owner to decide (driver activity monitor, 2026-12-20):
- Below 11 m/s (about 40 km/h) the awareness timer does not run, so hands-off is unlimited in slow traffic.
- No lockout after repeated final warnings; upstream's camera monitor blocks re-engaging after several.
