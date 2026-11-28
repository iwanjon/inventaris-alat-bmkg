"""ActivityLogRepository — query read-only untuk activity_logs."""
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session, selectinload

from app.models.activity_log import ActivityLog
from app.models.user import User
from app.repositories.base import BaseRepository


class ActivityLogRepository(BaseRepository[ActivityLog]):
    def __init__(self):
        super().__init__(ActivityLog)

    def _apply_filters(
        self,
        query,
        *,
        user_id: int | None = None,
        start_date=None,
        end_date=None,
        search: str | None = None,
    ):
        if user_id:
            query = query.filter(ActivityLog.user_id == user_id)
        if start_date:
            query = query.filter(ActivityLog.created_at >= start_date)
        if end_date:
            query = query.filter(ActivityLog.created_at <= end_date)
        if search and search.strip():
            s = f"%{search.strip()}%"
            # User yang cocok dicari lewat subquery, bukan JOIN ke seluruh log
            matching_users = select(User.id).where(or_(User.full_name.ilike(s), User.username.ilike(s)))
            query = query.filter(
                or_(
                    ActivityLog.activity.ilike(s),
                    ActivityLog.reference_table.ilike(s),
                    ActivityLog.ip_address.ilike(s),
                    ActivityLog.user_id.in_(matching_users),
                )
            )
        return query

    def get_filtered(
        self, db: Session, *,
        user_id: int | None = None,
        start_date=None, end_date=None,
        search: str | None = None,
        skip: int = 0, limit: int = 100,
    ) -> list[ActivityLog]:
        # Nama user ditampilkan di tiap baris: ambil sekaligus dengan query terpisah.
        # JOIN membuat MySQL membaca dan mengurutkan seluruh tabel log.
        query = db.query(ActivityLog).options(selectinload(ActivityLog.user))
        query = self._apply_filters(query, user_id=user_id, start_date=start_date, end_date=end_date, search=search)
        return query.order_by(ActivityLog.id.desc()).offset(skip).limit(limit).all()

    def count_filtered(
        self, db: Session, *,
        user_id: int | None = None,
        start_date=None, end_date=None,
        search: str | None = None,
    ) -> int:
        query = db.query(func.count(ActivityLog.id))
        query = self._apply_filters(query, user_id=user_id, start_date=start_date, end_date=end_date, search=search)
        return query.scalar() or 0
