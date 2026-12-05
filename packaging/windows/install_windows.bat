@echo off
setlocal
cd /d "%~dp0"
title Install Story Autogen

echo Story Autogen Windows installer
echo.

if exist ".venv\Scripts\python.exe" (
  .venv\Scripts\python.exe -c "import sys; sys.exit(sys.version_info[:2] != (3, 11))"
  if errorlevel 1 (
    echo Move the older .venv aside and rerun this installer.
    goto :fail
  )
  goto :install
)
set "PYTHON="
py -3.11 -V >nul 2>&1
if not errorlevel 1 set "PYTHON=py -3.11"
if not defined PYTHON (
  python -c "import sys; sys.exit(sys.version_info[:2] != (3, 11))" >nul 2>&1
  if not errorlevel 1 set "PYTHON=python"
)
if not defined PYTHON (
  echo Install Python 3.11.x from https://www.python.org/downloads/windows/
  goto :fail
)
%PYTHON% -m venv .venv
if errorlevel 1 goto :fail

:install
echo Upgrading pip, setuptools, and wheel...
.venv\Scripts\python.exe -m pip install --upgrade pip setuptools wheel
if errorlevel 1 goto :fail

echo Installing project dependencies from pyproject.toml...
.venv\Scripts\python.exe -m pip install --editable .
if errorlevel 1 goto :fail

echo Verifying required imports...
.venv\Scripts\python.exe -c "import fastapi, uvicorn, requests, yaml, tqdm, sqlalchemy, multipart"
if errorlevel 1 goto :fail

echo.
echo Install complete. You can now double-click run.bat.
echo The app will open at http://127.0.0.1:8000.
pause
exit /b 0

:fail
echo.
echo INSTALL FAILED. Check Python and your Internet/PyPI connection, then run this installer again.
echo Nothing was marked as complete.
pause
exit /b 1
