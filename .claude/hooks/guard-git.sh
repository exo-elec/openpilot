#!/bin/bash
# PreToolUse hook (matcher: Bash). Enforces Tee's git rules deterministically.
# Exit 2 = block (stderr goes back to the agent). Exit 0 = no objection.
INPUT=$(cat)
if command -v jq >/dev/null 2>&1; then
  CMD=$(printf '%s' "$INPUT" | jq -er '.tool_input.command // ""') || { echo "Blocked: cannot read hook input" >&2; exit 2; }
else
  CMD=$(printf '%s' "$INPUT" | python3 -c 'import json,sys; print(json.load(sys.stdin).get("tool_input",{}).get("command",""))') \
    || { echo "Blocked: cannot read hook input (install jq or python3)" >&2; exit 2; }
fi
# Drop git's global options (-C <dir>, -c <key=val>) so "git -C x push -f" is checked like "git push -f".
CMD=$(printf '%s' "$CMD" | sed -E 's/git([[:space:]]+-[cC][[:space:]]+[^[:space:]]+)+/git/g')

block() { echo "Blocked by repo rule: $1" >&2; exit 2; }

# Only look at git commands.
printf '%s' "$CMD" | grep -Eq '(^|[;&|[:space:]])git[[:space:]]' || exit 0

# 1. Never force-push.
printf '%s' "$CMD" | grep -Eq 'git[[:space:]]+push[^;&|]*([[:space:]]-f([[:space:]]|$)|--force|[[:space:]]\+[^[:space:]]+)' \
  && block "never force-push (no -f, --force, --force-with-lease or +refspec)."

# 2. Never delete anything.
printf '%s' "$CMD" | grep -Eq 'git[[:space:]]+push[^;&|]*(--delete|[[:space:]]-d([[:space:]]|$)|[[:space:]]:[^[:space:]]+)' \
  && block "never delete remote branches or tags."
printf '%s' "$CMD" | grep -Eq 'git[[:space:]]+(branch|tag)[^;&|]*[[:space:]](-d|-D|--delete)([[:space:]]|$)' \
  && block "never delete branches or tags."
printf '%s' "$CMD" | grep -Eq 'git[[:space:]]+(reset[^;&|]*--hard|clean[^;&|]*-[a-zA-Z]*f|checkout[[:space:]]+--[[:space:]]+\.|restore[[:space:]]+\.|worktree[[:space:]]+remove|stash[[:space:]]+(drop|clear)|fetch[^;&|]*(--prune|-p([[:space:]]|$)))' \
  && block "never discard or delete work (reset --hard, clean -f, stash drop, prune...)."

# 3. Push gate: no new remote branches, not behind remote, verify must pass.
if printf '%s' "$CMD" | grep -Eq 'git[[:space:]]+push'; then
  REMOTE=origin
  git fetch "$REMOTE" --quiet 2>/dev/null
  # Refspecs named on the command line (words after "push" that are not options or the remote).
  SPECS=$(printf '%s' "$CMD" | sed -E 's/.*git[[:space:]]+push//; s/[;&|<>].*$//; s/[[:space:]][0-9]$//' | tr ' ' '\n' \
          | grep -Ev "^(-|$REMOTE\$|\$)")
  [ -z "$SPECS" ] && SPECS=$(git rev-parse --abbrev-ref HEAD 2>/dev/null)
  for SPEC in $SPECS; do
    SRC=${SPEC%%:*}; B=${SPEC##*:}; B=${B#refs/heads/}
    [ "$B" = "HEAD" ] && B=$(git rev-parse --abbrev-ref HEAD)
    git ls-remote --exit-code --heads "$REMOTE" "$B" >/dev/null 2>&1 \
      || block "'$B' does not exist on $REMOTE; no new remote branches. Merge forward into an existing main branch."
    git rev-parse --verify -q "$SRC^{commit}" >/dev/null \
      && { git merge-base --is-ancestor "$REMOTE/$B" "$SRC" \
           || block "'$SRC' is behind $REMOTE/$B. Fetch and merge the other agent's work first."; }
  done
  if [ -x "${CLAUDE_PROJECT_DIR:-.}/scripts/verify.sh" ]; then
    "${CLAUDE_PROJECT_DIR:-.}/scripts/verify.sh" >/tmp/verify-last.log 2>&1 \
      || block "scripts/verify.sh failed (see /tmp/verify-last.log). Do not push red."
  fi
fi
exit 0
