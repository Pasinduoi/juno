@echo off
setlocal
cd /d "%~dp0.."

echo.
echo  Juno — Windows desktop build
echo  ================================
echo.

where rustc >nul 2>&1 || (
  echo ERROR: Rust not found. Install from https://rustup.rs
  exit /b 1
)
where node >nul 2>&1 || (
  echo ERROR: Node.js not found.
  exit /b 1
)

if not exist ".venv\Scripts\python.exe" (
  echo ERROR: .venv not found. Create it and run: pip install -r sidecar\requirements.txt
  exit /b 1
)

echo [1/3] Building inference sidecar...
call .venv\Scripts\python.exe scripts\build-sidecar.py
if errorlevel 1 exit /b 1

echo.
echo [2/3] Building web UI...
call npm run build
if errorlevel 1 exit /b 1

echo.
echo [3/3] Building Tauri app (MSI + NSIS)...
call npm run tauri:build
if errorlevel 1 exit /b 1

echo.
echo  Done. Installers:
echo    src-tauri\target\release\bundle\nsis\Juno_0.1.0_x64-setup.exe
echo    src-tauri\target\release\bundle\msi\Juno_0.1.0_x64_en-US.msi
echo.
endlocal
