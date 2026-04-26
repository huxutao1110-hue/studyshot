@echo off
set ROOT=%~dp0..
cd /d "%ROOT%"
echo ==================================================
echo StudyShot START ALL - LAN MODE
echo ==================================================
echo.

if not exist "%ROOT%\backend\main.py" (
  echo ERROR: backend\main.py not found.
  pause
  exit /b 1
)

if not exist "%ROOT%\desktop\desktop_client.py" (
  echo ERROR: desktop\desktop_client.py not found.
  pause
  exit /b 1
)

echo Stopping old backend on port 18000 if any...
for /f "tokens=5" %%a in ('netstat -ano ^| findstr ":18000" ^| findstr "LISTENING"') do (
  echo Killing old backend PID %%a
  taskkill /PID %%a /F
)

echo.
echo Starting backend in a new window...
start "StudyShot Backend LAN" cmd /k ""%~dp0start_backend_lan.bat""

echo Waiting 5 seconds for backend...
timeout /t 5 /nobreak >nul

echo.
echo Starting desktop app...
call "%~dp0start_desktop.bat"

echo.
echo START ALL finished.
pause
