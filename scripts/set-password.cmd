@echo off
rem Calls the launcher in echo.py. Options such as --host tailscale are passed on.
where py >nul 2>nul
if %errorlevel%==0 (py -3 "%~dp0echo.py" set-password %*) else (python "%~dp0echo.py" set-password %*)
exit /b %errorlevel%
