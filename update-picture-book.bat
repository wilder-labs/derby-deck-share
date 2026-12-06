@echo off
rem Copies the picture locks on this PC (data\pics.json) into the shared picture book (barn\picbook.json).
rem Every copy of Derby Deck reads the book first, so a horse wears the same picture for everyone.
rem Run it before a new round of pictures goes in, then commit and push.
cd /d "%~dp0"
if not exist "data\pics.json" (echo There is no data\pics.json yet. Open Derby Deck once first. & pause & exit /b 1)
copy /Y "data\pics.json" "barn\picbook.json" >nul
if errorlevel 1 (echo The copy failed. & pause & exit /b 1)
echo Done. barn\picbook.json now matches this PC. Next: commit and push.
pause
