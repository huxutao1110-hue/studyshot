@echo off
set PORT=18000
set ROOT=%~dp0..
cd /d "%ROOT%\backend"
echo ==================================================
echo StudyShot Backend LAN
echo URL on this PC: http://127.0.0.1:%PORT%
echo URL on phone : http://YOUR_PC_IPV4:%PORT%
echo ==================================================
echo.
echo IPv4 list:
ipconfig | findstr /i "IPv4"
echo.

call "%ROOT%\scripts\ensure_venv.bat" backend "%ROOT%\backend\requirements.txt"
if errorlevel 1 (
  echo ERROR: backend venv is not ready.
  pause
  exit /b 1
)

echo.
echo Starting backend on 0.0.0.0:%PORT% ...
echo Keep this window open.
echo.
"%STUDYSHOT_PYTHON%" -m uvicorn main:app --host 0.0.0.0 --port %PORT%

echo.
echo Backend stopped.
pause
