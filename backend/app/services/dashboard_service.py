"""DashboardService — agregasi data untuk dashboard."""
from sqlalchemy.orm import Session

from app.core.constants import ItemStatus
from app.repositories.dashboard_repository import DashboardRepository

# Key respons → nama status di database
STATUS_SUMMARY_KEYS = {
    "available": ItemStatus.AVAILABLE,
    "on_hold": ItemStatus.ON_HOLD,
    "borrowed": ItemStatus.BORROWED,
    "maintenance": ItemStatus.MAINTENANCE,
    "broken": ItemStatus.BROKEN,
    "deleted": ItemStatus.DELETED,
    "transferred": ItemStatus.TRANSFERRED,
}


class DashboardService:
    def __init__(self):
        self.repo = DashboardRepository()

    def get_summary(self, db: Session, year: int | None = None) -> dict:
        status = self.repo.get_status_summary(db)
        status_dict = {key: status.get(name, 0) for key, name in STATUS_SUMMARY_KEYS.items()}
        total_components = int(self.repo.get_total_components(db))
        total_items = int(self.repo.get_total_items(db))
        active_borrows = int(self.repo.get_active_borrows(db))
        pending_approvals = int(self.repo.get_pending_approvals(db))
        overdue_returns = int(self.repo.get_overdue_returns(db))

        # Aktivitas transaksi pada periode tahun yang dipilih (atau all-time jika year is None)
        period_activity = {
            "year": year,
            "handovers": int(self.repo.get_handover_items_count(db, year)),
            "borrows": int(self.repo.get_borrow_count(db, year)),
            "maintenances": int(self.repo.get_maintenance_count(db, year)),
            "procurements": int(self.repo.get_procurement_count(db, year)),
        }

        available_years = self.repo.get_available_years(db)

        return {
            # Real-time physical stock metrics
            "total_components": total_components,
            "total_items": total_items,
            "status_summary": status_dict,
            "active_borrows": active_borrows,
            "pending_approvals": pending_approvals,
            "overdue_returns": overdue_returns,
            # Period activity metrics
            "period_activity": period_activity,
            "available_years": available_years,
        }

    def get_charts(self, db: Session, year: int | None = None) -> dict:
        # Status distribution is already served by get_summary; re-querying it here
        # would duplicate the heavy GROUP BY on every dashboard load.
        return {
            "target_year": year,
            "borrow_trend": self.repo.get_borrow_trend(db, year),
            "procurement_by_year": self.repo.get_procurement_by_year(db),
            "procurement_by_month": self.repo.get_procurement_by_month(db, year),
        }
