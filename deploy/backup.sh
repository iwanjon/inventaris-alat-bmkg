#!/usr/bin/env bash
# Cadangan database dan folder unggahan (Linux). Jalankan setiap hari lewat cron.
#
#   ./backup.sh NAMA_DATABASE /etc/inventaris/backup.cnf /var/backups/inventaris
#
# File .cnf berisi akun database (chmod 600):
#   [client]
#   user=inventaris_cadangan
#   password=...
set -euo pipefail
umask 077   # cadangan berisi data pribadi

if [ "$#" -lt 3 ]; then
    echo "Pakai: $0 DATABASE FILE_CNF FOLDER_TUJUAN [FOLDER_UPLOADS] [HARI_SIMPAN]" >&2
    exit 2
fi
database=$1
defaults=$2
destination=$3
uploads=${4:-"$(dirname "$0")/../backend/uploads"}
keep_days=${5:-14}
mysqldump_bin=${MYSQLDUMP:-mysqldump}

mkdir -p "$destination"
stamp=$(date +%Y%m%d-%H%M%S)
dump="$destination/db-$database-$stamp.sql.gz"

# --defaults-extra-file harus menjadi argumen pertama
if ! "$mysqldump_bin" "--defaults-extra-file=$defaults" --single-transaction --routines \
        --no-tablespaces "$database" | gzip > "$dump"; then
    rm -f "$dump"
    echo "mysqldump gagal" >&2
    exit 1
fi

if [ -d "$uploads" ]; then
    tar -czf "$destination/uploads-$stamp.tar.gz" -C "$uploads" .
fi

# Hapus cadangan lama buatan skrip ini
find "$destination" -maxdepth 1 -type f \( -name 'db-*.sql.gz' -o -name 'uploads-*.tar.gz' \) \
    -mtime +"$keep_days" -delete

echo "Cadangan selesai: $dump"
