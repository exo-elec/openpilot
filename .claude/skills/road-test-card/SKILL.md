---
name: road-test-card
description: Use when a change needs testing in the real car. Writes a short card Tee can follow by voice, with what changed, where to test, what to expect and how to take over.
---

Add to the handoff under "Needs Tee (hardware test)":

```
Road test: <name>   Build: <repo>@<commit> on <branch>
Changed: <one sentence, plain words>
Where: <empty road / parking lot / highway, speed range>
Before driving: <bench check, e.g. engage in park, check HUD clears>
Expect: <what the car should do>
Take over if: <exact symptom>; take over by braking or cancel.
Report: pass/fail and what you saw.
```

Start with the lowest-risk place (parking lot, low speed) and only widen
after a pass is recorded in `docs/DECISIONS.md`.
