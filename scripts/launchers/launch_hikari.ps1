$ErrorActionPreference = "Stop"

$projectRoot = (Resolve-Path (Join-Path $PSScriptRoot "..\..")).Path
$dryRun = $env:HIKARI_LAUNCHER_DRY_RUN -match "^(1|true|yes|on)$"

function Add-UserToolPaths {
    $candidates = @(
        (Join-Path $HOME ".local\bin"),
        (Join-Path $HOME ".cargo\bin"),
        (Join-Path $env:LOCALAPPDATA "Programs\uv"),
        (Join-Path $env:LOCALAPPDATA "Programs\Codex"),
        (Join-Path $env:APPDATA "npm")
    )
    $env:PATH = (($candidates + $env:PATH) -join [IO.Path]::PathSeparator)
}

Add-UserToolPaths
if ($dryRun) {
    $port = $env:HIKARI_WORKBENCH_PORT
    if ([string]::IsNullOrWhiteSpace($port)) {
        $port = "8501"
    }
    Write-Host "DRY RUN: would install uv if missing from https://astral.sh/uv/install.ps1."
    Write-Host "DRY RUN: would install Codex if missing, verify login, and offer an update."
    Write-Host "DRY RUN: would synchronize Python 3.12 and start HIKARI at http://127.0.0.1:$port."
    exit 0
}

$uv = Get-Command uv -ErrorAction SilentlyContinue
if (-not $uv) {
    Write-Host "uv is not installed; installing it from Astral's official installer."
    $installer = Join-Path ([IO.Path]::GetTempPath()) (
        "hikari-uv-{0}.ps1" -f [guid]::NewGuid().ToString("N")
    )
    try {
        Invoke-WebRequest -UseBasicParsing -Uri "https://astral.sh/uv/install.ps1" -OutFile $installer
        & powershell.exe -NoProfile -ExecutionPolicy Bypass -File $installer
        if ($LASTEXITCODE -ne 0) {
            throw "The official uv installer failed with exit code $LASTEXITCODE."
        }
    }
    finally {
        Remove-Item -LiteralPath $installer -Force -ErrorAction SilentlyContinue
    }
    Add-UserToolPaths
    $uv = Get-Command uv -ErrorAction SilentlyContinue
    if (-not $uv) {
        throw "uv installation completed but uv is not available on PATH."
    }
}

Push-Location $projectRoot
try {
    & $uv.Source run --no-sync python "scripts\launchers\launch_hikari.py"
    exit $LASTEXITCODE
}
finally {
    Pop-Location
}
