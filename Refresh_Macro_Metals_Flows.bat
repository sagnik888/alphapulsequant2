@echo off
setlocal
cd /d "%~dp0"
title AlphaPulse Quant - Full source refresh (READ ONLY)
echo ============================================================
echo   MACRO ^& METALS ^& NSE FLOWS - READ ONLY REFRESH
 echo Attempts real provider reads. No synthetic prices or broker orders.
echo ============================================================
if exist .venv\Scripts\python.exe (
  .venv\Scripts\python.exe tools\Refresh_Macro_Metals_Flows.py
) else (
  python tools\Refresh_Macro_Metals_Flows.py
)
echo.
echo See output\market_feed_refresh_report.json for redacted results.
pause
