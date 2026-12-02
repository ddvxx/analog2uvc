#!/usr/bin/env bash
# Linux/macOS launcher.
set -euo pipefail
cd "$(dirname "$0")"

PYTHON="${PYTHON:-python3}"

if [ ! -x ".venv/bin/python" ]; then
    echo "Creating the Python environment in .venv ..."
    "$PYTHON" -m venv .venv
fi

if ! .venv/bin/python -c "import hid" >/dev/null 2>&1; then
    echo "Installing the hidapi dependency ..."
    .venv/bin/python -m pip install --disable-pip-version-check -r requirements.txt
fi

exec .venv/bin/python flash_ms2107.py "$@"
