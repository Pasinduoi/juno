@echo off
title Juno - Web UI
cd /d "%~dp0.."

set "PATH=C:\Program Files\nodejs;%PATH%"

where node >nul 2>nul
if errorlevel 1 (
  echo [ERROR] Node.js was not found on PATH.
  echo Install it from https://nodejs.org and try again.
  echo.
  pause
  exit /b 1
)

if not exist "node_modules" (
  echo Installing web dependencies - first run only...
  call npm install
)

echo ==========================================
echo   Juno - Web UI
echo ==========================================
echo Serving on http://localhost:5173
echo.
echo (Keep this window open while using Juno)
echo.

call npm run dev

echo.
echo Web UI stopped. Press any key to close.
pause >nul
