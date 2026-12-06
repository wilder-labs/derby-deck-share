@echo off
rem Sets or clears the phone password for Derby Deck on your home network. You type it yourself; it is not shown.
cd /d "%~dp0"
where py >nul 2>nul
if not errorlevel 1 (
  py -3 set_phone_password.py
) else (
  python set_phone_password.py
)
echo.
pause
