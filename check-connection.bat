@echo off
rem Checks whether this PC can reach rc.derbyfever.com from Python. Sends no login and no password.
cd /d "%~dp0"
where py >nul 2>nul
if not errorlevel 1 (
  py -3 check_connection.py
) else (
  python check_connection.py
)
echo.
echo Send a screenshot of this window to the developer.
pause
