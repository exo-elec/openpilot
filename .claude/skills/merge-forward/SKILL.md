---
name: merge-forward
description: Use when local work is ready to go into the main branch(es). Fetches, merges latest main, runs verify, gets review, then merges forward and pushes without force.
---

Never force-push, never delete, never push a branch that does not already
exist on the remote.

1. `git fetch --all`. Merge every updated `origin/<main>` into the local
   working branch.
2. Run `scripts/verify.sh`. If it fails, fix and repeat. Do not push red.
3. Run the `peer-review` skill (or the `reviewer` subagent) on
   `git diff origin/<main>...HEAD`. Fix blocking findings.
4. ADAS repos: if the diff touches a safety path, run `safety-gate` first.
   If the diff touches a screen, GUI, chart or display, also run `scrutinize`.
5. For each main branch in the repo's merge-forward order:
   `git checkout <main> && git merge --ff-only origin/<main>` then
   `git merge --no-ff <working-branch>` and `git push origin <main>`.
   If the push is rejected because main moved, go back to step 1.
6. Record commit hashes and the verify summary in the handoff.
