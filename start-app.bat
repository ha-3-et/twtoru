@echo off
cd /d "%~dp0"
python gui.py --app
if errorlevel 1 pause
