@echo off
setlocal

set "NAME=%~1"
set "REQ=%~2"
set "MODE=%~3"

if "%NAME%"=="" (
  echo ERROR: missing venv name.
  exit /b 2
)

if "%STUDYSHOT_VENV_ROOT%"=="" (
  if "%LOCALAPPDATA%"=="" (
    set "STUDYSHOT_VENV_ROOT=%USERPROFILE%\AppData\Local\StudyShot\venvs"
  ) else (
    set "STUDYSHOT_VENV_ROOT=%LOCALAPPDATA%\StudyShot\venvs"
  )
)

set "VENV=%STUDYSHOT_VENV_ROOT%\%NAME%"
set "PYEXE=%VENV%\Scripts\python.exe"
set "PYWEXE=%VENV%\Scripts\pythonw.exe"
set "NEED_INSTALL=0"

if not exist "%PYEXE%" (
  echo Creating %NAME% venv outside project:
  echo   %VENV%
  py -3.12 --version
  if errorlevel 1 (
    echo ERROR: Python 3.12 was not found by py launcher.
    exit /b 1
  )
  py -3.12 -m venv "%VENV%"
  if errorlevel 1 (
    echo ERROR: failed to create venv: %VENV%
    exit /b 1
  )
  set "NEED_INSTALL=1"
)

if /i "%MODE%"=="upgrade" set "NEED_INSTALL=1"

if "%NEED_INSTALL%"=="1" (
  "%PYEXE%" -m pip install --upgrade pip setuptools wheel
  if errorlevel 1 exit /b 1
  if not "%REQ%"=="" (
    if exist "%REQ%" (
      "%PYEXE%" -m pip install -r "%REQ%"
      if errorlevel 1 exit /b 1
    )
  )
)

endlocal & set "STUDYSHOT_VENV=%VENV%" & set "STUDYSHOT_PYTHON=%PYEXE%" & set "STUDYSHOT_PYTHONW=%PYWEXE%"
exit /b 0
