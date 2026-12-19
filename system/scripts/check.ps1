$ErrorActionPreference = 'Stop'
Push-Location -LiteralPath (Split-Path -Parent $PSScriptRoot)
try {
    & .\.venv\Scripts\python.exe -m pytest -q
    if ($LASTEXITCODE -ne 0) { throw 'Backend tests failed.' }
    npm.cmd --prefix webapp run build
    if ($LASTEXITCODE -ne 0) { throw 'Type check or frontend build failed.' }
    & .\.venv\Scripts\python.exe -m kg_pipeline doctor
    if ($LASTEXITCODE -ne 0) { throw 'Local installation check failed.' }
} finally {
    Pop-Location
}
