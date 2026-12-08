@echo off
rem Starts Derby Deck on this PC and opens it in its own window, with no command box left open.
rem It stops a few seconds after you close its window.
rem To see errors as they happen, use "start-barn-cards (show errors).bat" instead.
cd /d "%~dp0"
where pyw >nul 2>nul
if not errorlevel 1 (
  start "" pyw -3 "Derby Deck.pyw"
  exit /b 0
)
where pythonw >nul 2>nul
if not errorlevel 1 (
  start "" pythonw "Derby Deck.pyw"
  exit /b 0
)
rem No windowless Python found: start it the old way, with this box open.
call "start-barn-cards (show errors).bat"
