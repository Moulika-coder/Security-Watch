#requires -Version 5.1
# Starts the API (which also serves the built web app). The worker is added in Phase 3.
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root

if (-not (Test-Path ".env")) { throw "Missing .env - run scripts\setup.ps1 first." }
& .\.venv\Scripts\alembic -c backend\alembic.ini upgrade head
& .\.venv\Scripts\python -m uvicorn fg_api.main:app --host 127.0.0.1 --port 8000
