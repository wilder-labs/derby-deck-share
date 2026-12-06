@echo off
rem Puts a Derby Deck shortcut on the desktop that starts it with no command box.
cd /d "%~dp0"
where py >nul 2>nul
if not errorlevel 1 (
  py -3 make_shortcut.py
) else (
  python make_shortcut.py
)
echo.
pause
