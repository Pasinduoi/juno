@echo off
title Juno - Inference Engine
cd /d "%~dp0.."

rem Your own model goes in scripts\model-path.local.bat, as one line: set "MODEL_PATH=C:\...\model.gguf"
if exist "scripts\model-path.local.bat" call "scripts\model-path.local.bat"
set "HOST=127.0.0.1"
set "PORT=8765"

if not exist "%MODEL_PATH%" (
  echo [ERROR] Model not found at:
  echo   %MODEL_PATH%
  echo.
  pause
  exit /b 1
)

if not exist ".venv\Scripts\python.exe" (
  echo [ERROR] Python virtual environment not found at .venv
  echo.
  pause
  exit /b 1
)

echo ==========================================
echo   Juno - Inference Engine
echo ==========================================
echo Model: %MODEL_PATH%
echo Listening on http://%HOST%:%PORT%
echo.
echo (Keep this window open while using Juno)
echo.

".venv\Scripts\python.exe" sidecar\main.py

echo.
echo Inference engine stopped. Press any key to close.
pause >nul
