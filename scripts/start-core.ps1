$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
$Python = Join-Path $Root ".venv\Scripts\python.exe"

if (-not (Test-Path -LiteralPath $Python)) {
    throw "Python environment not found. Run: powershell -ExecutionPolicy Bypass -File scripts\setup.ps1"
}

Set-Location $Root
$env:PYTHONPATH = "$Root;$env:PYTHONPATH"

Write-Host "Starting FastAPI on http://127.0.0.1:8000"
Write-Host "Open API docs at http://127.0.0.1:8000/docs"
Write-Host "Press Ctrl+C in this terminal to stop the API."
Write-Host ""

& $Python -m uvicorn src.api.main:app --host 127.0.0.1 --port 8000
