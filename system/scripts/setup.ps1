# Run from any working directory.
$ErrorActionPreference = 'Stop'
Push-Location -LiteralPath (Split-Path -Parent $PSScriptRoot)
try {
    uv sync --locked --cache-dir .cache/uv
    if ($LASTEXITCODE -ne 0) { throw 'Python dependency sync failed.' }
    npm.cmd --prefix webapp ci --ignore-scripts --no-fund --no-audit
    if ($LASTEXITCODE -ne 0) { throw 'Frontend dependency install failed.' }
    & .\.venv\Scripts\python.exe -m kg_pipeline init
    if ($LASTEXITCODE -ne 0) { throw 'Data initialization failed.' }
    & "$PSScriptRoot\check.ps1"
} finally {
    Pop-Location
}
