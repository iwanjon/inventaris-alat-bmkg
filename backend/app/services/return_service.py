"""ReturnService — logika bisnis pengembalian inventaris. (FR-23 s.d FR-27)"""
import json
from datetime import datetime

from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.core.constants import GOOD_CONDITIONS, BorrowStatus, HistorySource, ItemStatus, ReturnStatus
from app.core.locking import lock_row
from app.core.logging_config import get_logger
from app.core.status_labels import status_label
from app.core.upload import delete_upload
from app.models.borrow_transaction import BorrowTransaction
from app.models.inventory_component import InventoryComponent
from app.models.inventory_item import InventoryItem
from app.models.officer import Officer
from app.models.return_ import Return
from app.models.return_detail import ReturnDetail
from app.models.return_detail_item import ReturnDetailItem
from app.models.user import User
from app.repositories.return_repository import ReturnRepository
from app.schemas.return_ import (
    ReturnCreate, ReturnDetailItemResponse, ReturnDetailResponse,
    ReturnListResponse, ReturnResponse,
)
from app.services.activity_log_service import ActivityLogService
from app.services.borrow_extension_service import summarize_extension
from app.services.checks import reject_duplicate_items, require_reference
from app.services.inventory_service import InventoryService
from app.services.item_status import change_item_status, insert_rows, load_items_by_id, require_status_id
from app.services.transaction_number_service import generate_transaction_number
from app.services.transaction_snapshot_service import TransactionSnapshotService, snapshot_officer_name

logger = get_logger()

NOT_FOUND = "Data pengembalian tidak ditemukan"
BORROW_NOT_FOUND = "Transaksi peminjaman terkait tidak ditemukan"


def _is_good(condition: str) -> bool:
    return condition.lower() in GOOD_CONDITIONS


def _damage_note_error(serial_number) -> HTTPException:
    return HTTPException(status_code=422, detail=f"Catatan kerusakan wajib diisi untuk barang {serial_number}")


