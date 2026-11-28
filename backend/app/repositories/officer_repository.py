"""OfficerRepository — query untuk tabel officers."""
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.models.officer import Officer
from app.repositories.base import BaseRepository


class OfficerRepository(BaseRepository[Officer]):
    def __init__(self):
        super().__init__(Officer)

    def _exclude_deleted(self, query):
        """Exclude soft-deleted officers."""
        return query.filter(Officer.deleted_at.is_(None))

    def get(self, db: Session, id: int) -> Officer | None:
        return self._exclude_deleted(
            db.query(Officer).filter(Officer.id == id)
        ).first()

    def get_multi(self, db: Session, *, skip: int = 0, limit: int = 100) -> list[Officer]:
        return self._exclude_deleted(
            db.query(Officer)
        ).offset(skip).limit(limit).all()

    def get_page(
        self, db: Session, *, search: str | None = None, is_active: bool | None = None,
        skip: int = 0, limit: int = 100,
    ) -> tuple[list[Officer], int]:
        """Satu halaman petugas beserta jumlah total; keduanya dihitung database.

        Hasil pencarian/filter diurutkan menurut nama, daftar penuh menurut ID.
        """
        query = self._exclude_deleted(db.query(Officer))
        if search:
            query = query.filter(Officer.officer_name.ilike(f"%{search}%"))
        if is_active is not None:
            query = query.filter(Officer.is_active == is_active)

        total = query.with_entities(func.count(Officer.id)).scalar() or 0
        by_name = bool(search) or is_active is not None
        order = (Officer.officer_name, Officer.id) if by_name else (Officer.id,)
        return query.order_by(*order).offset(skip).limit(limit).all(), total

    def get_by_nip(self, db: Session, nip: str) -> Officer | None:
        return db.query(Officer).filter(Officer.nip == nip).first()

    def count(self, db: Session) -> int:
        return self._exclude_deleted(
            db.query(func.count(Officer.id))
        ).scalar() or 0
