#requires -Version 5.1
# One command to run everything: API + web app + camera worker, with live logs.
#   .\scripts\demo.ps1
# Keys while running:  F = simulate a fall   O = open the web app   Q = quit (stops everything)
param(
    [switch]$NoBrowser,
    [switch]$NoWorker,
    [switch]$Preview,  # open a camera window with face name tags and an on-screen fall alarm
    [string]$Video     # test mode: analyse this video file instead of the camera
)
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root
$py = Join-Path $root ".venv\Scripts\python.exe"
$url = "http://127.0.0.1:8000"

# --- first-time setup (only what is missing) ------------------------------------------------
if (-not (Test-Path ".venv") -or -not (Test-Path ".env")) { & "$PSScriptRoot\setup.ps1" }
if (-not (Test-Path "frontend\dist\index.html")) {
    Write-Warning "The web app is not built (needs Node.js). The API will run, but there is no UI."
}

New-Item -ItemType Directory -Force models, logs | Out-Null
$zoo = "https://github.com/opencv/opencv_zoo/raw/main/models"
$models = @{
    "pose_landmarker_lite.task" = "https://storage.googleapis.com/mediapipe-models/pose_landmarker/pose_landmarker_lite/float16/latest/pose_landmarker_lite.task"
    "efficientdet_lite0.tflite" = "https://storage.googleapis.com/mediapipe-models/object_detector/efficientdet_lite0/float16/latest/efficientdet_lite0.tflite"
    "face_detection_yunet_2023mar.onnx" = "$zoo/face_detection_yunet/face_detection_yunet_2023mar.onnx"
    "face_recognition_sface_2021dec.onnx" = "$zoo/face_recognition_sface/face_recognition_sface_2021dec.onnx"
}
foreach ($name in $models.Keys) {
    $path = Join-Path "models" $name
    if (-not (Test-Path $path)) {
        Write-Host "Downloading $name ..."
        Invoke-WebRequest $models[$name] -OutFile $path
    }
}

& .\.venv\Scripts\alembic -c backend\alembic.ini upgrade head
if ($LASTEXITCODE -ne 0) { throw "Database migration failed." }

$setup = @{}
& $py -m fg_api.cli demo-setup | ForEach-Object {
    $key, $value = $_ -split "=", 2
    $setup[$key] = $value
}
if (-not $setup.CAMERA_ID) { throw "Could not prepare the demo camera." }

$workerToken = (Select-String -Path ".env" -Pattern "^FG_WORKER_TOKEN=(.*)$").Matches.Groups[1].Value

# --- start the processes, each logging to logs\ ---------------------------------------------
$env:PYTHONUNBUFFERED = "1"
$env:FG_CAMERA_ID = $setup.CAMERA_ID
if ($Preview) { $env:FG_PREVIEW = "true" }
$apiLog = Join-Path $root "logs\api.log"
$workerLog = Join-Path $root "logs\worker.log"
Remove-Item $apiLog, $workerLog -ErrorAction SilentlyContinue

function Start-Logged($arguments, $log) {
    Start-Process -FilePath "cmd.exe" -WindowStyle Hidden -PassThru `
        -ArgumentList "/c", "`"`"$py`" $arguments > `"$log`" 2>&1`""
}

$procs = @()
$readers = @{}

function Read-NewLines($name, $log) {
    if (-not (Test-Path $log)) { return }
    if (-not $readers.ContainsKey($name)) { $readers[$name] = 0L }
    $stream = [System.IO.File]::Open($log, "Open", "Read", "ReadWrite")
    try {
        if ($stream.Length -le $readers[$name]) { return }
        $null = $stream.Seek($readers[$name], "Begin")
        $text = (New-Object System.IO.StreamReader($stream)).ReadToEnd()
        $readers[$name] = $stream.Length
        foreach ($line in ($text -split "`r?`n")) {
            if ($line.Trim()) { Write-Host "[$name] $line" }
        }
    } finally { $stream.Dispose() }
}

function Send-SimulatedFall {
    $out = curl.exe -s -w "`n%{http_code}" -X POST "$url/api/v1/worker/incidents" `
        -H "X-Worker-Token: $workerToken" -F "camera_id=$($setup.CAMERA_ID)"
    Write-Host "[demo] simulated fall sent -> $($out -replace "`n", ' HTTP ')" -ForegroundColor Yellow
}

try {
    $procs += Start-Logged "-m uvicorn fg_api.main:app --host 127.0.0.1 --port 8000" $apiLog

    $up = $false
    for ($i = 0; $i -lt 40 -and -not $up; $i++) {
        Start-Sleep -Milliseconds 500
        try { $up = (Invoke-RestMethod "$url/api/v1/health" -TimeoutSec 2).status -eq "ok" } catch { }
    }
    Read-NewLines "api" $apiLog
    if (-not $up) { throw "The API did not start - see logs\api.log" }

    if (-not $NoWorker) {
        $workerArgs = "-m fg_worker run"
        if ($Video) { $workerArgs += " --video `"$((Resolve-Path $Video).Path)`"" }
        $procs += Start-Logged $workerArgs $workerLog
    }

    Write-Host ""
    Write-Host "Security Watch is running at $url" -ForegroundColor Green
    if ($setup.LOGIN_EMAIL) {
        Write-Host "First-run login:  $($setup.LOGIN_EMAIL)   password: $($setup.LOGIN_PASSWORD)" -ForegroundColor Green
        Write-Host "(shown once - save it, then change it under Settings)"
    } else {
        Write-Host "Sign in with your existing admin account."
    }
    Write-Host "Logs: logs\api.log, logs\worker.log      Keys: F = simulate fall, O = open app, Q = quit"
    Write-Host "Real detection needs your whole body in view of the camera; F tests the alarm instantly."
    Write-Host ""
    if (-not $NoBrowser) { Start-Process $url }

    while ($true) {
        Read-NewLines "api" $apiLog
        Read-NewLines "worker" $workerLog
        while ([Console]::KeyAvailable) {
            switch ([Console]::ReadKey($true).Key) {
                "F" { Send-SimulatedFall }
                "O" { Start-Process $url }
                "Q" { return }
            }
        }
        Start-Sleep -Milliseconds 400
    }
} finally {
    Write-Host "Stopping..."
    foreach ($p in $procs) { if ($p) { taskkill /T /F /PID $p.Id 2>&1 | Out-Null } }
}
