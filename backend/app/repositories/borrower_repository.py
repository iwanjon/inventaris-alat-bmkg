"""BorrowerRepository — query khusus untuk tabel borrowers."""
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.models.borrower import Borrower
from app.repositories.base import BaseRepository


class BorrowerRepository(BaseRepository[Borrower]):
    def __init__(self):
        super().__init__(Borrower)

    def _exclude_deleted(self, query):
        """Exclude soft-deleted borrowers."""
        return query.filter(Borrower.deleted_at.is_(None))

    def get(self, db: Session, id: int) -> Borrower | None:
        return self._exclude_deleted(
            db.query(Borrower).filter(Borrower.id == id)
        ).first()

    def get_multi(self, db: Session, *, skip: int = 0, limit: int = 100) -> list[Borrower]:
        return self._exclude_deleted(
            db.query(Borrower)
        ).offset(skip).limit(limit).all()

    def get_page(
        self, db: Session, *, search: str | None = None, borrower_type: str | None = None,
        skip: int = 0, limit: int = 100,
    ) -> tuple[list[Borrower], int]:
        """Satu halaman peminjam beserta jumlah total; keduanya dihitung database."""
        query = self._exclude_deleted(db.query(Borrower))
        if search:
            query = query.filter(Borrower.borrower_name.ilike(f"%{search}%"))
        if borrower_type:
            query = query.filter(Borrower.borrower_type == borrower_type)

        total = query.with_entities(func.count(Borrower.id)).scalar() or 0
        return query.order_by(Borrower.id).offset(skip).limit(limit).all(), total

    def count(self, db: Session) -> int:
        return self._exclude_deleted(
            db.query(func.count(Borrower.id))
        ).scalar() or 0
