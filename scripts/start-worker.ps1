#requires -Version 5.1
# Starts the detection worker for the camera set in FG_CAMERA_ID. The API must already be running.
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root

if (-not (Test-Path ".env")) { throw "Missing .env - run scripts\setup.ps1 first." }
if (-not (Test-Path "models\pose_landmarker_lite.task")) { throw "Pose model missing - see README." }
& .\.venv\Scripts\python -m fg_worker run
