@echo off
title Juno Launcher
cd /d "%~dp0"

echo ==========================================
echo               J U N O
echo ==========================================
echo.
echo Starting the inference engine and web UI...
echo Two helper windows will open - leave them running.
echo.

start "Juno - Inference Engine" "%~dp0scripts\start-sidecar.bat"
start "Juno - Web UI" "%~dp0scripts\start-webui.bat"

echo Waiting for the web UI to come online...
ping -n 7 127.0.0.1 >nul

start "" http://localhost:5173/

echo.
echo Juno is launching in your browser.
echo This window will close automatically.
ping -n 3 127.0.0.1 >nul
exit
