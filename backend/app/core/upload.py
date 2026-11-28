"""Utility untuk menyimpan file upload dengan kompresi otomatis."""
import io
import logging
import os
import uuid
from pathlib import Path

from fastapi import HTTPException, UploadFile
from PIL import Image, ImageOps

from app.core.config import settings

logger = logging.getLogger(__name__)

ALLOWED_EXTENSIONS = {"jpg", "jpeg", "png", "webp"}
# Izinkan upload awal hingga 20 MB, sistem akan otomatis mengompresnya menjadi < 1 MB
MAX_UPLOAD_SIZE = 20 * 1024 * 1024  # 20 MB
# Batas resolusi agar file kecil tidak bisa menghabiskan memori server saat dibuka
MAX_IMAGE_PIXELS = 50_000_000
# MPO adalah JPEG yang dihasilkan sebagian kamera ponsel
IMAGE_FORMATS = ("JPEG", "MPO", "PNG", "WEBP")
# Foto unggahan umum punya versi kecil untuk daftar: general/thumbs/<nama>.jpg
PHOTO_SUBDIR = "general"
THUMBNAIL_DIR = "thumbs"
THUMBNAIL_SIZE = 160  # px pada sisi terpanjang
INVALID_IMAGE = "File bukan gambar yang valid"
TOO_MANY_PIXELS = f"Resolusi gambar terlalu besar (maks {MAX_IMAGE_PIXELS // 1_000_000} megapiksel)"


def read_limited(file: UploadFile, limit: int, message: str) -> bytes:
    """Baca isi unggahan tanpa pernah memuat lebih dari batasnya; error 400 jika lebih."""
    contents = file.file.read(limit + 1)
    if len(contents) > limit:
        raise HTTPException(status_code=400, detail=message)
    return contents


def inspect_image(contents: bytes) -> str:
    """Format gambar ("JPEG", "PNG", ...) jika isinya benar-benar gambar yang wajar.

    Error 400 jika bukan gambar, rusak, atau resolusinya terlalu besar.
    """
    try:
        with Image.open(io.BytesIO(contents)) as img:
            if img.format not in IMAGE_FORMATS:
                raise HTTPException(status_code=400, detail=INVALID_IMAGE)
            if img.width * img.height > MAX_IMAGE_PIXELS:
                raise HTTPException(status_code=400, detail=TOO_MANY_PIXELS)
            image_format = img.format
            img.load()  # memastikan seluruh isinya terbaca
    except HTTPException:
        raise
    except Image.DecompressionBombError:
        raise HTTPException(status_code=400, detail=TOO_MANY_PIXELS)
    except Exception:
        raise HTTPException(status_code=400, detail=INVALID_IMAGE)
    return image_format


def _downscale(img: Image.Image, max_dimension: int) -> Image.Image:
    """Perkecil gambar (rasio tetap) jika sisi terpanjang melebihi batas."""
    w, h = img.size
    if max(w, h) <= max_dimension:
        return img
    if w >= h:
        new_size = (max_dimension, int(h * (max_dimension / w)))
    else:
        new_size = (int(w * (max_dimension / h)), max_dimension)
    return img.resize(new_size, Image.Resampling.LANCZOS)


def _encode(img: Image.Image, image_format: str, **options) -> bytes:
    output = io.BytesIO()
    img.save(output, format=image_format, **options)
    return output.getvalue()


def _has_transparency(img: Image.Image) -> bool:
    return img.mode in ("RGBA", "LA") or (img.mode == "P" and "transparency" in img.info)


def compress_image(contents: bytes, ext: str, max_dimension: int = 1920, quality: int = 85) -> tuple[bytes, str]:
    """Kompres gambar bytes:
    1. Perbaiki orientasi EXIF kamera HP (auto-rotate).
    2. Resize jika melebihi max_dimension (1920px) dengan LANCZOS resampling.
    3. Simpan dengan kompresi JPEG/WEBP teroptimasi.

    Jika isi file tidak bisa dibaca sebagai gambar, isi asli dikembalikan apa adanya.
    """
    try:
        with Image.open(io.BytesIO(contents)) as img:
            # Perbaiki rotasi dari kamera smartphone
            img = ImageOps.exif_transpose(img)
            # Downscale jika dimensi melebihi batas maksimal (Full HD / 1920px)
            img = _downscale(img, max_dimension)
            clean_ext = ext.lower()

            if clean_ext == "webp":
                return _encode(img, "WEBP", quality=quality, method=4), "webp"

            if clean_ext in ("jpg", "jpeg"):
                if img.mode in ("RGBA", "P"):
                    img = img.convert("RGB")
            elif clean_ext == "png" and _has_transparency(img):
                # Jika ada transparansi, simpan PNG teroptimasi
                return _encode(img, "PNG", optimize=True), "png"
            elif img.mode != "RGB":
                img = img.convert("RGB")

            # PNG tanpa transparansi dan format lain disimpan sebagai JPEG
            return _encode(img, "JPEG", quality=quality, optimize=True), "jpg"
    except Exception:
        # Fallback jika bukan format gambar valid untuk Pillow
        return contents, ext


