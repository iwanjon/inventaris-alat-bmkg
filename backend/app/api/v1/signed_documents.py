"""Validasi dan penyimpanan dokumen tertandatangan (peminjaman, pengembalian, pelimpahan).

Dipisah menjadi dua langkah agar endpoint bisa memeriksa status transaksi
SEBELUM ada file yang ditulis. Dokumen lama dihapus oleh service, setelah
dokumen baru tercatat di database.
"""
import os
import uuid
from contextlib import contextmanager
from typing import Callable, TypeVar

from fastapi import HTTPException, UploadFile

from app.core.config import settings
from app.core.upload import INVALID_IMAGE, delete_upload, inspect_image, read_limited

ALLOWED_EXTENSIONS = {".pdf", ".png", ".jpg", ".jpeg"}
MAX_DOCUMENT_SIZE = 10 * 1024 * 1024  # 10 MB
DOCUMENT_SUBDIR = "documents"
INVALID_DOCUMENT = "Isi file bukan PDF atau gambar yang valid"
# Format gambar yang boleh, dan ekstensi yang dipakai saat disimpan
IMAGE_EXTENSIONS = {"JPEG": ".jpg", "MPO": ".jpg", "PNG": ".png"}

T = TypeVar("T")


def _content_extension(contents: bytes) -> str:
    """Ekstensi menurut ISI file; error 400 jika bukan PDF, PNG, atau JPG."""
    if b"%PDF-" in contents[:1024]:
        return ".pdf"
    try:
        image_format = inspect_image(contents)
    except HTTPException as error:
        message = INVALID_DOCUMENT if error.detail == INVALID_IMAGE else error.detail
        raise HTTPException(status_code=400, detail=message)
    if image_format not in IMAGE_EXTENSIONS:
        raise HTTPException(status_code=400, detail=INVALID_DOCUMENT)
    return IMAGE_EXTENSIONS[image_format]


def read_signed_document(file: UploadFile) -> tuple[bytes, str]:
    """Validasi nama, ukuran, dan isi file. Return (isi file, ekstensi sesuai isi)."""
    ext = os.path.splitext(file.filename or "document.pdf")[1].lower()
    if ext not in ALLOWED_EXTENSIONS:
        raise HTTPException(status_code=400, detail=f"Format file tidak didukung: {ext}. Gunakan PDF, PNG, atau JPG.")

    contents = read_limited(file, MAX_DOCUMENT_SIZE, "Ukuran file maksimal 10 MB.")
    return contents, _content_extension(contents)


def store_signed_document(contents: bytes, ext: str) -> str:
    """Simpan file dokumen baru, return path relatifnya."""
    upload_dir = os.path.join(settings.UPLOAD_DIR, DOCUMENT_SUBDIR)
    os.makedirs(upload_dir, exist_ok=True)
    filename = f"{uuid.uuid4().hex}{ext}"

    with open(os.path.join(upload_dir, filename), "wb") as f:
        f.write(contents)

    return f"{DOCUMENT_SUBDIR}/{filename}"


@contextmanager
def discard_if_rejected(document_path: str):
    """Hapus file baru jika transaksi menolaknya (mis. statusnya baru saja berubah)."""
    try:
        yield
    except HTTPException:
        delete_upload(document_path)
        raise


def receive_signed_document(file: UploadFile, check: Callable[[], None], save: Callable[[str], T]) -> T:
    """Alur unggah lengkap: periksa file, periksa status (`check`) SEBELUM menulis file,
    simpan file, lalu catat lewat `save(path)`. File dihapus lagi jika `save` menolaknya."""
    contents, ext = read_signed_document(file)
    check()
    document_path = store_signed_document(contents, ext)
    with discard_if_rejected(document_path):
        return save(document_path)
