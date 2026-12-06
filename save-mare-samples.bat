@echo off
rem Saves what eHorseRacing sends for your mare lists (unhidden, hidden, all) so Derby Deck can be matched to it.
rem Reads only: nothing is hidden, unhidden, bought or bred. The pages go to data\samples, which never leaves this PC.
cd /d "%~dp0"
where py >nul 2>nul
if not errorlevel 1 (
  py -3 save_mare_samples.py
) else (
  python save_mare_samples.py
)
echo.
pause
