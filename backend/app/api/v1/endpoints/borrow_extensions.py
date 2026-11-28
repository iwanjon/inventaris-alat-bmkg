"""Borrow extensions endpoints — perpanjangan peminjaman."""
from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.api.v1.responses import success
from app.core.database import get_db
from app.core.dependencies import get_current_admin_user, get_current_user
from app.models.user import User
from app.schemas.borrow_extension import BorrowExtensionCreate
from app.services.borrow_extension_service import BorrowExtensionService

router = APIRouter(prefix="/api/v1/borrow/transactions", tags=["Borrow Extensions"])


@router.get("/{borrow_id}/extensions")
def list_extensions(
    borrow_id: int,
    db: Session = Depends(get_db),
):
    """Daftar riwayat perpanjangan untuk satu transaksi — wajib login."""
    exts = BorrowExtensionService().get_extensions_by_borrow(db, borrow_id)
    return success("Daftar perpanjangan berhasil diambil", [e.model_dump() for e in exts])


@router.post("/{borrow_id}/extensions", status_code=201)
def request_extension(
    borrow_id: int,
    data: BorrowExtensionCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Ajukan perpanjangan peminjaman — user/admin login."""
    ext = BorrowExtensionService().request_extension(db, borrow_id, data, current_user)
    return success("Perpanjangan berhasil diajukan", ext.model_dump())


@router.put("/{borrow_id}/extensions/{extension_id}/approve")
def approve_extension(
    borrow_id: int,
    extension_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_admin_user),
):
    """Setujui perpanjangan — Admin only."""
    ext = BorrowExtensionService().approve_extension(db, borrow_id, extension_id, current_user)
    return success("Perpanjangan disetujui", ext.model_dump())


@router.put("/{borrow_id}/extensions/{extension_id}/reject")
def reject_extension(
    borrow_id: int,
    extension_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_admin_user),
):
    """Tolak perpanjangan — Admin only."""
    ext = BorrowExtensionService().reject_extension(db, borrow_id, extension_id, current_user)
    return success("Perpanjangan ditolak", ext.model_dump())
