---
name: safety-gate
description: Use before merging forward any change that can affect vehicle motion or driver takeover in the ADAS repos - opendbc safety, panda safety, car ports (BYD), controls and actuator limits, driver monitoring, longitudinal or lateral planners, and the NavPilot-to-openpilot command interface.
---

Hard rules (from openpilot docs/SAFETY.md):
- The driver must always be able to take over immediately (brake, cancel,
  steering override).
- Actuation stays within limits so the path cannot change faster than a
  driver can react.
- Never disable or weaken driver monitoring or excessive-actuation checks.
- If `opendbc/safety/` changes: the full safety test suite must pass, and
  new behaviour needs new tests.

NavPilot rules (Tee's architecture): NavPilot commands, openpilot actuates.
openpilot/panda enforce their own limits whatever NavPilot sends. Missing,
stale or implausible GPS/map data means "no command", never "keep last".

Steps:
1. List changed files on a safety path. If none, stop: gate not needed.
2. Run the safety tests and replay/SIL tests (metadrive, process replay).
   Paste pass/fail counts into the handoff.
3. Run the `reviewer` subagent with focus on the rules above. Any BLOCKING
   finding stops the merge forward.
4. Safety C code: MISRA C:2012 check, no new violations.
5. Write a `road-test-card` before Tee drives it.
