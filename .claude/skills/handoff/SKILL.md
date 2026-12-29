---
name: handoff
description: Use before stopping work, before a likely quota pause, after every push, after 3 failed fix rounds on one problem, and at about 60% context. Writes the handoff note another agent needs to continue without asking Tee.
---

Write `docs/handoff/YYYY-MM-DD-<agent>.md` (append if it exists), in English:

```
## <UTC time> <agent name> on <working branch>
Claimed: <files/areas, or "released">
Done: <one line per commit: hash, what>
Verify: <command, pass/fail, test counts>
Pushed to: <main branches and new tips>
Left to do: <ordered list>
Needs Tee (decision): <question, options>   (also add to docs/DECISIONS.md when answered)
Needs Tee (hardware test): <exact steps, expected result>
Risks / notes for reviewer: <anything surprising>
```

Commit the handoff together with the work and push it with the next
merge forward.