class ReturnService:
    def __init__(self):
        self.repo = ReturnRepository()
        self.log_svc = ActivityLogService()
        self.snapshot_svc = TransactionSnapshotService()

    # ── Helper respons ──

    def _compute_late(self, ret: Return) -> tuple[bool, int]:
        """Hitung apakah pengembalian terlambat dan berapa hari."""
        tx = ret.borrow_transaction
        if not tx or not tx.expected_return_date:
            return False, 0
        if ret.return_date > tx.expected_return_date:
            delta = (ret.return_date - tx.expected_return_date).days
            return True, delta
        return False, 0

    def _build_details(self, ret: Return) -> list[ReturnDetailResponse]:
        """Bangun daftar ReturnDetailResponse dari return_details."""
        detail_list = []
        for d in (ret.return_details or []):
            comp = d.inventory_component
            items = []
            for rdi in (d.return_detail_items or []):
                inv_item = rdi.inventory_item
                items.append(ReturnDetailItemResponse(
                    id=rdi.id,
                    inventory_item_id=rdi.inventory_item_id,
                    serial_number=inv_item.serial_number if inv_item else None,
                    condition=rdi.condition,
                    notes=rdi.notes,
                    status_after=inv_item.status.status_name if inv_item and inv_item.status else "",
                ))
            detail_list.append(ReturnDetailResponse(
                id=d.id,
                component={
                    "id": comp.id,
                    "item_name": comp.item_name,
                    "brand": comp.brand,
                    "model": comp.model,
                    "serial_number": comp.serial_number,
                } if comp else None,
                quantity=d.quantity,
                items=items,
            ))
        return detail_list

    def _resolve_details(self, ret: Return, snapshot_data: dict | None) -> list[ReturnDetailResponse]:
        """Detail barang dari snapshot arsip jika ada, selain itu dari data live."""
        if not (snapshot_data and snapshot_data.get("details")):
            return self._build_details(ret)
        return [
            ReturnDetailResponse(
                id=d.get("id") or 0,
                component=d.get("component"),
                quantity=d.get("quantity") or len(d.get("items") or []),
                items=[ReturnDetailItemResponse(**it) for it in (d.get("items") or [])],
            )
            for d in snapshot_data["details"]
        ]

    def _common_fields(self, ret: Return, snapshot_data: dict | None) -> dict:
        """Field yang sama pada respons daftar dan detail (snapshot diutamakan)."""
        tx = ret.borrow_transaction
        is_late, days_late = self._compute_late(ret)

        snapshot = snapshot_data or {}
        borrower_name = snapshot.get("borrower_name") or (tx.borrower.borrower_name if tx and tx.borrower else "")
        borrow_tx_num = snapshot.get("borrow_transaction_number") or (tx.transaction_number if tx else None)

        return {
            "id": ret.id,
            "transaction_number": ret.transaction_number,
            "daily_sequence": ret.daily_sequence,
            "borrow_transaction_number": borrow_tx_num,
            "borrow_transaction_id": tx.id if tx else None,
            "borrower_name": borrower_name,
            "received_by": ret.received_by,
            "officer_name": snapshot_officer_name(snapshot_data, ret, default=""),
            "return_date": ret.return_date,
            "expected_return_date": tx.expected_return_date if tx else None,
            "status": ret.status,
            "is_late": is_late,
            "days_late": days_late,
        }

    def _to_list_item(self, ret: Return, snapshot_data: dict | None = None) -> ReturnListResponse:
        common = self._common_fields(ret, snapshot_data)
        details = self._resolve_details(ret, snapshot_data)
        return ReturnListResponse(
            **common,
            items_count=len(details),
            total_items=sum(d.quantity for d in details),
            details=details,
        )

    def _to_detail(self, ret: Return, db: Session | None = None) -> ReturnResponse:
        """Respons detail. Tanpa `db`, snapshot arsip tidak dipakai (data live)."""
        snapshot_data = None
        if db:
            snap = self.snapshot_svc.get_snapshot(db, "return", ret.id)
            if snap and snap.get("snapshot_data"):
                snapshot_data = snap["snapshot_data"]

        tx = ret.borrow_transaction
        common = self._common_fields(ret, snapshot_data)
        details = self._resolve_details(ret, snapshot_data)

        return ReturnResponse(
            **common,
            borrow_id=ret.borrow_id,
            borrow_date=tx.borrow_date if tx else None,
            photo=ret.photo,
            signed_document=ret.signed_document,
            late_reason=ret.late_reason,
            details=details,
            transaction_status=tx.status if tx else None,
            created_at=ret.verified_at,
            extension=summarize_extension(tx),
        )

    def _reload_detail(self, db: Session, return_id: int) -> ReturnResponse:
        """Muat ulang pengembalian beserta relasinya lalu bentuk respons detail (data live)."""
        return self._to_detail(self.repo.get_with_details(db, return_id))

    # ── Helper umum ──

    def _require(self, ret: Return | None) -> Return:
        if not ret:
            raise HTTPException(status_code=404, detail=NOT_FOUND)
        return ret

    def _lock(self, db: Session, return_id: int) -> Return:
        """Kunci peminjaman asal lalu pengembaliannya, kemudian muat beserta relasinya."""
        borrow_id = db.query(Return.borrow_id).filter(Return.id == return_id).scalar()
        if borrow_id is not None:
            lock_row(db, BorrowTransaction, borrow_id)
        self._require(lock_row(db, Return, return_id))
        return self.repo.get_with_details(db, return_id)

    def _ensure_no_active_return(self, db: Session, borrow_id: int) -> None:
        """Satu peminjaman hanya boleh punya satu pengembalian yang tidak dibatalkan."""
        active = db.query(Return.id).filter(
            Return.borrow_id == borrow_id, Return.status != ReturnStatus.CANCELLED,
        ).first()
        if active:
            raise HTTPException(
                status_code=409,
                detail="Peminjaman ini sudah memiliki pengembalian yang menunggu verifikasi",
            )

    def _log(self, db: Session, return_id: int, user_id: int, activity: str, **extra) -> None:
        self.log_svc.log(db, user_id=user_id, activity=activity,
                         reference_table="returns", reference_id=return_id, **extra)

    # ── Read ──

    def get_returns(self, db: Session, *, page=1, size=10, start_date=None, end_date=None, search=None, order_dir="desc"):
        skip = (page - 1) * size
        rets = self.repo.get_filtered(db, start_date=start_date, end_date=end_date, search=search, skip=skip, limit=size, order_dir=order_dir)
        total = self.repo.count_filtered(db, start_date=start_date, end_date=end_date, search=search)
        if not rets:
            return [], total

        snap_map = self.snapshot_svc.get_snapshot_map(db, "return", [r.id for r in rets])
        return [self._to_list_item(r, snapshot_data=snap_map.get(r.id)) for r in rets], total

    def get_return_detail(self, db: Session, return_id: int) -> ReturnResponse:
        ret = self._require(self.repo.get_with_details(db, return_id))
        return self._to_detail(ret, db)

    def get_return_by_id(self, db: Session, return_id: int) -> Return | None:
        return self.repo.get(db, return_id)

    # ── Create ──

    def _find_borrow(self, db: Session, data: ReturnCreate) -> BorrowTransaction:
        """Cari transaksi pinjam: nomor transaksi diutamakan, lalu ID."""
        tx = None
        if data.borrow_transaction_number:
            tx = db.query(BorrowTransaction).filter(BorrowTransaction.transaction_number == data.borrow_transaction_number).first()
        if not tx and data.borrow_id:
            tx = db.query(BorrowTransaction).filter(BorrowTransaction.id == data.borrow_id).first()

        if not tx:
            raise HTTPException(status_code=404, detail="Transaksi peminjaman tidak ditemukan")
        return tx

    def _validate_borrow(self, tx: BorrowTransaction, data: ReturnCreate) -> None:
        """Validasi status peminjaman, tanggal kembali, dan alasan keterlambatan."""
        if tx.status != BorrowStatus.BORROWED:
            raise HTTPException(status_code=409, detail="Transaksi belum disetujui, sudah dikembalikan, atau dibatalkan")
        if data.return_date < tx.borrow_date:
            raise HTTPException(status_code=422, detail="Tanggal kembali tidak boleh sebelum tanggal pinjam")

        # Validasi keterlambatan
        if data.return_date > tx.expected_return_date:
            if not data.late_reason or not data.late_reason.strip():
                raise HTTPException(status_code=422, detail="Alasan keterlambatan wajib diisi karena pengembalian terlambat")

    def _validate_damage_notes(self, data: ReturnCreate, item_map: dict[int, InventoryItem]) -> None:
        """Catatan wajib diisi untuk setiap barang yang kondisinya rusak."""
        for detail in data.details:
            for item in detail.items:
                if not _is_good(item.condition) and not (item.notes or "").strip():
                    inv_item = item_map.get(item.inventory_item_id)
                    raise _damage_note_error((inv_item and inv_item.serial_number) or f"#{item.inventory_item_id}")

    def _validate_item_set(self, db: Session, tx: BorrowTransaction, data: ReturnCreate) -> None:
        """Barang yang dikembalikan harus sama persis dengan yang dipinjam."""
        borrowed_item_ids = {
            bdi.inventory_item_id
            for detail in tx.borrow_details
            for bdi in detail.borrow_detail_items
        }
        returned_item_ids = {
            item.inventory_item_id
            for detail in data.details
            for item in detail.items
        }

        # Pastikan semua yang dipinjam dikembalikan
        missing = borrowed_item_ids - returned_item_ids
        if missing:
            # Ambil info SN yang belum dikembalikan
            missing_items = db.query(InventoryItem).filter(InventoryItem.id.in_(missing)).all()
            missing_sns = [it.serial_number or f"#{it.id}" for it in missing_items]
            raise HTTPException(
                status_code=409,
                detail=f"Semua barang yang dipinjam harus dikembalikan. "
                        f"Barang yang belum dikembalikan: {', '.join(missing_sns[:5])}"
                        f"{' dan lainnya' if len(missing_sns) > 5 else ''}",
            )

        # Pastikan tidak ada item asing yang bukan milik transaksi ini
        extra = returned_item_ids - borrowed_item_ids
        if extra:
            extra_items = db.query(InventoryItem).filter(InventoryItem.id.in_(extra)).all()
            extra_sns = [it.serial_number or f"#{it.id}" for it in extra_items]
            raise HTTPException(
                status_code=409,
                detail=f"Barang berikut bukan milik transaksi ini: {', '.join(extra_sns)}",
            )

    def _validate_components(self, db: Session, data: ReturnCreate, item_map: dict[int, InventoryItem]) -> None:
        """Setiap barang harus ada dan terkait komponen yang benar."""
        for detail in data.details:
            comp = db.query(InventoryComponent).filter(
                InventoryComponent.id == detail.inventory_component_id
            ).first()
            if not comp:
                raise HTTPException(status_code=404, detail=f"Komponen ID {detail.inventory_component_id} tidak ditemukan")
            for item in detail.items:
                inv_item = item_map.get(item.inventory_item_id)
                if not inv_item or inv_item.inventory_component_id != detail.inventory_component_id:
                    raise HTTPException(
                        status_code=404,
                        detail=f"Item ID {item.inventory_item_id} tidak ditemukan pada komponen '{comp.item_name}'",
                    )

    def _add_details(self, db: Session, return_id: int, data: ReturnCreate) -> None:
        for detail_data in data.details:
            # Buat ReturnDetail per komponen
            rd = ReturnDetail(
                return_id=return_id,
                inventory_component_id=detail_data.inventory_component_id,
                quantity=len(detail_data.items),
            )
            db.add(rd)
            db.flush()

            # Buat ReturnDetailItem per barang fisik
            insert_rows(db, ReturnDetailItem, [
                {"return_detail_id": rd.id, "inventory_item_id": item_data.inventory_item_id,
                 "condition": item_data.condition, "notes": item_data.notes}
                for item_data in detail_data.items
            ])
            # Note: status item TIDAK diubah di sini — tetap Dipinjam sampai diverifikasi.

    def create_return(self, db: Session, data: ReturnCreate, current_user: User) -> ReturnResponse:
        tx = self._find_borrow(db, data)
        tx = lock_row(db, BorrowTransaction, tx.id)
        self._validate_borrow(tx, data)
        self._ensure_no_active_return(db, tx.id)
        require_reference(db, Officer, data.received_by, "Petugas")

        # Fetch all returned items in ONE query to avoid N+1 per serial number.
        returned_ids = [item.inventory_item_id for detail in data.details for item in detail.items]
        item_map = load_items_by_id(db, returned_ids)
        reject_duplicate_items(returned_ids, item_map)

        self._validate_damage_notes(data, item_map)
        self._validate_item_set(db, tx, data)
        self._validate_components(db, data, item_map)

        # Buat return
        ret_number, ret_seq = generate_transaction_number(db, "return")
        ret = Return(
            transaction_number=ret_number,
            daily_sequence=ret_seq,
            borrow_id=tx.id,
            received_by=data.received_by if data.received_by else None,
            photo=data.photo.strip() if data.photo else None,
            return_date=data.return_date,
            late_reason=data.late_reason.strip() if data.late_reason else None,
            status=ReturnStatus.PENDING,
        )
        db.add(ret)
        db.flush()

        self._add_details(db, ret.id, data)

        # Status peminjaman tetap Dipinjam sampai pengembalian diverifikasi.
        db.commit()
        db.refresh(ret)

        logger.info("Pengembalian %s dibuat oleh %s (borrow=%s)", ret.transaction_number or ret.id, current_user.full_name, data.borrow_id)

        self._log(db, ret.id, current_user.id,
                  f"{current_user.full_name} membuat pengembalian #{ret.id} (Menunggu)",
                  reference_path=f"/returns/{ret.id}")

        return self._reload_detail(db, ret.id)

    # ── Delete ──

    def delete_return(self, db: Session, return_id: int, current_user: User) -> dict:
        """Hapus pengembalian. Hanya status 'Menunggu' yang bisa dihapus.
        Karena status barang belum diubah, peminjaman tetap Dipinjam."""
        ret = self._lock(db, return_id)

        if ret.status != ReturnStatus.PENDING:
            raise HTTPException(status_code=409, detail=f"Hanya pengembalian dengan status 'Menunggu' yang bisa dihapus. Status saat ini: {status_label(ret.status)}")

        document_path = ret.signed_document

        # Hapus return_details terlebih dahulu (FK NOT NULL pada return_id)
        for rd in list(ret.return_details):
            db.delete(rd)
        db.flush()

        ret_id = ret.id
        db.delete(ret)
        db.commit()
        delete_upload(document_path)  # file baru dihapus setelah data benar-benar tersimpan

        logger.info("Pengembalian %s dihapus oleh %s", ret_id, current_user.full_name)

        self._log(db, ret_id, current_user.id,
                  f"{current_user.full_name} menghapus pengembalian #{ret_id}",
                  reference_path="/returns")

        return {"status": "success", "message": f"Pengembalian #{ret_id} berhasil dihapus."}

    # ── Update ──

    def _update_conditions(self, db: Session, ret: Return, details: list[dict]) -> None:
        """Perbarui kondisi dan catatan per barang."""
        # Map inventory_item_id → ReturnDetailItem dari data yang sudah dimuat
        rdi_by_item: dict[int, ReturnDetailItem] = {}
        for rd in (ret.return_details or []):
            for rdi in (rd.return_detail_items or []):
                rdi_by_item[rdi.inventory_item_id] = rdi

        new_ids = [item["inventory_item_id"] for detail in details for item in detail["items"]]
        reject_duplicate_items(new_ids, {i: rdi.inventory_item for i, rdi in rdi_by_item.items()})

        for detail_data in details:
            for item_data in detail_data["items"]:
                item_id = item_data["inventory_item_id"]
                if not _is_good(item_data["condition"]) and not (item_data.get("notes") or "").strip():
                    inv_item = db.query(InventoryItem).filter(InventoryItem.id == item_id).first()
                    raise _damage_note_error((inv_item and inv_item.serial_number) or f"#{item_id}")
                rdi = rdi_by_item.get(item_id)
                if rdi:
                    rdi.condition = item_data["condition"]
                    rdi.notes = item_data.get("notes")

    def update_return(self, db: Session, return_id: int, data, current_user: User) -> ReturnResponse:
        """Update pengembalian. Hanya status 'Menunggu' yang bisa diedit."""
        ret = self._lock(db, return_id)

        if ret.status != ReturnStatus.PENDING:
            raise HTTPException(
                status_code=409,
                detail=f"Hanya pengembalian dengan status 'Menunggu' yang bisa diedit. Status saat ini: {status_label(ret.status)}",
            )

        tx = ret.borrow_transaction
        if not tx:
            raise HTTPException(status_code=404, detail=BORROW_NOT_FOUND)

        update_data = data.model_dump(exclude_unset=True)

        if "received_by" in update_data:
            require_reference(db, Officer, update_data["received_by"], "Petugas")
            ret.received_by = update_data["received_by"] if update_data["received_by"] else None

        if update_data.get("return_date") is not None:
            if update_data["return_date"] < tx.borrow_date:
                raise HTTPException(status_code=422, detail="Tanggal kembali tidak boleh sebelum tanggal pinjam")
            ret.return_date = update_data["return_date"]

        if "photo" in update_data:
            ret.photo = update_data["photo"].strip() if update_data["photo"] else None

        # Catatan: field "Alasan Keterlambatan" tidak lagi diedit pada saat update.
        # late_reason hanya diisi saat pembuatan pengembalian (jika terlambat).

        # Update kondisi per barang
        if update_data.get("details") is not None:
            self._update_conditions(db, ret, update_data["details"])

        db.commit()
        db.refresh(ret)

        self._log(db, ret.id, current_user.id,
                  f"{current_user.full_name} memperbarui pengembalian #{return_id}")

        return self._reload_detail(db, ret.id)

    def upload_signed_document(self, db: Session, return_id: int, document_path: str,
                               current_user) -> ReturnResponse:
        """Upload dokumen pengembalian yang sudah ditandatangani. Hanya untuk status Pending."""
        ret = self._require(lock_row(db, Return, return_id))

        if ret.status != ReturnStatus.PENDING:
            raise HTTPException(status_code=400, detail=f"Upload dokumen hanya bisa dilakukan saat status Menunggu. Status saat ini: {status_label(ret.status)}.")

        previous_path = ret.signed_document
        ret.signed_document = document_path
        db.commit()
        delete_upload(previous_path)
        db.refresh(ret)

        user_name = current_user.full_name
        user_id_val = current_user.id
        logger.info("Dokumen pengembalian %s diupload oleh %s", ret.transaction_number or return_id, user_name)
        self._log(db, ret.id, user_id_val,
                  f"{user_name} mengupload dokumen tertandatangan untuk pengembalian #{return_id}",
                  reference_path=f"/returns/{ret.id}")

        return self._reload_detail(db, return_id)

    # ── Verifikasi ──

    def _apply_conditions(
        self, db: Session, ret: Return, tx: BorrowTransaction, current_user: User,
    ) -> tuple[set[int], int, list[dict]]:
        """Ubah status barang sesuai kondisi pengembalian.

        Return (ID unit terdampak, jumlah barang rusak, rincian rusak per unit).
        """
        available_id = require_status_id(db, ItemStatus.AVAILABLE)
        broken_id = require_status_id(db, ItemStatus.BROKEN)

        affected_component_ids = set()
        total_broken = 0
        broken_comps = {}

        for rd in ret.return_details:
            for rdi in rd.return_detail_items:
                item = rdi.inventory_item
                if not item:
                    continue
                is_good = _is_good(rdi.condition)
                affected_component_ids.add(item.inventory_component_id)
                change_item_status(
                    db, item, available_id if is_good else broken_id,
                    source=HistorySource.RETURN, return_id=ret.id, borrow_id=tx.id,
                    user_id=current_user.id,
                    notes=rdi.notes if rdi.notes else f"Pengembalian #{ret.transaction_number or ret.id} (Kondisi: {rdi.condition})",
                )

                if not is_good:
                    total_broken += 1
                    cid = item.inventory_component_id
                    if cid not in broken_comps:
                        comp = db.query(InventoryComponent).filter(InventoryComponent.id == cid).first()
                        broken_comps[cid] = {"item_name": comp.item_name if comp else f"#{cid}", "count": 0}
                    broken_comps[cid]["count"] += 1

        broken_details = [
            {"item_name": v["item_name"], "quantity": v["count"]}
            for v in broken_comps.values()
        ]
        return affected_component_ids, total_broken, broken_details

    def verify_return(self, db: Session, return_id: int, current_user: User) -> ReturnResponse:
        """Admin menyetujui pengembalian — ubah status barang sesuai kondisi dan tandai Selesai."""
        ret = self._lock(db, return_id)
        if ret.status == ReturnStatus.COMPLETED:
            raise HTTPException(status_code=409, detail="Pengembalian sudah diverifikasi sebelumnya")
        if ret.status != ReturnStatus.PENDING:
            raise HTTPException(status_code=409, detail=f"Hanya pengembalian dengan status 'Menunggu' yang bisa diverifikasi (current: {status_label(ret.status)})")

        tx = ret.borrow_transaction
        if not tx:
            raise HTTPException(status_code=404, detail=BORROW_NOT_FOUND)

        if not ret.signed_document:
            raise HTTPException(status_code=409, detail="Dokumen tertandatangan harus diunggah terlebih dahulu sebelum memverifikasi pengembalian")

        affected_component_ids, total_broken, broken_details = self._apply_conditions(db, ret, tx, current_user)

        tx.status = BorrowStatus.RETURNED
        inv_svc = InventoryService()
        for cid in sorted(affected_component_ids):
            # Tanpa commit di tengah jalan: kunci tetap dipegang dan hasilnya utuh
            inv_svc.recompute_component_status(db, cid, commit=False)

        ret.status = ReturnStatus.COMPLETED
        ret.verified_at = datetime.utcnow()
        self.snapshot_svc.create_borrow_snapshot(db, tx, archived_by=current_user.id)
        self.snapshot_svc.create_return_snapshot(db, ret, archived_by=current_user.id)
        db.commit()
        db.refresh(ret)

        logger.info("Pengembalian %s diverifikasi oleh %s", ret.transaction_number or return_id, current_user.full_name)

        self._log(db, ret.id, current_user.id,
                  f"{current_user.full_name} memverifikasi pengembalian #{return_id}",
                  reference_path=f"/returns/{ret.id}")

        if total_broken > 0:
            self._log(db, ret.id, current_user.id,
                      f"{total_broken} item rusak dicatat dalam pengembalian #{ret.id}",
                      extra_data=json.dumps(broken_details, ensure_ascii=False))

        return self._reload_detail(db, ret.id)

    def reject_return(self, db: Session, return_id: int, current_user: User) -> ReturnResponse:
        """Admin menolak pengembalian — batalkan return, peminjaman tetap Dipinjam."""
        ret = self._lock(db, return_id)
        if ret.status != ReturnStatus.PENDING:
            raise HTTPException(status_code=409, detail=f"Hanya pengembalian dengan status 'Menunggu' yang bisa ditolak (current: {status_label(ret.status)})")

        ret.status = ReturnStatus.CANCELLED
        self.snapshot_svc.create_return_snapshot(db, ret, archived_by=current_user.id)
        db.commit()
        db.refresh(ret)

        logger.info("Pengembalian %s ditolak oleh %s", ret.transaction_number or return_id, current_user.full_name)

        self._log(db, ret.id, current_user.id,
                  f"{current_user.full_name} menolak pengembalian #{return_id}",
                  reference_path=f"/returns/{ret.id}")

        return self._reload_detail(db, ret.id)
