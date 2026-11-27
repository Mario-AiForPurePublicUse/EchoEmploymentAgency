#!/usr/bin/env bash
# Calls the launcher in echo.py. Options such as --host tailscale are passed on.
exec python3 "$(dirname "$0")/echo.py" set-password "$@"