def thumbnail_path(photo: Path) -> Path:
    """Lokasi gambar kecil untuk sebuah foto."""
    return photo.parent / THUMBNAIL_DIR / f"{photo.stem}.jpg"


def save_thumbnail(photo: Path) -> bool:
    """Buat gambar kecil untuk sebuah foto. Gagal tidak menggagalkan apa pun:
    tampilan daftar memakai foto asli jika gambar kecilnya tidak ada.
    """
    try:
        with Image.open(photo) as img:
            img = _downscale(ImageOps.exif_transpose(img), THUMBNAIL_SIZE)
            if _has_transparency(img):
                img = img.convert("RGBA")
                background = Image.new("RGB", img.size, "white")
                background.paste(img, mask=img.getchannel("A"))
                img = background
            elif img.mode != "RGB":
                img = img.convert("RGB")
            target = thumbnail_path(photo)
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(_encode(img, "JPEG", quality=80, optimize=True))
        return True
    except Exception:
        logger.warning("Gambar kecil tidak dapat dibuat untuk %s", photo.name, exc_info=True)
        return False


def _public_url(relative_path: str) -> str:
    if settings.PREFIX_DEPLOY_PATH.strip() == "":
        return f"{settings.BASE_URL}/uploads/{relative_path}"
    return f"{settings.BASE_URL}/{settings.PREFIX_DEPLOY_PATH}/uploads/{relative_path}"


def save_upload(file: UploadFile, subdir: str, auto_compress: bool = True) -> dict:
    """Simpan file upload dengan kompresi otomatis dan return { url, absolute_path, full_url }."""
    # Validasi ekstensi
    ext = _get_ext(file.filename)
    if ext not in ALLOWED_EXTENSIONS:
        raise HTTPException(
            status_code=400,
            detail=f"Format file tidak didukung: {ext}. Gunakan: {', '.join(sorted(ALLOWED_EXTENSIONS))}",
        )

    # Baca konten dengan batas ukuran, lalu pastikan isinya memang gambar
    contents = read_limited(
        file, MAX_UPLOAD_SIZE, f"Ukuran file terlalu besar (maks {MAX_UPLOAD_SIZE // (1024*1024)} MB)",
    )
    inspect_image(contents)

    # Kompresi otomatis (semua ekstensi yang diizinkan adalah gambar)
    final_ext = ext
    if auto_compress:
        contents, final_ext = compress_image(contents, ext)

    # Buat folder tujuan
    target_dir = Path(settings.UPLOAD_DIR) / subdir
    target_dir.mkdir(parents=True, exist_ok=True)

    # Generate nama file unik
    filename = f"{uuid.uuid4().hex[:12]}.{final_ext}"
    filepath = target_dir / filename

    # Simpan file ke disk
    with open(filepath, "wb") as f:
        f.write(contents)
    if subdir == PHOTO_SUBDIR:
        save_thumbnail(filepath)

    # Return paths
    relative = f"{subdir}/{filename}"
    absolute_path = str(filepath.resolve())
    return {"url": relative, "absolute_path": absolute_path, "full_url": _public_url(relative)}


def delete_upload(relative_path: str) -> None:
    """Hapus file upload berdasarkan path relatif. Aman dari path traversal."""
    if not relative_path:
        return
    upload_root = Path(settings.UPLOAD_DIR).resolve()
    filepath = (upload_root / relative_path).resolve()
    if not str(filepath).startswith(str(upload_root) + os.sep) and filepath != upload_root:
        return
    try:
        if filepath.exists() and filepath.is_file():
            os.remove(filepath)
    except OSError:
        pass


def _get_ext(filename: str | None) -> str:
    if not filename:
        return ""
    return filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
