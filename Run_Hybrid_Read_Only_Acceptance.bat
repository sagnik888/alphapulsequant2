@echo off
setlocal
cd /d "%~dp0"
if exist .venv\Scripts\python.exe (
 .venv\Scripts\python.exe tools\hybrid_read_only_acceptance.py
) else (
 python tools\hybrid_read_only_acceptance.py
)
echo If all local checks pass and your broker is configured, optionally run:
echo .venv\Scripts\python.exe tools\hybrid_read_only_acceptance.py --probe-providers
echo Only read-only source probes; no broker orders are placed.
pause
