#!/bin/sh
# Start toft's console, with the folder you run this in as toft's home (TOFT_HOME). Run it from
# your work folder, not from inside toft's checkout:
#   /path/to/toft/run.sh [TENANT]
# TENANT is the level the console opens at; its switcher has the others. Anything after it goes
# to `toft console` (--no-browser). Any other toft command, with this folder as its home:
#   /path/to/toft/run.sh -- tenant create NAME
# It uses the checkout's .venv, which this makes: uv sync --all-packages --all-extras
set -eu
src=$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd -P)
toft=$src/.venv/bin/toft
[ -x "$toft" ] || toft=$src/.venv/Scripts/toft.exe # Git Bash on Windows
if [ ! -x "$toft" ]; then
    echo "error: toft is not installed in $src" >&2
    echo "hint: run this there first: uv sync --all-packages --all-extras" >&2
    exit 2
fi
TOFT_HOME=$(pwd -P)
TOFT_RUN_SCRIPT=$src/run.sh
export TOFT_HOME TOFT_RUN_SCRIPT
case "${1:-}" in
--)
    shift
    exec "$toft" "$@"
    ;;
-* | '') exec "$toft" console "$@" ;;
esac
tenant=$1
shift
exec "$toft" --tenant "$tenant" console "$@"
