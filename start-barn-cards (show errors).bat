@echo off
rem Starts Derby Deck with this command box open, so you can see what it says if something goes wrong.
rem For everyday use, double-click start-barn-cards.bat or Derby Deck.pyw: no box stays open.
rem It stops a few seconds after you close its window.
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
