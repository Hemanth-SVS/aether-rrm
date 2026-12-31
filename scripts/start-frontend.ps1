$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
$Frontend = Join-Path $Root "frontend"
$NodeModules = Join-Path $Frontend "node_modules"

if (-not (Get-Command npm -ErrorAction SilentlyContinue)) {
    throw "npm was not found. Install Node.js first."
}

Set-Location $Frontend

if (-not (Test-Path -LiteralPath $NodeModules)) {
    Write-Host "Frontend dependencies are missing. Running npm ci..."
    npm ci
    if ($LASTEXITCODE -ne 0) {
        throw "Frontend dependency installation failed."
    }
}

Write-Host "Starting React dashboard on http://127.0.0.1:5173"
Write-Host "Keep scripts\start-core.ps1 running in another terminal for the API."
Write-Host "Press Ctrl+C in this terminal to stop React."
Write-Host ""

npm run dev
