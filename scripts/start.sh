#!/usr/bin/env bash
# Starts Echo Employment Agency on this Mac only: http://127.0.0.1:8770
# The first start creates data/echo.sqlite3 with sample content. Delete that file to start again.
set -euo pipefail
cd "$(dirname "$0")/.."
[ -x .venv/bin/uvicorn ] || scripts/setup.sh
exec .venv/bin/uvicorn app.main:app --app-dir backend --host 127.0.0.1 --port "${ECHO_PORT:-8770}"
