#!/usr/bin/env bash
# live.sh KIT EXPECTED_EXIT [ARGS...]: run a kit as a user would and check its exit code.
#
# Copies toolkit/tools/KIT (or toolkit/utils/KIT) without its tests/ to a fresh folder under
# $RUNNER_TEMP, runs `uv run KIT.py ARGS...` there, and fails unless the kit exits with
# EXPECTED_EXIT. Settings come from environment variables, which win over the kit's .env. The
# live jobs in .github/workflows/toolkit-live.yml call it as `bash toolkit/template/live.sh ...`;
# template/changed_items.py finds the kits a job runs by that call.
set -euo pipefail

if [ "$#" -lt 2 ]; then
  echo "usage: live.sh KIT EXPECTED_EXIT [ARGS...]" >&2
  exit 2
fi
kit=$1
expected=$2
shift 2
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
(cd "$work" && uv run -q "$kit.py" "$@")
code=$?
set -e
if [ "$code" -ne "$expected" ]; then
  echo "::error::$kit${*:+ $*}: exit $code, expected $expected"
  exit 1
fi
rm -rf "$work"
