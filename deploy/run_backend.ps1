# Menjalankan backend untuk produksi di Windows: tanpa --reload, hanya bisa diakses
# dari komputer ini (web server yang meneruskan permintaan dari luar).
#
#   powershell -File deploy\run_backend.ps1 -Python C:\path\ke\envs\invent315\python.exe
param(
    [string]$Python = "python",
    [int]$Port = 8001,
    [int]$Workers = 2
)

$ErrorActionPreference = "Stop"
Set-Location (Join-Path $PSScriptRoot "..\backend")

if (-not (Test-Path ".env")) {
    throw "backend\.env belum ada. Lihat deploy\DEPLOY.md."
}

& $Python -m uvicorn app.main:app `
    --host 127.0.0.1 --port $Port --workers $Workers `
    --proxy-headers --forwarded-allow-ips 127.0.0.1
exit $LASTEXITCODE
