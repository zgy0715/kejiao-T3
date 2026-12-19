$ErrorActionPreference = 'Stop'
Push-Location -LiteralPath (Split-Path -Parent $PSScriptRoot)
try {
    if (-not (Test-Path -LiteralPath '.\.venv\Scripts\python.exe') -or
        -not (Test-Path -LiteralPath '.\webapp\dist\index.html')) {
        throw 'Run scripts\setup.ps1 first.'
    }
    & .\.venv\Scripts\python.exe app.py
    if ($LASTEXITCODE -ne 0) { throw 'Flask startup failed.' }
} finally {
    Pop-Location
}
