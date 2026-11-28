"""OfficerService — logika bisnis untuk pengelolaan data petugas."""
from datetime import datetime

from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.core.constants import BorrowStatus, HandoverStatus, ReturnStatus
from app.core.logging_config import get_logger
from app.models.borrow_transaction import BorrowTransaction
from app.models.handover import Handover
from app.models.officer import Officer
from app.models.return_ import Return
from app.repositories.officer_repository import OfficerRepository
from app.schemas.officer import OfficerCreate, OfficerResponse, OfficerUpdate
from app.services.activity_log_service import ActivityLogService

logger = get_logger()


class OfficerService:
    def __init__(self):
        self.repo = OfficerRepository()
        self.log_svc = ActivityLogService()

    def _to_response(self, officer) -> OfficerResponse:
        return OfficerResponse(
            id=officer.id,
            officer_name=officer.officer_name,
            nip=officer.nip,
            phone=officer.phone,
            email=officer.email,
            position=officer.position,
            institution=officer.institution,
            is_active=officer.is_active,
            created_at=officer.created_at,
            updated_at=officer.updated_at,
        )

    def _require(self, db: Session, officer_id: int) -> Officer:
        officer = self.repo.get(db, officer_id)
        if not officer:
            raise HTTPException(status_code=404, detail="Data petugas tidak ditemukan")
        return officer

    def _validate_nip(self, db: Session, nip: str, *, officer_id: int | None = None) -> None:
        """NIP harus angka dan belum dipakai petugas lain."""
        if not nip.isdigit():
            raise HTTPException(status_code=400, detail="NIP harus berupa angka")
        existing = self.repo.get_by_nip(db, nip)
        if existing and existing.id != officer_id:
            raise HTTPException(status_code=409, detail=f"NIP '{nip}' sudah digunakan oleh petugas lain")

    def _log(self, db: Session, current_user, officer_id: int, activity: str) -> None:
        """Catat aktivitas Admin terhadap data petugas (dilewati jika tanpa pelaku)."""
        if current_user is not None:
            self.log_svc.log(db, user_id=current_user.id,
                             activity=f"{current_user.full_name} {activity}",
                             reference_table="officers", reference_id=officer_id,
                             reference_path="/officers")

    def get_officer(self, db: Session, officer_id: int) -> OfficerResponse:
        return self._to_response(self._require(db, officer_id))

    def get_officers(
        self, db: Session, *, page: int = 1, size: int = 10,
        search: str | None = None, is_active: bool | None = None,
    ):
        """Daftar petugas, dengan pencarian nama dan filter status aktif (boleh digabung)."""
        officers, total = self.repo.get_page(
            db, search=search, is_active=is_active, skip=(page - 1) * size, limit=size,
        )
        return [self._to_response(o) for o in officers], total

    def create_officer(self, db: Session, data: OfficerCreate, current_user=None) -> OfficerResponse:
        self._validate_nip(db, data.nip)

        officer = self.repo.create(db, data.model_dump())

        if current_user is not None:
            logger.info("Petugas '%s' ditambahkan oleh %s", officer.officer_name, current_user.full_name)
            self._log(db, current_user, officer.id, f"menambah petugas '{officer.officer_name}'")

        return self._to_response(officer)

    def update_officer(
        self, db: Session, officer_id: int, data: OfficerUpdate, current_user=None,
    ) -> OfficerResponse:
        officer = self._require(db, officer_id)

        update_data = data.model_dump(exclude_unset=True)

        # Validasi NIP jika diubah
        if "nip" in update_data:
            self._validate_nip(db, update_data["nip"], officer_id=officer_id)

        officer = self.repo.update(db, officer, update_data)
        self._log(db, current_user, officer.id, f"memperbarui petugas '{officer.officer_name}'")
        return self._to_response(officer)

    def _has_active_transaction(self, db: Session, officer_id: int) -> bool:
        """Peminjaman Menunggu/Dipinjam, pengembalian Menunggu, atau pelimpahan Draft."""
        has_active_borrows = db.query(BorrowTransaction).filter(
            BorrowTransaction.issued_by == officer_id,
            BorrowTransaction.status.in_([BorrowStatus.PENDING, BorrowStatus.BORROWED]),
        ).count() > 0

        has_active_returns = db.query(Return).filter(
            Return.received_by == officer_id,
            Return.status == ReturnStatus.PENDING,
        ).count() > 0

        has_active_handovers = False
        try:
            has_active_handovers = db.query(Handover).filter(
                Handover.issued_by == officer_id,
                Handover.status == HandoverStatus.DRAFT,
            ).count() > 0
        except Exception:
            pass

        return has_active_borrows or has_active_returns or has_active_handovers

    def delete_officer(self, db: Session, officer_id: int, current_user=None) -> dict:
        """Hapus petugas secara soft delete. Petugas yang masih terkait transaksi AKTIF
        (peminjaman Menunggu/Dipinjam, pengembalian Menunggu, pelimpahan Draft) tidak bisa dihapus.
        Riwayat transaksi selesai tetap aman karena sudah diarsipkan di snapshot."""
        officer = self._require(db, officer_id)
        has_active = self._has_active_transaction(db, officer_id)
        officer_name = officer.officer_name

        if has_active:
            raise HTTPException(
                status_code=409,
                detail=f"Petugas '{officer_name}' tidak bisa dihapus karena masih terkait transaksi aktif "
                       f"(peminjaman/pengembalian/pelimpahan).",
            )

        # Soft delete
        officer.deleted_at = datetime.utcnow()
        officer.is_active = False
        db.commit()
        logger.info("Petugas '%s' dihapus (soft delete)", officer_name)
        self._log(db, current_user, officer_id, f"menghapus petugas '{officer_name}'")
        return {"status": "success", "message": f"Petugas '{officer_name}' berhasil dihapus"}
