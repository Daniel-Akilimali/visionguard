# Runs the cloud platform on this computer at http://127.0.0.1:8000 (SQLite, for evaluation and development).
$ErrorActionPreference = 'Stop'
$root = Split-Path $PSScriptRoot
$env:VG_STATIC_DIR = "$root\web\dist"
Push-Location "$root\server"
try {
    & .\.venv\Scripts\python.exe -m alembic upgrade head
    if ($LASTEXITCODE -ne 0) { throw 'Database migration failed' }
    & .\.venv\Scripts\python.exe -m uvicorn visionguard_server.main:app --host 127.0.0.1 --port 8000
} finally { Pop-Location }
