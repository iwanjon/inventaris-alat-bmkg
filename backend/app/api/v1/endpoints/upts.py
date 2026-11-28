"""UPT endpoints — CRUD data Unit Pelaksana Teknis (UPT) BMKG."""
from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.api.v1.responses import paginated, success
from app.core.database import get_db
from app.core.dependencies import get_current_admin_user
from app.models.user import User
from app.schemas.upt import UptCreate, UptUpdate
from app.services.upt_service import UptService

router = APIRouter(prefix="/api/v1/upts", tags=["UPT"])


@router.get("")
def list_upts(
    page: int = Query(1, ge=1),
    size: int = Query(10, ge=1, le=10000),
    search: str | None = Query(None, description="Cari nama atau alamat UPT"),
    is_active: bool | None = Query(None, description="Filter status aktif"),
    order_dir: str = Query("asc", description="Urutan asc atau desc"),
    db: Session = Depends(get_db),
):
    """Daftar UPT — wajib login."""
    upts, total = UptService().get_upts(
        db, page=page, size=size, search=search, is_active=is_active, order_dir=order_dir,
    )
    return paginated(
        "Daftar UPT berhasil diambil", [u.model_dump() for u in upts],
        page=page, size=size, total=total,
    )


@router.post("", status_code=201)
def create_upt(
    data: UptCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_admin_user),
):
    """Tambah UPT baru — hanya Admin."""
    upt = UptService().create_upt(db, data, current_user)
    return success("Data UPT berhasil ditambahkan", upt.model_dump())


@router.get("/{upt_id}")
def get_upt(
    upt_id: int,
    db: Session = Depends(get_db),
):
    """Detail UPT — wajib login."""
    upt = UptService().get_upt(db, upt_id)
    return success("Data UPT ditemukan", upt.model_dump())


@router.put("/{upt_id}")
def update_upt(
    upt_id: int,
    data: UptUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_admin_user),
):
    """Update UPT — hanya Admin."""
    upt = UptService().update_upt(db, upt_id, data, current_user)
    return success("Data UPT berhasil diperbarui", upt.model_dump())


@router.delete("/{upt_id}")
def delete_upt(
    upt_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_admin_user),
):
    """Hapus UPT — hanya Admin (soft delete)."""
    return UptService().delete_upt(db, upt_id, current_user)
