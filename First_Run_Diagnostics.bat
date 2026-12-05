@echo off
setlocal
cd /d "%~dp0"
if exist .venv\Scripts\python.exe (
 .venv\Scripts\python.exe tools\windows_preflight.py
) else (
 python tools\windows_preflight.py
)
echo Source and account access are NOT certified by this offline check.
pause
