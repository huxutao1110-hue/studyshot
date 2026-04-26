@echo off
chcp 65001 >nul
set ROOT=%~dp0..
cd /d "%ROOT%"
echo ==================================================
echo StudyShot EXE Rebuild - Tkinter Fixed
echo ==================================================
echo.

if not exist "backend\main.py" (
  echo ERROR: backend\main.py not found.
  pause
  exit /b 1
)

if not exist "desktop\desktop_client.py" (
  echo ERROR: desktop\desktop_client.py not found.
  pause
  exit /b 1
)

if not exist "web\static\index.html" (
  echo ERROR: web\static\index.html not found.
  pause
  exit /b 1
)

echo Checking Python 3.12 tkinter...
py -3.12 -c "import tkinter, _tkinter; print('tkinter OK')"
if errorlevel 1 (
  echo.
  echo ERROR: Your Python 3.12 does not have tkinter/Tcl-Tk installed.
  echo Please run Python 3.12 installer - Modify - check Tcl/Tk and IDLE - Install.
  pause
  exit /b 1
)

call "%ROOT%\scripts\ensure_venv.bat" build "%ROOT%\backend\requirements.txt" upgrade
if errorlevel 1 (
  echo ERROR: build venv is not ready.
  pause
  exit /b 1
)

set "PYEXE=%STUDYSHOT_PYTHON%"

echo.
echo Installing/updating build dependencies...
"%PYEXE%" -m pip install --upgrade pip setuptools wheel
"%PYEXE%" -m pip install pyinstaller fastapi uvicorn sqlalchemy pydantic python-dotenv PyJWT requests pillow pynput pystray openai httpx anyio python-multipart passlib

if exist "backend\requirements.txt" (
  "%PYEXE%" -m pip install -r backend\requirements.txt
)

if exist "desktop\requirements.txt" (
  "%PYEXE%" -m pip install -r desktop\requirements.txt
)

echo.
echo Checking venv tkinter...
"%PYEXE%" -c "import tkinter, _tkinter; print('venv tkinter OK')"
if errorlevel 1 (
  echo.
  echo ERROR: venv cannot import tkinter.
  echo Repair Python 3.12: Modify - check Tcl/Tk and IDLE.
  pause
  exit /b 1
)

echo.
echo Cleaning old build output...
if exist "build" rmdir /s /q "build"
if exist "dist\StudyShotOneClick.exe" (
  if not exist "%USERPROFILE%\StudyShotExeBackups" mkdir "%USERPROFILE%\StudyShotExeBackups"
  move /y "dist\StudyShotOneClick.exe" "%USERPROFILE%\StudyShotExeBackups\StudyShotOneClick_old.exe" >nul
)

echo.
echo Building EXE with tkinter included...
"%PYEXE%" -m PyInstaller --noconfirm --clean StudyShotOneClick.spec

if not exist "dist\StudyShotOneClick.exe" (
  echo.
  echo ERROR: build failed.
  pause
  exit /b 1
)

echo.
echo Build complete:
echo   %CD%\dist\StudyShotOneClick.exe
echo.
pause
