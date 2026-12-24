@echo off
cd /d "%~dp0"
where pythonw >nul 2>nul
if %errorlevel%==0 (
    start "" pythonw gui.py --background
) else (
    start "" python gui.py --background
)
exit /b 0
