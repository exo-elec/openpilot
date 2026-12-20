---
name: resume-work
description: Use at the start of every session and after any pause, quota stop or auto-resume, before touching code. Fetches the latest work from the other agents, reads the newest handoff and claims files.
---

1. `git fetch --all --tags` (do not prune; nothing is deleted).
2. For each main branch, compare `git log --oneline HEAD..origin/<main>`.
   If the other agent pushed, merge `origin/<main>` into your local working
   branch now. Resolve conflicts by keeping both agents' intent; if unsure,
   stop and write the conflict into the handoff instead of guessing.
3. Read the newest file in `docs/handoff/` and `docs/DECISIONS.md`.
4. Run `scripts/verify.sh` to confirm the starting point is green. If it is
   red before you changed anything, record that in the handoff first.
5. Add a "Claimed" line to your handoff draft: files or areas you will edit.
   Skip anything another agent has claimed in the last 24 hours.
