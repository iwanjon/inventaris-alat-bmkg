"""Maintenance endpoints — pemeliharaan inventaris."""
from datetime import date

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.api.v1.responses import paginated, success
from app.core.database import get_db
from app.core.dependencies import get_current_admin_user
from app.models.user import User
from app.schemas.maintenance import MaintenanceCreate, MaintenanceUpdate
from app.services.maintenance_service import MaintenanceService
from app.services.transaction_snapshot_service import TransactionSnapshotService

router = APIRouter(prefix="/api/v1/maintenance", tags=["Pemeliharaan"])


@router.get("")
def list_maintenance(
    page: int = Query(1, ge=1),
    size: int = Query(10, ge=1, le=10000),
    component_id: int | None = Query(None, description="Filter ID komponen"),
    status: str | None = Query(None, description="Filter status"),
    start_date: date | None = Query(None, description="Filter tanggal mulai"),
    end_date: date | None = Query(None, description="Filter tanggal selesai"),
    search: str | None = Query(None, description="Cari No. Transaksi, Unit, Petugas, atau SN"),
    order_dir: str = Query("desc", description="Urutan asc atau desc"),
    db: Session = Depends(get_db),
):
    items, total = MaintenanceService().get_maintenances(
        db, page=page, size=size, component_id=component_id, status=status,
        start_date=start_date, end_date=end_date, search=search, order_dir=order_dir,
    )
    return paginated(
        "Daftar pemeliharaan berhasil diambil", [m.model_dump() for m in items],
        page=page, size=size, total=total,
    )


@router.post("", status_code=201)
def create_maintenance(
    data: MaintenanceCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_admin_user),
):
    """Catat pemeliharaan baru — status item otomatis jadi Maintenance. Admin only."""
    m = MaintenanceService().create_maintenance(db, data, current_user)
    return success("Data pemeliharaan berhasil dicatat", m.model_dump())


@router.get("/{maintenance_id}")
def get_maintenance(
    maintenance_id: int,
    db: Session = Depends(get_db),
):
    m = MaintenanceService().get_maintenance_detail(db, maintenance_id)
    return success("Data pemeliharaan ditemukan", m.model_dump())


@router.get("/{maintenance_id}/snapshot")
def get_maintenance_snapshot(
    maintenance_id: int,
    db: Session = Depends(get_db),
):
    """Snapshot arsip pemeliharaan saat selesai/dibatalkan — wajib login."""
    snap = TransactionSnapshotService().get_snapshot(db, transaction_type="maintenance", transaction_id=maintenance_id)
    return success("Snapshot pemeliharaan ditemukan", snap)


@router.put("/{maintenance_id}")
def update_maintenance(
    maintenance_id: int,
    data: MaintenanceUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_admin_user),
):
    """Update pemeliharaan — jika Completed + end_date → status item jadi Available."""
    m = MaintenanceService().update_maintenance(db, maintenance_id, data, current_user)
    return success("Data pemeliharaan berhasil diperbarui", m.model_dump())
