#!/usr/bin/env bash
# Double-click this on a Mac, or run ./Echo.command in a terminal. Arguments are passed on, for example: ./Echo.command start --host tailscale
# The Windows equivalent is Echo.bat. Both call scripts/echo.py, which does the work.
here="$(cd "$(dirname "$0")" && pwd)"
python=""
for candidate in python3 python; do
  if command -v "$candidate" >/dev/null 2>&1 && "$candidate" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)' >/dev/null 2>&1; then
    python="$candidate"
    break
  fi
done
if [ -z "$python" ]; then
  echo "Echo needs Python 3.11 or newer, and this Mac does not have it."
  echo "Install it from https://www.python.org/downloads/ and double-click Echo.command again."
  read -r -p "Press Return to close. " _
  exit 1
fi
"$python" "$here/scripts/echo.py" "$@"
code=$?
if [ "$code" -ne 0 ]; then
  echo
  echo "Echo stopped with exit code $code. The message above says why."
  read -r -p "Press Return to close. " _
fi
exit "$code"
