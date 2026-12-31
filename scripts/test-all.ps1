param(
    [switch]$SkipFrontend
)

$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
$Python = Join-Path $Root ".venv\Scripts\python.exe"
$Frontend = Join-Path $Root "frontend"
$NodeModules = Join-Path $Frontend "node_modules"

if (-not (Test-Path -LiteralPath $Python)) {
    throw "Python environment not found. Run: powershell -ExecutionPolicy Bypass -File scripts\setup.ps1"
}

Set-Location $Root
$env:PYTHONPATH = "$Root;$env:PYTHONPATH"

Write-Host "Running backend tests..."
& $Python -m pytest -q
if ($LASTEXITCODE -ne 0) {
    throw "Backend tests failed."
}

if (-not $SkipFrontend) {
    if (-not (Get-Command npm -ErrorAction SilentlyContinue)) {
        throw "npm was not found. Install Node.js, or rerun with -SkipFrontend."
    }

    Push-Location $Frontend
    if (-not (Test-Path -LiteralPath $NodeModules)) {
        Write-Host "Frontend dependencies are missing. Running npm ci..."
        npm ci
        if ($LASTEXITCODE -ne 0) {
            throw "Frontend dependency installation failed."
        }
    }

    npx tsc --noEmit
    if ($LASTEXITCODE -ne 0) { throw "TypeScript check failed." }
    npm test
    if ($LASTEXITCODE -ne 0) { throw "Frontend tests failed." }
    npm audit --omit=dev --audit-level=high
    if ($LASTEXITCODE -ne 0) { throw "Dependency audit failed." }

    Write-Host "Running frontend lint..."
    npm run lint
    if ($LASTEXITCODE -ne 0) {
        throw "Frontend lint failed."
    }

    Write-Host "Running frontend production build..."
    npm run build
    if ($LASTEXITCODE -ne 0) {
        throw "Frontend production build failed."
    }
    Pop-Location
}

Write-Host ""
Write-Host "All requested checks passed."
