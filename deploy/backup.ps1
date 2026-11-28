# Cadangan database dan folder unggahan (Windows). Jalankan setiap hari, mis. lewat
# Task Scheduler.
#
#   powershell -File deploy\backup.ps1 -Database inventaris_bmkg `
#       -DefaultsFile C:\rahasia\backup.cnf -Destination D:\cadangan
#
# DefaultsFile berisi akun database (jangan disimpan di dalam folder aplikasi):
#   [client]
#   user=inventaris_cadangan
#   password=...
param(
    [Parameter(Mandatory = $true)][string]$Database,
    [Parameter(Mandatory = $true)][string]$DefaultsFile,
    [Parameter(Mandatory = $true)][string]$Destination,
    [string]$UploadDir = "",            # bawaan: backend\uploads
    [string]$MysqlDump = "mysqldump",
    [int]$KeepDays = 14
)

$ErrorActionPreference = "Stop"
# $PSScriptRoot belum terisi di bagian param() pada Windows PowerShell 5.1
if (-not $UploadDir) { $UploadDir = Join-Path $PSScriptRoot "..\backend\uploads" }
if (-not (Get-Command $MysqlDump -ErrorAction SilentlyContinue)) {
    throw "mysqldump tidak ditemukan. Berikan lokasinya lewat -MysqlDump 'C:\Program Files\MySQL\MySQL Server 8.0\bin\mysqldump.exe'"
}
New-Item -ItemType Directory -Force $Destination | Out-Null
$stamp = Get-Date -Format "yyyyMMdd-HHmmss"
$dump = Join-Path $Destination "db-$Database-$stamp.sql"

# --defaults-extra-file harus menjadi argumen pertama
& $MysqlDump "--defaults-extra-file=$DefaultsFile" --single-transaction --routines `
    --no-tablespaces "--result-file=$dump" $Database
if ($LASTEXITCODE -ne 0) {
    if (Test-Path $dump) { Remove-Item $dump -Force }
    throw "mysqldump gagal (kode $LASTEXITCODE)"
}

if ((Test-Path $UploadDir) -and (Get-ChildItem $UploadDir -Recurse -File | Select-Object -First 1)) {
    Compress-Archive -Path (Join-Path $UploadDir "*") -DestinationPath (Join-Path $Destination "uploads-$stamp.zip")
}

# Hapus cadangan lama buatan skrip ini
Get-ChildItem $Destination -File |
    Where-Object { $_.Name -match "^(db-.+|uploads)-\d{8}-\d{6}\.(sql|zip)$" -and $_.LastWriteTime -lt (Get-Date).AddDays(-$KeepDays) } |
    Remove-Item -Force

Write-Output "Cadangan selesai: $dump"
