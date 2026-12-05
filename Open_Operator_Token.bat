@echo off
setlocal
cd /d "%~dp0"
if not exist "output\operator_token.txt" (
  echo Operator token file does not exist yet. Start the server using start.bat first.
  echo If ALPHAPULSE_API_TOKEN is configured in your environment, use that token instead.
  pause
  exit /b 1
)
start "AlphaPulse local operator token" notepad.exe "%~dp0output\operator_token.txt"
