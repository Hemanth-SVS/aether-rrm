param(
    [switch]$SkipFrontend
)

$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
$Python = Join-Path $Root ".venv\Scripts\python.exe"
$Frontend = Join-Path $Root "frontend"

Set-Location $Root

Write-Host "== RRM-Plus setup =="

if (-not (Test-Path -LiteralPath $Python)) {
    Write-Host "Creating Python virtual environment..."
    python -m venv .venv
}

Write-Host "Installing Python dependencies..."
& $Python -m pip install --upgrade pip
if ($LASTEXITCODE -ne 0) {
    throw "Python package manager upgrade failed."
}
& $Python -m pip install -r requirements.txt
if ($LASTEXITCODE -ne 0) {
    throw "Python dependency installation failed."
}

if (-not $SkipFrontend) {
    if (-not (Get-Command npm -ErrorAction SilentlyContinue)) {
        throw "npm was not found. Install Node.js, or rerun with -SkipFrontend for backend-only setup."
    }

    Write-Host "Installing frontend dependencies..."
    Push-Location $Frontend
    npm ci
    if ($LASTEXITCODE -ne 0) {
        throw "Frontend dependency installation failed."
    }
    Pop-Location
}

Write-Host ""
Write-Host "Setup complete."
Write-Host "Start backend + simulator: powershell -ExecutionPolicy Bypass -File scripts\start-core.ps1"
Write-Host "Start React dashboard:     powershell -ExecutionPolicy Bypass -File scripts\start-frontend.ps1"
