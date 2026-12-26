@echo off
rem Double-click this file on Windows to start the app.
cd /d "%~dp0"
if not exist start.py (
  echo Please unzip the project first: right-click the ZIP file, choose "Extract All",
  echo then double-click start-windows.bat inside the new folder.
  pause
  exit /b 1
)
where py >nul 2>nul
if %errorlevel%==0 (py start.py %*) else (python start.py %*)
pause
