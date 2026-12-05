@echo off
setlocal EnableExtensions
cd /d "%~dp0"
title AlphaPulse Quant v7.2.30 Unified Research Paper Terminal - LIVE ORDER EXECUTION LOCKED
echo ================================================================
echo AlphaPulse Quant v7.2.30 - UNIFIED RESEARCH ^& GUARDED PAPER TERMINAL
echo Research and protected PAPER simulation ONLY.
echo Live broker order execution is permanently DISABLED in this build.
echo ================================================================
where python >nul 2>nul
if errorlevel 1 (
  echo ERROR: Install Python 3.11+ and select Add Python to PATH.
  pause
  exit /b 1
)
python -c "import sys;sys.exit(0 if (3,11)<=sys.version_info[:2]<=(3,15) else 1)"
if errorlevel 1 (
  echo ERROR: This build requires Python 3.11, 3.12 or 3.13, 64-bit recommended.
  pause
  exit /b 1
)
REM Verify immutable application source before starting any trading research engine.
REM Mutable broker credentials, local market files, output and caches are excluded.
python tools\verify_release_manifest.py
if errorlevel 1 goto :integrity_failed
if not exist .venv\Scripts\python.exe (
  echo Creating isolated Python environment...
  python -m venv .venv
  if errorlevel 1 goto :failed
)
.venv\Scripts\python.exe -c "import fastapi,uvicorn,numpy,pandas,scipy,requests,yfinance,httpx,websocket,multipart" >nul 2>nul
if errorlevel 1 (
  echo Installing required Python modules; internet is required on first run...
  .venv\Scripts\python.exe -m pip install -r requirements.txt
  if errorlevel 1 goto :failed
)
echo Running offline first-run environment checks (no broker orders)...
.venv\Scripts\python.exe tools\windows_preflight.py >nul
if errorlevel 1 echo WARNING: Check First_Run_Diagnostics.bat after launch for details.
set PORT=6080
REM IMPORTANT: Never open an older AlphaPulse terminal occupying this port.
.venv\Scripts\python.exe -c "import socket,sys;s=socket.socket();s.settimeout(1);x=s.connect_ex(('127.1.0.1',6080));s.close();sys.exit(1 if x==0 else 0)"
if errorlevel 1 goto :occupied
echo Canonical workspace: http://127.1.0.1:6080/pro
echo Local access token: output\operator_token.txt, auto-created on first launch.
echo Browser opens only after this v7.2.30 backend reports ready.
start "AlphaPulse v7.2.30 Browser Health Check" /min .venv\Scripts\python.exe tools\open_when_ready.py
.venv\Scripts\python.exe api.py
if errorlevel 1 goto :failed
goto :done
:integrity_failed
echo ERROR: Release-source checksum verification failed. Re-extract the official
 echo v7.2.30 ZIP into a clean folder. Preserve your local .env and output separately.
goto :done
:occupied
echo ERROR: Port 6080 is already occupied. Close the older AlphaPulse
 echo server or application that uses port 6080, then restart this BAT.
goto :done
:failed
echo ERROR: Startup failed. Read the error above; do not use a stale old dashboard.
:done
pause
