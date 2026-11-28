"""Langkah bersama untuk dokumen tertandatangan pada peminjaman, pengembalian, dan pelimpahan."""
from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.core.upload import delete_upload


def require_status(status: str, allowed: str, message: str) -> None:
    """Error 400 dengan `message` jika dokumen tidak boleh diunggah pada status ini."""
    if status != allowed:
        raise HTTPException(status_code=400, detail=message)


def replace_document(db: Session, record, document_path: str) -> None:
    """Catat dokumen baru, lalu hapus file lama setelah perubahan benar-benar tersimpan."""
    previous_path = record.signed_document
    record.signed_document = document_path
    db.commit()
    delete_upload(previous_path)
    db.refresh(record)
