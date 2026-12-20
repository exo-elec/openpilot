#!/usr/bin/env bash
# Fast pre-push gate for every dev/* branch (runs in well under 15 minutes).
# Exits non-zero on the first failure. The guard-git hook runs it before every push.
# Needs a built dev tree (scons) for the unit tests; on an unbuilt tree it fails
# and says so instead of passing silently.
set -euo pipefail
cd "$(dirname "$0")/.."
PY=${PYTHON:-python3}
# Base = the dev/* branch this work sits on (fewest commits ahead), so only this work is linted.
if [ -z "${VERIFY_BASE:-}" ]; then
  best=""
  for b in origin/dev/NGP10 origin/dev/EOP10 origin/dev/01M origin/dev/02M; do
    git rev-parse -q --verify "$b" >/dev/null || continue
    n=$(git rev-list --count "$b"..HEAD)
    if [ -z "$best" ] || [ "$n" -lt "$best" ]; then best=$n; VERIFY_BASE=$b; fi
  done
fi
BASE=${VERIFY_BASE:-origin/dev/NGP10}

echo "== 1/4 merge markers"
if git grep -nE '^(<<<<<<<|>>>>>>>)( |$)' -- . ':!*.md' ':!*.diff' ':!*.patch'; then
  echo "FAIL: merge markers left in the tree"; exit 1
fi

echo "== 2/4 ruff on Python files changed since $BASE"
mapfile -t CHANGED < <(git diff --name-only --diff-filter=ACMR "$BASE"...HEAD -- '*.py' 2>/dev/null || true)
if [ "${#CHANGED[@]}" -gt 0 ]; then
  ruff check "${CHANGED[@]}"
else
  echo "no changed Python files"
fi

echo "== 3/4 lineage: portable NGP10 files unchanged on this branch"
"$PY" exopilot/tools/lineage.py --parent origin/dev/NGP10 --child HEAD

echo "== 4/4 fast unit tests (driver activity monitor, BRSC)"
if [ ! -e common/params_pyx.so ]; then
  echo "FAIL: tree not built. Run scons -j\$(nproc) first, then verify again."; exit 1
fi
"$PY" -m pytest -q -p no:cacheprovider -o addopts="" \
  exopilot/tests/test_driver_activity.py exopilot/tests/test_driver_activityd.py exopilot/tests/test_brsc.py

echo "verify: PASS"
