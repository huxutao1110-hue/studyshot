@echo off
echo Stopping StudyShot backend on port 18000...
for /f "tokens=5" %%a in ('netstat -ano ^| findstr ":18000" ^| findstr "LISTENING"') do (
  echo Killing PID %%a
  taskkill /PID %%a /F
)
echo Done.
pause
