"""DashboardRepository — query agregasi untuk dashboard."""
from datetime import date

from sqlalchemy import extract, func, or_
from sqlalchemy.orm import Session

from app.core.constants import MONTHS_SHORT_ID, BorrowStatus, HandoverStatus, ItemStatus
from app.models.borrow_transaction import BorrowTransaction
from app.models.handover import Handover
from app.models.handover_item import HandoverItem
from app.models.inventory_component import InventoryComponent
from app.models.inventory_item import InventoryItem
from app.models.inventory_status import InventoryStatus
from app.models.maintenance import Maintenance


class DashboardRepository:
    def get_total_components(self, db: Session, year: int | None = None) -> int:
        """Hitung seluruh jenis komponen aktif (tidak terhapus)."""
        q = db.query(func.count(InventoryComponent.id)).filter(InventoryComponent.deleted_at.is_(None))
        if year is not None:
            q = q.filter(InventoryComponent.procurement_year == year)
        return q.scalar() or 0

    def get_total_items(self, db: Session, year: int | None = None) -> int:
        """Hitung seluruh kuantitas fisik item dari komponen aktif."""
        q = db.query(func.coalesce(func.sum(InventoryComponent.total_quantity), 0)).filter(
            InventoryComponent.deleted_at.is_(None)
        )
        if year is not None:
            q = q.filter(InventoryComponent.procurement_year == year)
        return q.scalar() or 0

    def get_status_summary(self, db: Session) -> dict:
        """Count real physical items per status using a single GROUP BY query.

        Replaces the previous complex outer-join query with a straightforward
        aggregation, which is faster on larger datasets and easier to reason about.
        """
        statuses = db.query(InventoryStatus).all()
        status_id_to_name = {s.id: s.status_name for s in statuses}
        deleted_id = next((s.id for s in statuses if s.status_name == ItemStatus.DELETED), None)

        q = (
            db.query(InventoryItem.status_id, func.count(InventoryItem.id))
            .join(
                InventoryComponent,
                InventoryItem.inventory_component_id == InventoryComponent.id,
            )
            .filter(InventoryComponent.deleted_at.is_(None))
        )
        # Keep soft-deleted rows only when they are in the "Deleted" bucket, so the
        # dashboard still reports deleted items while ignoring other soft-deleted rows.
        if deleted_id is not None:
            q = q.filter(
                or_(
                    InventoryItem.deleted_at.is_(None),
                    InventoryItem.status_id == deleted_id,
                )
            )
        else:
            q = q.filter(InventoryItem.deleted_at.is_(None))

        rows = q.group_by(InventoryItem.status_id).all()

        result = {name: 0 for name in status_id_to_name.values()}
        for status_id, count in rows:
            name = status_id_to_name.get(status_id)
            if name:
                result[name] = int(count)
        return result

    def _count_borrows(self, db: Session, *conditions) -> int:
        return db.query(func.count(BorrowTransaction.id)).filter(*conditions).scalar() or 0

    def get_active_borrows(self, db: Session) -> int:
        """Transaksi peminjaman yang saat ini sedang berlangsung (Borrowed)."""
        return self._count_borrows(db, BorrowTransaction.status == BorrowStatus.BORROWED)

    def get_pending_approvals(self, db: Session) -> int:
        """Transaksi peminjaman yang saat ini masih menunggu persetujuan (Pending)."""
        return self._count_borrows(db, BorrowTransaction.status == BorrowStatus.PENDING)

    def get_overdue_returns(self, db: Session) -> int:
        """Transaksi peminjaman yang telah melewati perkiraan tanggal kembali."""
        return self._count_borrows(
            db,
            BorrowTransaction.status == BorrowStatus.BORROWED,
            BorrowTransaction.expected_return_date < date.today(),
        )

    # --- Aktivitas Berdasarkan Transaksi & Periode ---

    def get_handover_items_count(self, db: Session, year: int | None = None) -> int:
        """Hitung jumlah fisik barang yang diserahterimakan ke UPT berdasarkan tanggal pelimpahan."""
        q = (
            db.query(func.count(HandoverItem.id))
            .join(Handover, HandoverItem.handover_id == Handover.id)
            .filter(Handover.status == HandoverStatus.TRANSFERRED)
        )
        if year is not None:
            q = q.filter(extract("year", Handover.handover_date) == year)
        return q.scalar() or 0

    def get_borrow_count(self, db: Session, year: int | None = None) -> int:
        """Hitung total transaksi peminjaman pada periode tahun (berdasarkan borrow_date)."""
        q = db.query(func.count(BorrowTransaction.id))
        if year is not None:
            q = q.filter(extract("year", BorrowTransaction.borrow_date) == year)
        return q.scalar() or 0

    def get_maintenance_count(self, db: Session, year: int | None = None) -> int:
        """Hitung total pemeliharaan pada periode tahun (berdasarkan start_date)."""
        q = db.query(func.count(Maintenance.id))
        if year is not None:
            q = q.filter(extract("year", Maintenance.start_date) == year)
        return q.scalar() or 0

    def get_procurement_count(self, db: Session, year: int | None = None) -> int:
        """Hitung total fisik barang yang diadakan pada periode tahun (berdasarkan procurement_year)."""
        return self.get_total_items(db, year)

    def get_available_years(self, db: Session) -> list[int]:
        """Ambil daftar tahun unik yang ada data pengadaan atau transaksi."""
        queries = [
            # Dari pengadaan
            db.query(InventoryComponent.procurement_year)
            .filter(InventoryComponent.procurement_year.isnot(None), InventoryComponent.deleted_at.is_(None)),
            # Dari peminjaman, pelimpahan, dan pemeliharaan
            db.query(extract("year", BorrowTransaction.borrow_date)),
            db.query(extract("year", Handover.handover_date)),
            db.query(extract("year", Maintenance.start_date)),
        ]

        years = {date.today().year}
        for query in queries:
            years.update(int(year) for (year,) in query.distinct().all() if year)

        return sorted(years, reverse=True)

    def get_borrow_trend(self, db: Session, year: int | None = None) -> list[dict]:
        """Tren peminjaman per bulan (12 bulan Jan - Des). Difilter tahun jika diberikan."""
        q = (
            db.query(
                extract("month", BorrowTransaction.borrow_date).label("month"),
                func.count(BorrowTransaction.id).label("total"),
            )
        )
        if year is not None:
            q = q.filter(extract("year", BorrowTransaction.borrow_date) == year)
        results = q.group_by("month").order_by("month").all()

        data = {m: 0 for m in MONTHS_SHORT_ID}
        for row in results:
            idx = int(row.month) - 1
            if 0 <= idx < 12:
                data[MONTHS_SHORT_ID[idx]] = row.total
        return [{"month": m, "total": data[m]} for m in MONTHS_SHORT_ID]

    def get_procurement_by_year(self, db: Session) -> list[dict]:
        results = (
            db.query(
                InventoryComponent.procurement_year,
                func.sum(InventoryComponent.total_quantity).label("total"),
            )
            .filter(
                InventoryComponent.procurement_year.isnot(None),
                InventoryComponent.deleted_at.is_(None),
            )
            .group_by(InventoryComponent.procurement_year)
            .order_by(InventoryComponent.procurement_year)
            .all()
        )
        return [{"year": int(row[0]), "total": int(row[1])} for row in results]

    def get_procurement_by_month(self, db: Session, year: int | None = None) -> list[dict]:
        """Pengadaan per bulan (12 bulan Jan - Des). Difilter tahun jika diberikan."""
        q = (
            db.query(
                InventoryComponent.procurement_month,
                func.sum(InventoryComponent.total_quantity).label("total"),
            )
            .filter(InventoryComponent.deleted_at.is_(None))
        )
        if year is not None:
            q = q.filter(InventoryComponent.procurement_year == year)
        results = q.group_by(InventoryComponent.procurement_month).all()

        data = {i + 1: 0 for i in range(12)}
        for row in results:
            m = int(row[0]) if row[0] else 0
            if 1 <= m <= 12:
                data[m] = int(row[1] or 0)
        return [{"month": MONTHS_SHORT_ID[i], "total": data[i + 1]} for i in range(12)]
