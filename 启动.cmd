@echo off
setlocal
cd /d "%~dp0"
where pythonw.exe >nul 2>&1
if errorlevel 1 (
  echo Python 3.13 x64 with Tk is required.
  pause
  exit /b 1
)
start "" pythonw.exe -B "%~dp0app.py"
