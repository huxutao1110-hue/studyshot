@echo off
set ROOT=%~dp0..
cd /d "%ROOT%\desktop"
echo ==================================================
echo StudyShot Desktop
echo Backend URL in desktop app should be:
echo http://127.0.0.1:18000
echo ==================================================
echo.

call "%ROOT%\scripts\ensure_venv.bat" desktop "%ROOT%\desktop\requirements.txt"
if errorlevel 1 (
  echo ERROR: desktop venv is not ready.
  pause
  exit /b 1
)

echo.
echo Python used by desktop:
"%STUDYSHOT_PYTHON%" --version
echo.
"%STUDYSHOT_PYTHON%" desktop_client.py

echo.
echo Desktop stopped.
pause
