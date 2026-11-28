#!/bin/zsh
# Double-click to start the local admin service and open it in your browser.
set -eu
SCRIPT_DIR="${0:A:h}"
PROJECT_DIR="${SCRIPT_DIR:h}"
cd "$PROJECT_DIR"
exec "$PROJECT_DIR/.venv/bin/python" "$SCRIPT_DIR/reel_library_service.py" open
