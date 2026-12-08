@echo off
setlocal
set "PROJECT_ROOT=%~dp0"
if not exist "%PROJECT_ROOT%pyproject.toml" set "PROJECT_ROOT=%~dp0..\..\"
cd /d "%PROJECT_ROOT%"
title Story Autogen
if not exist ".venv\Scripts\python.exe" (
  echo Run install_windows.bat first. Do not copy .venv from another machine.
  goto :fail
)
.venv\Scripts\python.exe -c "import sys; sys.exit(sys.version_info[:2] != (3, 11))"
if errorlevel 1 (
  echo Python 3.11 is required. Rename .venv and rerun the installer.
  goto :fail
)
set "LAUNCHER=app_launcher.py"
if not exist "%LAUNCHER%" set "LAUNCHER=packaging\app_launcher.py"
if not exist "%LAUNCHER%" (
  echo Application launcher is missing. Extract the complete release.
  goto :fail
)
echo Keep this window open. Ctrl+C stops the app and Studio worker.
.venv\Scripts\python.exe "%LAUNCHER%"
set "STATUS=%ERRORLEVEL%"
echo.
echo Story Autogen stopped with exit code %STATUS%.
if not "%STATUS%"=="0" echo Review the error above. Run the installer again if dependencies are missing.
pause
exit /b %STATUS%

:fail
pause
exit /b 1
