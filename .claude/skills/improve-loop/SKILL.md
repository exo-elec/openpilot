---
name: improve-loop
description: Use when asked to make something faster, smaller, more accurate or more reliable, or when a task gives a metric to improve. Runs a measured loop (baseline, one change, measure, keep or revert, record) until the stop criteria are met.
---

Never start without all three written at the top of the progress file:
- **Goal**: what should get better, in Tee's words.
- **Metric**: one command that prints one number, e.g. `scripts/measure.sh`
  (cycle count, flash bytes, SIL score, accuracy on the hold-out set, FPS).
- **Stop**: target value, plus a round cap (default 5 rounds).
If Tee gave no metric, propose one in the handoff and stop; don't invent a goal.

Progress file: `docs/progress/<task>.md` with a results table:
`| round | change | metric before | after | kept/reverted | commit |`

Loop:
1. **Baseline**: run verify and the metric on the untouched code; record it.
2. **Profile**: find where the cost or error actually is (profiler, timing,
   confusion matrix, failing cases). Don't guess.
3. **Change**: fix the single highest-impact point. One idea per round,
   one local commit per round.
4. **Measure**: run `scripts/verify.sh`, then the metric, same inputs as baseline.
5. **Keep or revert**: keep only if verify is green and the metric improved.
   Otherwise `git revert --no-edit HEAD` (adds a commit; never reset or delete).
6. **Record** the row in the table, with the reason.
7. **Stop?** Target met, round cap reached, or the circuit breaker in
   AGENTS.md ("How to work" rule 4) fires: write the report (best result, what worked, what didn't).
   Else go to 2.

Hard rules:
- The metric, the test data and the tests are fixed for the whole loop.
  Changing them to win is a failed round, not an improvement.
- Hardware or car-moving code: the loop may only run in SIL or on the host.
  Board and road results come from Tee via `road-test-card`;
  ADAS safety paths still need `safety-gate`.
- Unattended runs: use `/goal <metric> reaches <target> and scripts/verify.sh
  passes, or stop after <N> turns`. Keep N small to save credits.
- Merge forward only kept rounds, with the normal `merge-forward` skill.
