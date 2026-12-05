@echo off
echo Starting Story Autogen Services...

where uv >nul 2>&1
if errorlevel 1 (
    echo uv is required. Install it from https://docs.astral.sh/uv/getting-started/installation/
    pause
    exit /b 1
)

:: Start Backend in a separate window
start cmd /k "uv run uvicorn app.api.main:app --host 0.0.0.0 --port 8000"

:: Wait 2 seconds
timeout /t 2 /nobreak > nul

start cmd /k "uv run python -m studio_worker.worker"

:: Start Frontend in a separate window
start cmd /k "cd frontend && pnpm dev"

echo Services are starting in separate windows.
echo Backend: http://localhost:8000
echo Frontend: http://localhost:5173
