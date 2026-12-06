@echo off
setlocal EnableExtensions
cd /d "%~dp0"

set "PORT=8787"
set "HOST=0.0.0.0"
if not "%~1"=="" set "PORT=%~1"
if not "%~2"=="" set "HOST=%~2"

if exist ".venv\Scripts\python.exe" (
  set "PY=.venv\Scripts\python.exe"
) else if exist "venv\Scripts\python.exe" (
  set "PY=venv\Scripts\python.exe"
) else (
  set "PY=python"
)

for /f "tokens=5" %%p in ('netstat -ano ^| findstr ":%PORT% " ^| findstr "LISTENING"') do (
  echo Port %PORT% busy PID %%p - stopping old server...
  taskkill /F /PID %%p >nul 2>&1
)
ping -n 2 127.0.0.1 >nul

echo Starting RV UI on http://127.0.0.1:%PORT%/
echo LAN example: http://192.168.2.18:%PORT%/
echo Press Ctrl+C to stop.
echo.

"%PY%" -m rv_host.cli ui --host %HOST% --port %PORT%
set "EC=%ERRORLEVEL%"
if not "%EC%"=="0" (
  echo.
  echo Failed to start exit %EC%.
  echo If the port is busy, close other python windows and retry.
  echo If imports fail: "%PY%" -m pip install -e ".[dev]"
  echo.
  pause
  exit /b %EC%
)

endlocal