@echo off
rem Double-click this on Windows. Arguments are passed on, for example: Echo.bat start --host tailscale
rem The Mac equivalent is Echo.command. Both call scripts\echo.py, which does the work.
set "PYTHON="
py -3 -c "import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)" >nul 2>nul && set "PYTHON=py -3"
if not defined PYTHON python -c "import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)" >nul 2>nul && set "PYTHON=python"
if not defined PYTHON (
  echo Echo needs Python 3.11 or newer, and this computer does not have it.
  echo Install it from https://www.python.org/downloads/ and tick "Add python.exe to PATH" in the installer, then double-click Echo.bat again.
  pause
  exit /b 1
)
%PYTHON% "%~dp0scripts\echo.py" %*
set "CODE=%errorlevel%"
if not "%CODE%"=="0" (
  echo.
  echo Echo stopped with exit code %CODE%. The message above says why.
  pause
)
exit /b %CODE%
