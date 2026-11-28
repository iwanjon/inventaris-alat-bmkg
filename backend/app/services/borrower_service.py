"""BorrowerService — logika bisnis untuk pengelolaan data peminjam."""
from datetime import datetime

from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.core.constants import BorrowStatus
from app.core.logging_config import get_logger
from app.models.borrow_transaction import BorrowTransaction
from app.models.borrower import Borrower
from app.repositories.borrower_repository import BorrowerRepository
from app.schemas.borrower import BorrowerCreate, BorrowerResponse, BorrowerUpdate
from app.services.activity_log_service import ActivityLogService

logger = get_logger()

# Kolom yang harus unik antar peminjam: (field, label)
UNIQUE_FIELDS = (("nip", "NIP/NIK"), ("email", "Email"))


def _blank_to_none(values: dict) -> dict:
    """NIP/email kosong disimpan sebagai NULL agar tidak dianggap duplikat."""
    for field, _ in UNIQUE_FIELDS:
        if isinstance(values.get(field), str):
            values[field] = values[field].strip() or None
    return values


class BorrowerService:
    def __init__(self):
        self.repo = BorrowerRepository()
        self.log_svc = ActivityLogService()

    def _to_response(self, borrower) -> BorrowerResponse:
        return BorrowerResponse(
            id=borrower.id,
            borrower_type=borrower.borrower_type.value if hasattr(borrower.borrower_type, 'value') else borrower.borrower_type,
            borrower_name=borrower.borrower_name,
            institution=borrower.institution,
            phone=borrower.phone,
            address=borrower.address,
            nip=borrower.nip,
            email=borrower.email,
            position=borrower.position,
        )

    def _require(self, db: Session, borrower_id: int) -> Borrower:
        borrower = self.repo.get(db, borrower_id)
        if not borrower:
            raise HTTPException(status_code=404, detail="Data peminjam tidak ditemukan")
        return borrower

    def _log(self, db: Session, current_user, borrower_id: int | None, activity: str) -> None:
        """Catat aktivitas Admin terhadap data peminjam (dilewati jika tanpa pelaku)."""
        if current_user is not None:
            self.log_svc.log(db, user_id=current_user.id,
                             activity=f"{current_user.full_name} {activity}",
                             reference_table="borrowers", reference_id=borrower_id,
                             reference_path="/borrowers")

    def _ensure_unique(self, db: Session, values: dict, *, borrower_id: int | None = None) -> None:
        for field, label in UNIQUE_FIELDS:
            value = values.get(field)
            if not value:
                continue
            existing = db.query(Borrower).filter(getattr(Borrower, field) == value).first()
            if existing and existing.id != borrower_id:
                note = " (data yang sudah dihapus)" if existing.deleted_at else ""
                raise HTTPException(status_code=409, detail=f"{label} '{value}' sudah digunakan peminjam lain{note}")

    def get_borrower(self, db: Session, borrower_id: int) -> BorrowerResponse:
        return self._to_response(self._require(db, borrower_id))

    def get_borrowers(
        self, db: Session, *, page: int = 1, size: int = 10,
        borrower_type: str | None = None, search: str | None = None,
    ):
        """Daftar peminjam, bisa disaring berdasarkan nama dan jenis sekaligus."""
        borrowers, total = self.repo.get_page(
            db, search=search, borrower_type=borrower_type,
            skip=(page - 1) * size, limit=size,
        )
        return [self._to_response(b) for b in borrowers], total

    def create_borrower(self, db: Session, data: BorrowerCreate, current_user=None) -> BorrowerResponse:
        values = _blank_to_none(data.model_dump())
        self._ensure_unique(db, values)
        borrower = self.repo.create(db, values)

        if current_user is not None:
            logger.info("Peminjam '%s' ditambahkan oleh %s", borrower.borrower_name, current_user.full_name)
            self._log(db, current_user, borrower.id, f"menambah peminjam '{borrower.borrower_name}'")

        return self._to_response(borrower)

    def update_borrower(
        self, db: Session, borrower_id: int, data: BorrowerUpdate, current_user=None,
    ) -> BorrowerResponse:
        borrower = self._require(db, borrower_id)
        values = _blank_to_none(data.model_dump(exclude_unset=True))
        self._ensure_unique(db, values, borrower_id=borrower_id)
        borrower = self.repo.update(db, borrower, values)
        self._log(db, current_user, borrower.id, f"memperbarui peminjam '{borrower.borrower_name}'")
        return self._to_response(borrower)

    def _has_active_transaction(self, db: Session, borrower_id: int) -> bool:
        return db.query(BorrowTransaction).filter(
            BorrowTransaction.borrower_id == borrower_id,
            BorrowTransaction.status.in_([BorrowStatus.PENDING, BorrowStatus.BORROWED]),
        ).count() > 0

    def bulk_delete_borrowers(self, db: Session, ids: list[int], current_user=None) -> dict:
        """Hapus banyak peminjam sekaligus (soft delete).
        Hanya peminjam yang TIDAK punya transaksi AKTIF (Menunggu/Dipinjam) yang bisa dihapus.
        Riwayat transaksi selesai tetap aman karena sudah diarsipkan di snapshot."""
        not_found = []
        blocked = []

        for borrower_id in ids:
            borrower = self.repo.get(db, borrower_id)
            if not borrower:
                not_found.append(borrower_id)
                continue

            if self._has_active_transaction(db, borrower_id):
                blocked.append(borrower.borrower_name or f"#{borrower_id}")

        if blocked:
            raise HTTPException(
                status_code=409,
                detail=f"Peminjam berikut tidak bisa dihapus karena masih terkait transaksi aktif: "
                       f"{', '.join(blocked)}.",
            )

        deleted = 0
        deleted_names = []
        for borrower_id in ids:
            borrower = self.repo.get(db, borrower_id)
            if not borrower:
                continue
            borrower.deleted_at = datetime.utcnow()
            deleted += 1
            deleted_names.append(borrower.borrower_name or f"#{borrower_id}")

        db.commit()
        logger.info("Peminjam dihapus (soft delete) sebanyak %d", deleted)
        if deleted_names:
            names = ", ".join(dict.fromkeys(deleted_names))
            self._log(db, current_user, None, f"menghapus {deleted} peminjam: {names}")
        return {
            "deleted": deleted,
            "not_found": len(not_found),
        }
