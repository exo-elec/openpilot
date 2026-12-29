#!/bin/bash
# SessionStart hook (matcher: startup|resume|clear|compact).
# Stdout is added to the agent's context.
cd "${CLAUDE_PROJECT_DIR:-.}" || exit 0
git fetch --all --tags --quiet 2>/dev/null
echo "== Fetched latest from remotes. Branches that moved since your last merge:"
for M in $(git for-each-ref --format='%(refname:short)' refs/remotes/origin | grep -v HEAD); do
  N=$(git rev-list --count HEAD.."$M" 2>/dev/null)
  [ "${N:-0}" -gt 0 ] && echo "  $M: $N new commit(s)"
done
LATEST=$(ls -1t docs/handoff/*.md 2>/dev/null | head -1)
if [ -n "$LATEST" ]; then
  echo "== Latest handoff: $LATEST (first 60 lines)"
  head -60 "$LATEST"
fi
echo "== Run the resume-work skill before editing code."
SK=$(ls -1 .claude/skills 2>/dev/null | tr '\n' ' ')
[ -n "$SK" ] && echo "== Skills in this repo (use them automatically, see AGENTS.md 'Skills'): $SK"
exit 0
