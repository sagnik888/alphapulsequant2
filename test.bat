@echo off
setlocal
set PYTEST_DISABLE_PLUGIN_AUTOLOAD=1
set PYTHONUTF8=1
cd /d "%~dp0"
if exist .venv\Scripts\python.exe (
  .venv\Scripts\python.exe tools\run_offline_tests.py
) else (
  python tools\run_offline_tests.py
)
pause
