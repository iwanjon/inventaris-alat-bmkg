"""BorrowExtensionService — logika bisnis perpanjangan peminjaman."""
from datetime import date, datetime

from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.core.constants import BorrowStatus, ExtensionStatus
from app.core.locking import lock_row
from app.models.borrow_extension import BorrowExtension
from app.models.borrow_transaction import BorrowTransaction
from app.models.user import User
from app.schemas.borrow_extension import BorrowExtensionCreate, BorrowExtensionResponse
from app.services.activity_log_service import ActivityLogService


def summarize_extension(tx: BorrowTransaction | None) -> dict | None:
    """Ringkasan perpanjangan (maks 1) untuk disertakan di detail transaksi."""
    try:
        extensions = tx.extensions if tx else []
        if not extensions:
            return None
        ext = extensions[0]
        return {
            "id": ext.id,
            "status": ext.status,
            "new_date": ext.requested_return_date.isoformat() if ext.requested_return_date else None,
            "reason": ext.reason,
        }
    except Exception:
        return None  # graceful fallback


class BorrowExtensionService:
    def __init__(self):
        self.log_svc = ActivityLogService()

    def _to_response(self, ext: BorrowExtension) -> BorrowExtensionResponse:
        return BorrowExtensionResponse(
            id=ext.id,
            borrow_id=ext.borrow_id,
            requested_by=ext.requested_by,
            requested_by_name=ext.requester.full_name if ext.requester else None,
            requested_return_date=ext.requested_return_date,
            reason=ext.reason,
            status=ext.status,
            approved_by=ext.approved_by,
            approved_by_name=ext.approver.full_name if ext.approver else None,
            approved_at=ext.approved_at,
            created_at=ext.created_at,
        )

    def _log(self, db: Session, ext: BorrowExtension, user: User, activity: str) -> None:
        self.log_svc.log(db, user_id=user.id, activity=activity,
                         reference_table="borrow_extensions", reference_id=ext.id)

    def _require_pending(self, db: Session, borrow_id: int, extension_id: int, action: str) -> BorrowExtension:
        """Ambil pengajuan berstatus Menunggu; `action` dipakai pada pesan error."""
        ext = db.query(BorrowExtension).filter(
            BorrowExtension.id == extension_id,
            BorrowExtension.borrow_id == borrow_id,
        ).populate_existing().with_for_update().first()
        if not ext:
            raise HTTPException(status_code=404, detail="Pengajuan perpanjangan tidak ditemukan")
        if ext.status != ExtensionStatus.PENDING:
            raise HTTPException(status_code=409, detail=f"Hanya perpanjangan dengan status Menunggu yang bisa {action}")
        return ext

    def _decide(self, db: Session, ext: BorrowExtension, status: str, user: User) -> None:
        """Simpan keputusan Admin atas pengajuan (termasuk commit)."""
        ext.status = status
        ext.approved_by = user.id
        ext.approved_at = datetime.utcnow()

        db.commit()
        db.refresh(ext)

    def get_extensions_by_borrow(self, db: Session, borrow_id: int) -> list[BorrowExtensionResponse]:
        exts = (
            db.query(BorrowExtension)
            .filter(BorrowExtension.borrow_id == borrow_id)
            .order_by(BorrowExtension.created_at.desc())
            .all()
        )
        return [self._to_response(e) for e in exts]

    def request_extension(self, db: Session, borrow_id: int, data: BorrowExtensionCreate,
                          current_user: User) -> BorrowExtensionResponse:
        # Peminjaman dikunci agar dua pengajuan bersamaan tidak sama-sama tersimpan
        tx = lock_row(db, BorrowTransaction, borrow_id)
        if not tx:
            raise HTTPException(status_code=404, detail="Transaksi peminjaman tidak ditemukan")
        if tx.status != BorrowStatus.BORROWED:
            raise HTTPException(status_code=409, detail="Hanya transaksi dengan status Dipinjam yang bisa diperpanjang")

        # Cek apakah sudah ada perpanjangan
        existing = (
            db.query(BorrowExtension)
            .filter(BorrowExtension.borrow_id == borrow_id)
            .first()
        )
        if existing:
            raise HTTPException(
                status_code=409,
                detail=f"Transaksi ini sudah memiliki perpanjangan (status: {existing.status}). "
                       f"Maksimal 1 perpanjangan per transaksi.",
            )

        if date.today() > tx.expected_return_date:
            raise HTTPException(
                status_code=409,
                detail="Perpanjangan hanya bisa diajukan sebelum tanggal rencana kembali berlalu.",
            )

        if data.requested_return_date <= tx.expected_return_date:
            raise HTTPException(
                status_code=422,
                detail=f"Tanggal perpanjangan ({data.requested_return_date}) harus lebih besar "
                       f"dari rencana kembali saat ini ({tx.expected_return_date}).",
            )

        if not data.reason or not data.reason.strip():
            raise HTTPException(status_code=422, detail="Alasan perpanjangan wajib diisi")

        ext = BorrowExtension(
            borrow_id=borrow_id,
            requested_by=current_user.id,
            requested_return_date=data.requested_return_date,
            reason=data.reason.strip(),
            status=ExtensionStatus.PENDING,
        )
        db.add(ext)
        db.commit()
        db.refresh(ext)

        self._log(db, ext, current_user,
                  f"{current_user.full_name} mengajukan perpanjangan peminjaman #{borrow_id} "
                  f"ke {data.requested_return_date}")

        return self._to_response(ext)

    def approve_extension(self, db: Session, borrow_id: int, extension_id: int,
                          current_user: User) -> BorrowExtensionResponse:
        ext = self._require_pending(db, borrow_id, extension_id, "disetujui")

        # Update transaksi
        tx = lock_row(db, BorrowTransaction, borrow_id)
        old_date = tx.expected_return_date
        tx.expected_return_date = ext.requested_return_date

        self._decide(db, ext, ExtensionStatus.APPROVED, current_user)

        self._log(db, ext, current_user,
                  f"{current_user.full_name} menyetujui perpanjangan peminjaman #{borrow_id} "
                  f"({old_date} → {ext.requested_return_date})")

        return self._to_response(ext)

    def reject_extension(self, db: Session, borrow_id: int, extension_id: int,
                         current_user: User) -> BorrowExtensionResponse:
        ext = self._require_pending(db, borrow_id, extension_id, "ditolak")

        self._decide(db, ext, ExtensionStatus.REJECTED, current_user)

        self._log(db, ext, current_user,
                  f"{current_user.full_name} menolak perpanjangan peminjaman #{borrow_id}")

        return self._to_response(ext)
