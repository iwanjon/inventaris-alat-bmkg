"""Buat gambar kecil untuk foto yang diunggah sebelum fitur ini ada.

Aman dijalankan berulang: foto yang sudah punya gambar kecil dilewati.
Foto asli tidak diubah.

    python make_thumbnails.py
"""
from pathlib import Path

from app.core.config import settings
from app.core.upload import ALLOWED_EXTENSIONS, PHOTO_SUBDIR, save_thumbnail, thumbnail_path


def make_missing_thumbnails() -> tuple[int, int]:
    """(jumlah yang dibuat, jumlah yang gagal)."""
    folder = Path(settings.UPLOAD_DIR) / PHOTO_SUBDIR
    made = failed = 0
    for photo in sorted(folder.glob("*")):
        if not photo.is_file() or photo.suffix.lstrip(".").lower() not in ALLOWED_EXTENSIONS:
            continue
        if thumbnail_path(photo).exists():
            continue
        if save_thumbnail(photo):
            made += 1
        else:
            failed += 1
    return made, failed


if __name__ == "__main__":
    made, failed = make_missing_thumbnails()
    print(f"Gambar kecil dibuat: {made}, gagal: {failed} (folder: {settings.UPLOAD_DIR})")
