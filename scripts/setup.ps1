#requires -Version 5.1
# One-time setup: Python venv + dependencies, .env, and (if Node is present) the web app.
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root

if (-not (Test-Path ".venv")) { python -m venv .venv }
& .\.venv\Scripts\python -m pip install -e "backend[dev]"

if (-not (Test-Path ".env")) {
    Copy-Item ".env.example" ".env"
    $secret = & .\.venv\Scripts\python -c "import secrets; print(secrets.token_urlsafe(48))"
    $worker = & .\.venv\Scripts\python -c "import secrets; print(secrets.token_urlsafe(32))"
    (Get-Content ".env") `
        -replace "^FG_SECRET_KEY=.*", "FG_SECRET_KEY=$secret" `
        -replace "^FG_WORKER_TOKEN=.*", "FG_WORKER_TOKEN=$worker" |
        Set-Content ".env"
    Write-Host "Created .env with generated secrets. Add your SMTP settings to it."
}

if (Get-Command npm -ErrorAction SilentlyContinue) {
    Push-Location packages\design-tokens; node build.mjs; Pop-Location
    if (Test-Path "apps\web\package.json") {
        Push-Location apps\web; npm install; npm run build; Pop-Location
    }
} else {
    Write-Warning "Node.js not found - skipping web build."
}
Write-Host "Setup complete."
