@echo off
rem Start Friday in this terminal window and open its panel in your browser.
rem Ctrl+C (or closing this window) quits Friday cleanly.
title Friday
cd /d "%~dp0"

if not exist ".venv\Scripts\python.exe" (
    echo Friday's Python environment is missing: .venv\Scripts\python.exe
    echo Create it first:  py -3.12 -m venv .venv  ^&^&  .venv\Scripts\python -m pip install -r requirements.txt
    pause
    exit /b 1
)

set FRIDAY_CONSOLE=1
set PYTHONUNBUFFERED=1
echo Starting Friday...
".venv\Scripts\python.exe" -m friday
set CODE=%ERRORLEVEL%

echo.
if not "%CODE%"=="0" (
    echo Friday stopped with code %CODE%. Details are in logs\daemon.log
) else (
    echo Friday has quit.
)
pause
exit /b %CODE%
