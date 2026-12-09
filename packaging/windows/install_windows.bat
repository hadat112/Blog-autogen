@echo off
setlocal
set "PROJECT_ROOT=%~dp0"
if not exist "%PROJECT_ROOT%pyproject.toml" set "PROJECT_ROOT=%~dp0..\..\"
cd /d "%PROJECT_ROOT%"
if not exist "pyproject.toml" (
  echo Extract the complete release into one folder before installing.
  goto :fail
)
title Install Story Autogen

echo Story Autogen - Python 3.11 installer
if exist ".venv\Scripts\python.exe" (
  .venv\Scripts\python.exe -c "import sys; sys.exit(sys.version_info[:2] != (3, 11))"
  if errorlevel 1 (
    echo Rename the old .venv folder, then rerun this installer with Python 3.11.
    goto :fail
  )
  goto :install
)
if exist ".venv" (
  echo This .venv was moved from another machine or is incomplete.
  echo Rename it and rerun this installer. Keep var and config.yaml.
  goto :fail
)
set "PYTHON="
py -3.11 -V >nul 2>&1
if not errorlevel 1 set "PYTHON=py -3.11"
if not defined PYTHON (
  python -c "import sys; sys.exit(sys.version_info[:2] != (3, 11))" >nul 2>&1
  if not errorlevel 1 set "PYTHON=python"
)
if not defined PYTHON goto :bootstrap_python
%PYTHON% -m venv .venv
if errorlevel 1 goto :fail

goto :install

:bootstrap_python
set "PYTHON_BOOTSTRAP=bootstrap_python.ps1"
if not exist "%PYTHON_BOOTSTRAP%" set "PYTHON_BOOTSTRAP=packaging\windows\bootstrap_python.ps1"
if not exist "%PYTHON_BOOTSTRAP%" (
  echo Python setup script is missing. Extract the complete release again.
  goto :fail
)
echo Python 3.11 is missing. Installing it automatically for this Windows user...
powershell.exe -NoLogo -NoProfile -NonInteractive -ExecutionPolicy Bypass -File "%PYTHON_BOOTSTRAP%" -ProjectRoot "%CD%"
if errorlevel 1 goto :fail
if not exist ".venv\Scripts\python.exe" goto :fail

:install
.venv\Scripts\python.exe -m pip install --upgrade pip setuptools wheel
if errorlevel 1 goto :fail
if exist "requirements-release.txt" goto :locked
if exist "release-manifest.json" (
  echo requirements-release.txt is missing. Extract the complete release again.
  goto :fail
)
echo Installing source checkout dependencies...
.venv\Scripts\python.exe -m pip install --editable .
if errorlevel 1 goto :fail
goto :verify

:locked
echo Installing locked release dependencies...
.venv\Scripts\python.exe -m pip install -r requirements-release.txt
if errorlevel 1 goto :fail
.venv\Scripts\python.exe -m pip install --no-deps --no-build-isolation --editable .
if errorlevel 1 goto :fail

:verify
set "RUNTIME_CHECK=release_check.py"
if not exist "%RUNTIME_CHECK%" set "RUNTIME_CHECK=packaging\release_check.py"
.venv\Scripts\python.exe "%RUNTIME_CHECK%"
if errorlevel 1 goto :fail
echo.
echo Install complete. Double-click run.bat.
echo Existing var and account/settings files were preserved.
pause
exit /b 0

:fail
echo.
echo INSTALL FAILED. Check the error above and rerun this installer.
echo Your database and settings were not deleted.
pause
exit /b 1
