---
name: peer-review
description: Use before merging forward and when asked to review the other agent's work. Reviews a diff in a fresh context for correctness, tests and safety. Review-only; never merges or pushes.
context: fork
agent: reviewer
---

Review `git diff origin/<main>...HEAD` (or the commit range given).
Standard: approve when the change clearly improves code health; perfection
is not required.

Check, in order:
1. Does it do what the handoff says? Any behaviour change not mentioned?
2. Correctness: overflow, units, fixed-point scaling, timing, ISR/shared data,
   null/stale data handling.
3. Tests: is there a test for the change, and did verify run green?
4. Conflicts with the other agent's recent commits (semantic, not only textual).
5. ADAS: does it touch a safety path? If yes, was `safety-gate` run?

Output: BLOCKING findings (must fix), NON-BLOCKING suggestions, and one line
verdict: APPROVE or CHANGES NEEDED. Do not edit files.
