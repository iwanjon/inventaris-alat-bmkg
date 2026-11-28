"""BorrowRepository — query untuk tabel borrow_transactions."""
from sqlalchemy import func, or_
from sqlalchemy.orm import Session, joinedload, selectinload

from app.core.constants import BorrowStatus
from app.models.activity_log import ActivityLog
from app.models.borrow_detail import BorrowDetail
from app.models.borrow_detail_item import BorrowDetailItem
from app.models.borrow_transaction import BorrowTransaction
from app.models.borrower import Borrower
from app.models.inventory_component import InventoryComponent
from app.models.return_ import Return
from app.models.return_detail import ReturnDetail
from app.models.return_detail_item import ReturnDetailItem
from app.repositories.base import BaseRepository


def _apply_filters(query, *, start_date, end_date, borrower_name, search, status):
    """Filter yang sama untuk query data dan query hitung total."""
    search_term = (search or borrower_name or "").strip()

    if start_date:
        query = query.filter(BorrowTransaction.borrow_date >= start_date)
    if end_date:
        query = query.filter(BorrowTransaction.borrow_date <= end_date)
    if search_term:
        query = query.outerjoin(Borrower, BorrowTransaction.borrower_id == Borrower.id).filter(
            or_(
                BorrowTransaction.transaction_number.ilike(f"%{search_term}%"),
                Borrower.borrower_name.ilike(f"%{search_term}%"),
            )
        )
    if status:
        query = query.filter(BorrowTransaction.status == status)
    return query


