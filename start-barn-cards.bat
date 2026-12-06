@echo off
rem Starts Derby Deck on this PC and opens it in its own window.
rem It closes itself about 3 minutes after you close the window.
rem Derby Deck keeps its own files in the data folder next to this file.
cd /d "%~dp0"
where py >nul 2>nul
if not errorlevel 1 (
  py -3 run_local.py
) else (
  python run_local.py
)
if errorlevel 1 (
  echo.
  echo Derby Deck could not start. Is Python 3 installed? Send what it says above to the developer.
  pause
)
