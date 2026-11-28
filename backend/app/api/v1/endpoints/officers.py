"""Officers endpoints — CRUD data petugas. (UR-22)"""
from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.api.v1.responses import paginated, success
from app.core.database import get_db
from app.core.dependencies import get_current_admin_user
from app.models.user import User
from app.schemas.officer import OfficerCreate, OfficerUpdate
from app.services.officer_service import OfficerService

router = APIRouter(prefix="/api/v1/officers", tags=["Officers"])


@router.get("")
def list_officers(
    page: int = Query(1, ge=1),
    size: int = Query(10, ge=1, le=100),
    search: str | None = Query(None, description="Cari nama petugas"),
    is_active: bool | None = Query(None, description="Filter status aktif"),
    db: Session = Depends(get_db),
):
    """Daftar petugas — wajib login."""
    officers, total = OfficerService().get_officers(
        db, page=page, size=size, search=search, is_active=is_active,
    )
    return paginated(
        "Daftar petugas berhasil diambil", [o.model_dump() for o in officers],
        page=page, size=size, total=total,
    )


@router.post("", status_code=201)
def create_officer(
    data: OfficerCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_admin_user),
):
    """Tambah petugas baru — hanya Admin."""
    officer = OfficerService().create_officer(db, data, current_user)
    return success("Data petugas berhasil ditambahkan", officer.model_dump())


@router.get("/{officer_id}")
def get_officer(
    officer_id: int,
    db: Session = Depends(get_db),
):
    """Detail petugas — wajib login."""
    officer = OfficerService().get_officer(db, officer_id)
    return success("Data petugas ditemukan", officer.model_dump())


@router.put("/{officer_id}")
def update_officer(
    officer_id: int,
    data: OfficerUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_admin_user),
):
    """Update petugas — hanya Admin."""
    officer = OfficerService().update_officer(db, officer_id, data, current_user)
    return success("Data petugas berhasil diperbarui", officer.model_dump())


@router.delete("/{officer_id}")
def delete_officer(
    officer_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_admin_user),
):
    """Hapus petugas — hanya Admin. Petugas yang terkait transaksi tidak bisa dihapus."""
    return OfficerService().delete_officer(db, officer_id, current_user)