class BorrowRepository(BaseRepository[BorrowTransaction]):
    def __init__(self):
        super().__init__(BorrowTransaction)

    def get_with_details(self, db: Session, transaction_id: int) -> BorrowTransaction | None:
        return (
            db.query(BorrowTransaction)
            .options(
                joinedload(BorrowTransaction.borrower),
                joinedload(BorrowTransaction.officer),
                joinedload(BorrowTransaction.borrow_details)
                .joinedload(BorrowDetail.inventory_component),
                joinedload(BorrowTransaction.borrow_details)
                .joinedload(BorrowDetail.borrow_detail_items)
                .joinedload(BorrowDetailItem.inventory_item),
            )
            .filter(BorrowTransaction.id == transaction_id)
            .first()
        )

    def get_filtered(
        self, db: Session, *,
        start_date=None, end_date=None,
        borrower_name: str | None = None,
        search: str | None = None,
        status: str | None = None,
        skip: int = 0, limit: int = 100,
        order_dir: str = "desc",
        **kwargs,
    ) -> list[BorrowTransaction]:
        order_col = BorrowTransaction.id.asc() if order_dir == "asc" else BorrowTransaction.id.desc()
        query = (
            db.query(BorrowTransaction)
            .options(
                joinedload(BorrowTransaction.borrower),
                joinedload(BorrowTransaction.officer),
                selectinload(BorrowTransaction.borrow_details)
                .joinedload(BorrowDetail.inventory_component)
                .joinedload(InventoryComponent.status),
                selectinload(BorrowTransaction.borrow_details)
                .selectinload(BorrowDetail.borrow_detail_items)
                .joinedload(BorrowDetailItem.inventory_item),
            )
            .order_by(order_col)
        )
        query = _apply_filters(
            query, start_date=start_date, end_date=end_date,
            borrower_name=borrower_name, search=search, status=status,
        )
        return query.offset(skip).limit(limit).all()

    def count_filtered(
        self, db: Session, *,
        start_date=None, end_date=None,
        borrower_name: str | None = None,
        search: str | None = None,
        status: str | None = None,
        **kwargs,
    ) -> int:
        query = _apply_filters(
            db.query(func.count(BorrowTransaction.id)),
            start_date=start_date, end_date=end_date,
            borrower_name=borrower_name, search=search, status=status,
        )
        return query.scalar() or 0

    def count_borrowed_quantity(self, db: Session, component_id: int) -> int:
        """Total quantity yang sedang dipinjam aktif untuk satu komponen."""
        result = (
            db.query(func.coalesce(func.sum(BorrowDetail.quantity), 0))
            .join(BorrowTransaction, BorrowDetail.borrow_id == BorrowTransaction.id)
            .filter(
                BorrowDetail.inventory_component_id == component_id,
                BorrowTransaction.status == BorrowStatus.BORROWED,
            )
            .scalar()
        )
        return result or 0

    def get_by_ids(self, db: Session, ids: list[int], *, lock: bool = False) -> list[BorrowTransaction]:
        """Ambil transaksi berdasarkan daftar ID, opsional dengan row lock."""
        query = (
            db.query(BorrowTransaction)
            .filter(BorrowTransaction.id.in_(ids))
            .order_by(BorrowTransaction.id)
        )
        if lock:
            query = query.populate_existing().with_for_update()
        return query.all()

    # ── Hapus massal (urutkan dari tabel anak ke induk) ──

    def _bulk_delete(self, db: Session, model, *conditions) -> int:
        return db.query(model).filter(*conditions).delete(synchronize_session=False)

    def _delete_by_id_query(self, db: Session, model, id_query) -> int:
        """Bulk delete tidak mendukung join, jadi ambil ID-nya dulu."""
        ids = [row[0] for row in id_query.all()]
        if not ids:
            return 0
        return self._bulk_delete(db, model, model.id.in_(ids))

    def delete_borrow_detail_items_by_transaction_ids(self, db: Session, ids: list[int]) -> int:
        """Hapus semua borrow_detail_items untuk daftar ID transaksi."""
        return self._delete_by_id_query(
            db, BorrowDetailItem,
            db.query(BorrowDetailItem.id)
            .join(BorrowDetail, BorrowDetailItem.borrow_detail_id == BorrowDetail.id)
            .filter(BorrowDetail.borrow_id.in_(ids)),
        )

    def delete_details_by_transaction_ids(self, db: Session, ids: list[int]) -> int:
        """Hapus semua borrow_details untuk daftar ID transaksi. Kembalikan jumlah yang dihapus."""
        return self._bulk_delete(db, BorrowDetail, BorrowDetail.borrow_id.in_(ids))

    def delete_return_details_by_transaction_ids(self, db: Session, ids: list[int]) -> int:
        """Hapus semua return_details yang terkait dengan daftar ID transaksi."""
        return self._delete_by_id_query(
            db, ReturnDetail,
            db.query(ReturnDetail.id)
            .join(Return, ReturnDetail.return_id == Return.id)
            .filter(Return.borrow_id.in_(ids)),
        )

    def delete_return_detail_items_by_transaction_ids(self, db: Session, ids: list[int]) -> int:
        """Hapus semua return_detail_items yang terkait dengan daftar ID transaksi."""
        return self._delete_by_id_query(
            db, ReturnDetailItem,
            db.query(ReturnDetailItem.id)
            .join(ReturnDetail, ReturnDetailItem.return_detail_id == ReturnDetail.id)
            .join(Return, ReturnDetail.return_id == Return.id)
            .filter(Return.borrow_id.in_(ids)),
        )

    def delete_returns_by_transaction_ids(self, db: Session, ids: list[int]) -> int:
        """Hapus semua return records yang terkait dengan daftar ID transaksi."""
        return self._bulk_delete(db, Return, Return.borrow_id.in_(ids))

    def delete_activity_logs_by_transaction_ids(self, db: Session, ids: list[int]) -> int:
        """Hapus activity_logs terkait transaksi."""
        return self._bulk_delete(
            db, ActivityLog,
            ActivityLog.reference_table == "borrow_transactions",
            ActivityLog.reference_id.in_(ids),
        )

    def delete_by_ids(self, db: Session, ids: list[int]) -> int:
        """Hapus transaksi berdasarkan daftar ID. Kembalikan jumlah yang dihapus."""
        return self._bulk_delete(db, BorrowTransaction, BorrowTransaction.id.in_(ids))
