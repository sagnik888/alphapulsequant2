@echo off
setlocal
cd /d "%~dp0"
if not exist .venv\Scripts\python.exe (
 echo Start the app once to install isolated dependencies before probing providers.
 pause
 exit /b 1
)
echo Only READ-ONLY Yahoo, NSE and Upstox market-information GET calls will be made.
.venv\Scripts\python.exe tools\source_probe_cli.py
pause
