param(
    [switch]$Full,
    [switch]$StopServers
)

$ErrorActionPreference = "Stop"
$Root = (Resolve-Path -LiteralPath (Split-Path -Parent $PSScriptRoot)).Path
Set-Location $Root

if ($StopServers) {
    Write-Host "Stopping project-specific Python/Node processes..."
    $procs = Get-CimInstance Win32_Process | Where-Object {
        $_.CommandLine -like "*$Root*" -and $_.Name -in @("python.exe", "node.exe")
    }
    $ids = @($procs | Select-Object -ExpandProperty ProcessId)
    if ($ids.Count -gt 0) {
        Stop-Process -Id $ids -Force
    }
}

$targets = @(
    ".pytest_cache",
    "frontend\dist",
    "rrm_database.db"
)

if ($Full) {
    $targets += @(".venv", "frontend\node_modules")
}

foreach ($target in $targets) {
    $candidate = Join-Path $Root $target
    if (Test-Path -LiteralPath $candidate) {
        $resolved = (Resolve-Path -LiteralPath $candidate).Path
        if (-not ($resolved -eq $Root -or $resolved.StartsWith($Root + [System.IO.Path]::DirectorySeparatorChar))) {
            throw "Refusing to delete outside project: $resolved"
        }
        Remove-Item -LiteralPath $resolved -Recurse -Force
        Write-Host "Removed $target"
    }
}

$IgnoredCacheRoots = @(
    (Join-Path $Root ".venv"),
    (Join-Path $Root "frontend\node_modules")
)

Get-ChildItem -LiteralPath $Root -Directory -Recurse -Force -Filter "__pycache__" | ForEach-Object {
    $isDependencyCache = $false
    foreach ($IgnoredRoot in $IgnoredCacheRoots) {
        if ($_.FullName.StartsWith($IgnoredRoot + [System.IO.Path]::DirectorySeparatorChar)) {
            $isDependencyCache = $true
            break
        }
    }

    if (-not $isDependencyCache -and $_.FullName.StartsWith($Root + [System.IO.Path]::DirectorySeparatorChar)) {
        Remove-Item -LiteralPath $_.FullName -Recurse -Force
        Write-Host "Removed $($_.FullName)"
    }
}

Write-Host "Cleanup complete."
