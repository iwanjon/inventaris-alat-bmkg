"""Borrowers endpoints — CRUD data peminjam. (UR-21, FR-16)"""
from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.api.v1.responses import paginated, success
from app.core.database import get_db
from app.core.dependencies import get_current_admin_user
from app.models.user import User
from app.schemas.borrower import BorrowerCreate, BorrowerUpdate
from app.services.borrower_service import BorrowerService

router = APIRouter(prefix="/api/v1/borrowers", tags=["Borrowers"])


class BulkDeleteRequest(BaseModel):
    ids: list[int] = Field(..., min_length=1, description="Daftar ID peminjam yang akan dihapus")


@router.get("")
def list_borrowers(
    page: int = Query(1, ge=1),
    size: int = Query(10, ge=1, le=100),
    borrower_type: str | None = Query(None, description="Filter: Internal / External"),
    search: str | None = Query(None, description="Cari nama peminjam"),
    db: Session = Depends(get_db),
):
    """Daftar peminjam — wajib login."""
    borrowers, total = BorrowerService().get_borrowers(
        db, page=page, size=size, borrower_type=borrower_type, search=search,
    )
    return paginated(
        "Daftar peminjam berhasil diambil", [b.model_dump() for b in borrowers],
        page=page, size=size, total=total,
    )


@router.post("", status_code=201)
def create_borrower(
    data: BorrowerCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_admin_user),
):
    """Tambah peminjam baru — hanya Admin. (UR-21)"""
    borrower = BorrowerService().create_borrower(db, data, current_user)
    return success("Data peminjam berhasil ditambahkan", borrower.model_dump())


@router.get("/{borrower_id}")
def get_borrower(
    borrower_id: int,
    db: Session = Depends(get_db),
):
    """Detail peminjam — wajib login."""
    borrower = BorrowerService().get_borrower(db, borrower_id)
    return success("Data peminjam ditemukan", borrower.model_dump())


@router.put("/{borrower_id}")
def update_borrower(
    borrower_id: int,
    data: BorrowerUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_admin_user),
):
    """Update peminjam — hanya Admin."""
    borrower = BorrowerService().update_borrower(db, borrower_id, data, current_user)
    return success("Data peminjam berhasil diperbarui", borrower.model_dump())


@router.delete("/bulk")
def bulk_delete_borrowers(
    data: BulkDeleteRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_admin_user),
):
    """Hapus banyak peminjam sekaligus — hanya Admin."""
    result = BorrowerService().bulk_delete_borrowers(db, data.ids, current_user)
    return success(f"Berhasil menghapus {result['deleted']} peminjam", result)
