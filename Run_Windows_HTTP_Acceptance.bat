@echo off
setlocal
cd /d "%~dp0"
if not exist .venv\Scripts\python.exe (
 echo Start the app once before running local HTTP acceptance.
 pause
 exit /b 1
)
.venv\Scripts\python.exe tools\http_acceptance.py
pause
