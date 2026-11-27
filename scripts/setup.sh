#!/usr/bin/env bash
# One-time setup: a private Python environment for the backend, in .venv/ (not committed).
set -euo pipefail
cd "$(dirname "$0")/.."
python3 -m venv .venv
.venv/bin/pip install -q -r backend/requirements.txt
echo "Ready. Start it with scripts/start.sh"
