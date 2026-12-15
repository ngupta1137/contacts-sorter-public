#!/usr/bin/env bash
# One command: set up (first time only) and open the dashboard.
#   ./start.sh           your own exports
#   ./start.sh --demo    fictional contacts, simulated Claude
set -e
cd "$(dirname "$0")"
PY=$(command -v python3 || command -v python || true)
if [ -z "$PY" ]; then
  echo "Python 3 is not installed. On a Mac run: xcode-select --install   then run ./start.sh again."; exit 1
fi
if ! "$PY" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 9) else 1)'; then
  echo "Python 3.9 or newer is needed (found $("$PY" --version))."; exit 1
fi
if [ ! -x .venv/bin/python ]; then
  echo "First run: installing into .venv/ ..."
  "$PY" -m venv .venv
  .venv/bin/pip install -q -r requirements.txt
fi
exec .venv/bin/python -m contacts_sorter serve "$@"
