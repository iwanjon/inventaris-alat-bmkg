"""Endpoint untuk upload file (foto dokumentasi)."""
from fastapi import APIRouter, Depends, File, UploadFile

from app.api.v1.responses import success
from app.core.dependencies import get_current_user
from app.core.upload import save_upload
from app.models.user import User

router = APIRouter(prefix="/api/v1/uploads", tags=["Uploads"])


@router.post("")
def upload_file(
    file: UploadFile = File(...),
    current_user: User = Depends(get_current_user),
):
    """Upload file gambar (jpg, jpeg, png, webp) maks 20 MB.
    Mengembalikan URL absolut dan path absolut."""
    return success("File berhasil diupload", save_upload(file, "general"))
