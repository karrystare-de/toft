#!/usr/bin/env bash
# live.sh KIT EXPECTED_EXIT [ARGS...]: run a kit as a user would and check its exit code.
#
# Copies toolkit/tools/KIT (or toolkit/utils/KIT) without its tests/ to a fresh folder under
# $RUNNER_TEMP, runs `uv run KIT.py ARGS...` there, and fails unless the kit exits with
# EXPECTED_EXIT. Settings come from environment variables, which win over the kit's .env. The
# live jobs in .github/workflows/toolkit-live.yml call it as `bash toolkit/template/live.sh ...`;
# template/changed_items.py finds the kits a job runs by that call.
#
# LIVE_WAIT=SECONDS is for a service that is still starting: the run is tried quietly every
# 3 seconds until it exits with EXPECTED_EXIT or SECONDS pass, then once more with its output.
set -euo pipefail

if [ "$#" -lt 2 ]; then
  echo "usage: live.sh KIT EXPECTED_EXIT [ARGS...]" >&2
  exit 2
fi
kit=$1
expected=$2
shift 2
wait_for=${LIVE_WAIT:-0}
toolkit=$(cd "$(dirname "$0")/.." && pwd)
src="$toolkit/tools/$kit"
[ -d "$src" ] || src="$toolkit/utils/$kit"
if [ ! -d "$src" ]; then
  echo "::error::no kit named $kit"
  exit 2
fi
work="${RUNNER_TEMP:-${TMPDIR:-/tmp}}/live-$kit"
rm -rf "$work"
cp -r "$src" "$work"
rm -rf "$work/tests"
set +e
if [ "$wait_for" -gt 0 ]; then
  deadline=$((SECONDS + wait_for))
  while true; do
    (cd "$work" && uv run -q "$kit.py" "$@") > /dev/null 2>&1
    tried=$?
    if [ "$tried" -eq "$expected" ] || [ "$SECONDS" -ge "$deadline" ]; then
      break
    fi
    sleep 3
  done
fi
(cd "$work" && uv run -q "$kit.py" "$@")
code=$?
set -e
if [ "$code" -ne "$expected" ]; then
  waited=""
  if [ "$wait_for" -gt 0 ]; then
    waited=" (waited up to $wait_for s)"
  fi
  echo "::error::$kit${*:+ $*}: exit $code, expected $expected$waited"
  exit 1
fi
rm -rf "$work"
