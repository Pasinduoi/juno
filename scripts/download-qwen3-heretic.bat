@echo off
title Download Qwen3-Coder-30B Heretic (Q4_K_M)
cd /d "%~dp0.."

set "DEST=%CD%\models\qwen3-heretic"
set "FILE=Qwen3-Coder-30B-A3B-IT-Heretic.i1-Q4_K_M.gguf"
set "REPO=mradermacher/Qwen3-Coder-30B-A3B-IT-Heretic-i1-GGUF"

if exist "%DEST%\%FILE%" (
  echo Already downloaded:
  echo   %DEST%\%FILE%
  exit /b 0
)

if not exist ".venv\Scripts\python.exe" (
  echo [ERROR] .venv not found. Run setup first.
  pause
  exit /b 1
)

echo Downloading ~18.7 GB from Hugging Face...
echo Repo: %REPO%
echo File: %FILE%
echo Dest: %DEST%
echo.

mkdir "%DEST%" 2>nul
".venv\Scripts\python.exe" -c "from huggingface_hub import hf_hub_download; hf_hub_download(repo_id='%REPO%', filename='%FILE%', local_dir=r'%DEST%')"

if errorlevel 1 (
  echo.
  echo [ERROR] Download failed.
  pause
  exit /b 1
)

echo.
echo Done: %DEST%\%FILE%
echo Update scripts\start-sidecar.bat MODEL_PATH or use Settings in Juno.
pause
