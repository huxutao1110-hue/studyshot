@echo off
set ROOT=%~dp0..
if not exist "%ROOT%\logs" mkdir "%ROOT%\logs"
cd /d "%ROOT%\desktop"

call "%ROOT%\scripts\ensure_venv.bat" desktop "%ROOT%\desktop\requirements.txt" >> "%ROOT%\logs\studyshot_desktop_hidden.log" 2>&1
if errorlevel 1 (
  echo desktop venv not ready >> "%ROOT%\logs\studyshot_desktop_hidden.log"
  exit /b 1
)

echo ===== desktop start %date% %time% ===== >> "%ROOT%\logs\studyshot_desktop_hidden.log"

rem pythonw.exe starts Tkinter GUI without showing a console window.
"%STUDYSHOT_PYTHONW%" "desktop_client.py" >> "%ROOT%\logs\studyshot_desktop_hidden.log" 2>&1
