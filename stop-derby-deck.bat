@echo off
rem Stops Derby Deck on this PC within about 5 seconds (it leaves a note in its data folder that it checks for).
rem Useful when Derby Deck is set to keep running after its window is closed.
cd /d "%~dp0"
if not exist data mkdir data
echo stop> data\stop.flag
echo Derby Deck will stop within about 5 seconds.
timeout /t 3 >nul
