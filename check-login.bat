@echo off
rem Shows how rc.derbyfever.com answers a login. Your password is hidden as you type and is never printed or saved.
cd /d "%~dp0"
where py >nul 2>nul
if not errorlevel 1 (
  py -3 check_login.py
) else (
  python check_login.py
)
echo.
pause
