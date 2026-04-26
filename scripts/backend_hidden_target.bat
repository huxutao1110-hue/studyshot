@echo off
set PORT=18000
set ROOT=%~dp0..
cd /d "%ROOT%"
if not exist "%ROOT%\logs" mkdir "%ROOT%\logs"

rem Stop old backend process on port 18000 first, otherwise the new backend cannot bind.
for /f "tokens=5" %%a in ('netstat -ano ^| findstr ":%PORT%" ^| findstr "LISTENING"') do (
  taskkill /PID %%a /F >nul 2>nul
)

cd /d "%ROOT%\backend"

call "%ROOT%\scripts\ensure_venv.bat" backend "%ROOT%\backend\requirements.txt" >> "%ROOT%\logs\studyshot_backend_hidden.log" 2>&1
if errorlevel 1 (
  echo backend venv not ready >> "%ROOT%\logs\studyshot_backend_hidden.log"
  exit /b 1
)

echo ===== backend start %date% %time% ===== >> "%ROOT%\logs\studyshot_backend_hidden.log"
"%STUDYSHOT_PYTHON%" -m uvicorn main:app --host 0.0.0.0 --port %PORT% --log-level warning --no-access-log >> "%ROOT%\logs\studyshot_backend_hidden.log" 2>&1
