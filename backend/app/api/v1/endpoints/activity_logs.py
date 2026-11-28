"""Activity Logs endpoint — audit trail (Admin only). (FR-28, FR-29, UR-10)"""
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from app.api.v1.responses import paginated, success
from app.core.database import get_db
from app.core.dependencies import get_current_admin_user
from app.models.activity_log import ActivityLog
from app.models.user import User
from app.repositories.activity_log_repository import ActivityLogRepository
from app.schemas.activity_log import ActivityLogResponse

router = APIRouter(prefix="/api/v1/activity-logs", tags=["Activity Logs"])


def _parse_filter_datetime(value: str | None) -> datetime | None:
    """Parse filter tanggal; nilai kosong atau format salah → None (filter diabaikan)."""
    if not value:
        return None
    try:
        return datetime.fromisoformat(value)
    except ValueError:
        return None


def _serialize_log(log: ActivityLog) -> dict:
    """Ubah ORM ActivityLog menjadi dict respons."""
    user = None
    if log.user:
        user = {"id": log.user.id, "username": log.user.username, "full_name": log.user.full_name}
    return ActivityLogResponse(
        id=log.id, activity=log.activity,
        reference_table=log.reference_table, reference_id=log.reference_id,
        reference_path=log.reference_path,
        ip_address=log.ip_address, user_agent=log.user_agent,
        extra_data=log.extra_data,
        created_at=log.created_at,
        user=user,
    ).model_dump()


@router.get("")
def list_logs(
    page: int = Query(1, ge=1),
    size: int = Query(20, ge=1, le=100),
    user_id: int | None = Query(None),
    search: str | None = Query(None, description="Pencarian aktivitas atau nama staf"),
    start_date: str | None = Query(None, description="Filter tanggal awal (YYYY-MM-DD)"),
    end_date: str | None = Query(None, description="Filter tanggal akhir (YYYY-MM-DD)"),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_admin_user),
):
    """Daftar log aktivitas — hanya Admin. (FR-28, FR-29)"""
    repo = ActivityLogRepository()
    filters = {
        "user_id": user_id,
        "start_date": _parse_filter_datetime(start_date),
        "end_date": _parse_filter_datetime(end_date),
        "search": search,
    }
    logs = repo.get_filtered(db, **filters, skip=(page - 1) * size, limit=size)
    total = repo.count_filtered(db, **filters)
    return paginated(
        "Daftar log berhasil diambil",
        [_serialize_log(log) for log in logs],
        page=page, size=size, total=total,
    )


@router.get("/{log_id}")
def get_log(
    log_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_admin_user),
):
    log = ActivityLogRepository().get(db, log_id)
    if not log:
        raise HTTPException(status_code=404, detail="Log tidak ditemukan")
    return success("Data log ditemukan", _serialize_log(log))
