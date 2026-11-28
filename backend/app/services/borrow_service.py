"""BorrowService — logika bisnis transaksi peminjaman. (FR-15 s.d FR-22, FR-27)"""
from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.core.constants import BorrowStatus, HistorySource, ItemStatusId
from app.core.locking import lock_row
from app.core.logging_config import get_logger
from app.core.upload import delete_upload
from app.core.status_labels import status_label
from app.models.borrow_detail import BorrowDetail
from app.models.borrow_detail_item import BorrowDetailItem
from app.models.borrow_transaction import BorrowTransaction
from app.models.borrower import Borrower
from app.models.inventory_item import InventoryItem
from app.models.item_status_history import ItemStatusHistory
from app.models.officer import Officer
from app.models.return_ import Return
from app.models.user import User
from app.repositories.borrow_repository import BorrowRepository
from app.repositories.inventory_component_repository import InventoryComponentRepository
from app.schemas.borrow import (
    BorrowDetailResponse, BorrowTransactionCreate, BorrowTransactionListResponse,
    BorrowTransactionResponse, ComponentBrief, BorrowerBrief, OfficerBrief,
    SelectedItemResponse,
)
from app.services.activity_log_service import ActivityLogService
from app.services.borrow_extension_service import summarize_extension
from app.services.checks import reject_duplicate_items, require_reference
from app.services.item_status import change_item_status, insert_rows, load_items_by_id, record_status_change
from app.services.transaction_number_service import generate_transaction_number
from app.services.transaction_snapshot_service import TransactionSnapshotService, snapshot_officer_name

logger = get_logger()

NOT_FOUND = "Transaksi tidak ditemukan"


def _selected_item_ids(details) -> list[int]:
    """Gabungan ID barang dari seluruh detail request."""
    return [item_id for detail in details for item_id in detail.inventory_item_ids]


def _with_reason(activity: str, reason: str | None) -> str:
    return f"{activity}. {reason}" if reason else activity


def _iter_detail_items(tx: BorrowTransaction):
    """Iterasi seluruh barang fisik pada sebuah transaksi: (detail, barang)."""
    for detail in (tx.borrow_details or []):
        for detail_item in (detail.borrow_detail_items or []):
            yield detail, detail_item.inventory_item


class BorrowService:
    def __init__(self):
        self.repo = BorrowRepository()
        self.comp_repo = InventoryComponentRepository()
        self.log_svc = ActivityLogService()
        self.snapshot_svc = TransactionSnapshotService()

    # ── Helper respons ──

    def _build_details(self, tx) -> list[BorrowDetailResponse]:
        """Bangun daftar BorrowDetailResponse dari borrow_details transaksi."""
        details = []
        for d in (tx.borrow_details or []):
            comp = d.inventory_component
            selected_items = []
            for bdi in (d.borrow_detail_items or []):
                item = bdi.inventory_item
                selected_items.append(SelectedItemResponse(
                    id=item.id,
                    serial_number=item.serial_number,
                ))
            details.append(BorrowDetailResponse(
                id=d.id,
                component=ComponentBrief(
                    id=comp.id, item_name=comp.item_name,
                    brand=comp.brand, model=comp.model,
                    serial_number=comp.serial_number,
                    total_quantity=comp.total_quantity,
                    status=comp.status.status_name if comp.status else "",
                ) if comp else None,
                quantity=d.quantity,
                selected_items=selected_items,
            ))
        return details

    def _resolve_details(self, tx, snapshot_data: dict | None) -> list[BorrowDetailResponse]:
        """Detail barang dari snapshot arsip jika ada, selain itu dari data live."""
        if not (snapshot_data and snapshot_data.get("details")):
            return self._build_details(tx)
        return [
            BorrowDetailResponse(
                id=d.get("id") or 0,
                component=ComponentBrief(**d["component"]) if d.get("component") else None,
                quantity=d.get("quantity") or len(d.get("selected_items") or []),
                selected_items=[SelectedItemResponse(**it) for it in (d.get("selected_items") or [])],
            )
            for d in snapshot_data["details"]
        ]

    def _resolve_borrower(self, tx, snapshot_data: dict | None) -> BorrowerBrief | None:
        """Peminjam dari snapshot arsip jika ada, selain itu dari data live."""
        if not snapshot_data:
            return BorrowerBrief.model_validate(tx.borrower) if tx.borrower else None

        b_data = snapshot_data.get("borrower")
        if b_data and b_data.get("borrower_type"):
            borrower_type = b_data.get("borrower_type")
        elif tx and tx.borrower and tx.borrower.borrower_type:
            live_type = tx.borrower.borrower_type
            borrower_type = live_type.value if hasattr(live_type, "value") else str(live_type)
        else:
            borrower_type = None

        if not (b_data or tx.borrower):
            return None
        return BorrowerBrief(
            id=b_data.get("id") or (tx.borrower.id if tx.borrower else 0),
            borrower_name=b_data.get("borrower_name") or b_data.get("name") or (tx.borrower.borrower_name if tx.borrower else ""),
            borrower_type=borrower_type,
        )

    def _resolve_officer(self, tx, snapshot_data: dict | None) -> OfficerBrief | None:
        """Petugas dari snapshot arsip jika ada, selain itu dari data live."""
        o_data = snapshot_data.get("officer") if snapshot_data else None
        if o_data:
            return OfficerBrief(
                id=o_data.get("id") or 0,
                officer_name=o_data.get("officer_name") or o_data.get("name") or "",
                nip=o_data.get("nip"),
                position=o_data.get("position"),
                institution=o_data.get("institution"),
            )
        return OfficerBrief.model_validate(tx.officer) if tx.officer else None

    def _to_list_item(self, tx: BorrowTransaction, snapshot_data: dict | None = None) -> BorrowTransactionListResponse:
        borrower_obj = self._resolve_borrower(tx, snapshot_data)
        officer_name = snapshot_officer_name(snapshot_data, tx)
        details = self._resolve_details(tx, snapshot_data)

        return BorrowTransactionListResponse(
            id=tx.id,
            transaction_number=tx.transaction_number,
            daily_sequence=tx.daily_sequence,
            borrower=borrower_obj,
            issued_by=tx.issued_by,
            officer_name=officer_name,
            borrow_date=tx.borrow_date,
            expected_return_date=tx.expected_return_date,
            status=tx.status,
            signed_document=tx.signed_document,
            items_count=len(details),
            total_items=sum(d.quantity for d in details),
            details=details,
            created_at=tx.created_at,
        )

    def _to_detail(self, tx: BorrowTransaction, db: Session) -> BorrowTransactionResponse:
        snap = self.snapshot_svc.get_snapshot(db, "borrow", tx.id)
        snapshot_data = snap.get("snapshot_data") if snap else None

        borrower_obj = self._resolve_borrower(tx, snapshot_data)
        officer_obj = self._resolve_officer(tx, snapshot_data)
        details = self._resolve_details(tx, snapshot_data)

        return BorrowTransactionResponse(
            id=tx.id,
            transaction_number=tx.transaction_number,
            daily_sequence=tx.daily_sequence,
            borrower=borrower_obj,
            officer=officer_obj,
            issued_by=tx.issued_by,
            borrow_date=tx.borrow_date,
            expected_return_date=tx.expected_return_date,
            status=tx.status,
            photo=tx.photo,
            signed_document=tx.signed_document,
            item_description=tx.item_description,
            purpose=tx.purpose,
            details=details,
            extension=summarize_extension(tx),
            created_at=tx.created_at,
        )

    def _reload_detail(self, db: Session, transaction_id: int) -> BorrowTransactionResponse:
        """Muat ulang transaksi beserta relasinya lalu bentuk respons detail."""
        return self._to_detail(self.repo.get_with_details(db, transaction_id), db)

    # ── Helper umum ──

    def _require(self, tx: BorrowTransaction | None) -> BorrowTransaction:
        if not tx:
            raise HTTPException(status_code=404, detail=NOT_FOUND)
        return tx

    def _log(self, db: Session, tx_id: int, user_id: int | None, activity: str) -> None:
        """Catat log aktivitas yang menunjuk ke satu transaksi peminjaman."""
        self.log_svc.log(db, user_id=user_id, activity=activity,
                         reference_table="borrow_transactions", reference_id=tx_id,
                         reference_path=f"/borrow/transactions/{tx_id}")

    def _release_held_items(self, db: Session, tx: BorrowTransaction, user_id: int) -> None:
        """Kembalikan barang yang Ditahan oleh transaksi ini menjadi Tersedia."""
        for _, item in _iter_detail_items(tx):
            if item and item.status_id == ItemStatusId.ON_HOLD:
                change_item_status(db, item, ItemStatusId.AVAILABLE,
                                   source=HistorySource.BORROW, borrow_id=tx.id, user_id=user_id)

    def _add_detail(self, db: Session, borrow_id: int, component_id: int, quantity: int) -> BorrowDetail:
        """Tambah satu borrow_detail dan flush agar ID-nya tersedia."""
        bd = BorrowDetail(borrow_id=borrow_id, inventory_component_id=component_id, quantity=quantity)
        db.add(bd)
        db.flush()
        return bd

    def _lock(self, db: Session, transaction_id: int) -> BorrowTransaction:
        """Kunci transaksi sebelum mengubah statusnya, lalu muat beserta relasinya."""
        self._require(lock_row(db, BorrowTransaction, transaction_id))
        return self.repo.get_with_details(db, transaction_id)

    # ── Create ──

    def _validate_new_detail(self, db: Session, detail, item_map: dict[int, InventoryItem]) -> None:
        """Validasi satu detail pengajuan: unit, SN yang dipilih, jumlah, dan stok."""
        comp = self.comp_repo.get(db, detail.inventory_component_id)
        if not comp:
            raise HTTPException(status_code=404, detail=f"Unit ID {detail.inventory_component_id} tidak ditemukan")
        if comp.deleted_at is not None:
            raise HTTPException(status_code=400, detail=f"Unit '{comp.item_name}' sudah dihapus dan tidak bisa dipinjam")

        item_ids = detail.inventory_item_ids
        if not item_ids:
            raise HTTPException(status_code=400, detail="inventory_item_ids wajib diisi (minimal 1 SN)")

        # Validasi setiap item yang dipilih
        for item_id in item_ids:
            item = item_map.get(item_id)
            if not item or item.inventory_component_id != detail.inventory_component_id:
                raise HTTPException(status_code=404, detail=f"Item ID {item_id} tidak ditemukan pada unit '{comp.item_name}'")
            if item.status_id != ItemStatusId.AVAILABLE:
                raise HTTPException(
                    status_code=409,
                    detail=f"Item SN '{item.serial_number or '-'}' pada unit '{comp.item_name}' tidak tersedia (status: {item.status.status_name if item.status else 'N/A'})",
                )

        # Pastikan quantity == jumlah SN yang dipilih
        if detail.quantity is not None and detail.quantity != len(item_ids):
            raise HTTPException(
                status_code=400,
                detail=f"Quantity ({detail.quantity}) tidak sesuai dengan jumlah SN yang dipilih ({len(item_ids)}) pada unit '{comp.item_name}'",
            )

        # Pastikan tidak melebihi stok Available
        available = self.comp_repo.get_available_quantity(db, comp.id)
        if len(item_ids) > available:
            raise HTTPException(
                status_code=409,
                detail=f"Stok tidak mencukupi: '{comp.item_name}'. Diminta {len(item_ids)}, tersedia {available}",
            )

    def create_borrow(self, db: Session, data: BorrowTransactionCreate, current_user: User) -> BorrowTransactionResponse:
        # validasi borrower
        borrower = db.query(Borrower).filter(Borrower.id == data.borrower_id).first()
        if not borrower:
            raise HTTPException(status_code=404, detail="Data peminjam tidak ditemukan")
        if borrower.deleted_at is not None:
            raise HTTPException(status_code=400, detail="Peminjam sudah dihapus dan tidak bisa digunakan untuk transaksi baru")

        # Fetch all selected items in ONE query to avoid N+1 per serial number.
        # Dikunci sampai commit supaya barang yang sama tidak bisa dipinjam dua kali.
        require_reference(db, Officer, data.issued_by, "Petugas")
        item_map = load_items_by_id(db, _selected_item_ids(data.details), lock=True)
        reject_duplicate_items(_selected_item_ids(data.details), item_map)

        # validasi setiap detail + SN yang dipilih
        for detail in data.details:
            self._validate_new_detail(db, detail, item_map)

        # Semua peminjaman start dengan status "Menunggu" — menunggu admin approve
        tx_number, tx_seq = generate_transaction_number(db, "borrow")
        tx = BorrowTransaction(
            transaction_number=tx_number,
            daily_sequence=tx_seq,
            borrower_id=data.borrower_id,
            issued_by=data.issued_by if data.issued_by else None,
            borrow_date=data.borrow_date,
            expected_return_date=data.expected_return_date,
            photo=data.photo.strip() if data.photo else None,
            item_description=data.item_description.strip() if data.item_description else None,
            purpose=data.purpose.strip() if data.purpose else None,
            status=BorrowStatus.PENDING,
        )
        db.add(tx)
        db.flush()

        for detail in data.details:
            item_ids = detail.inventory_item_ids
            bd = self._add_detail(db, tx.id, detail.inventory_component_id, detail.quantity or len(item_ids))

            # Simpan item-item yang dipilih ke borrow_detail_items
            insert_rows(db, BorrowDetailItem, [
                {"borrow_detail_id": bd.id, "inventory_item_id": item_id} for item_id in item_ids
            ])
            # Barang Ditahan selama transaksi berstatus Menunggu
            for item_id in item_ids:
                item = item_map.get(item_id)
                if item and item.status_id == ItemStatusId.AVAILABLE:
                    change_item_status(
                        db, item, ItemStatusId.ON_HOLD,
                        source=HistorySource.BORROW, borrow_id=tx.id, user_id=current_user.id,
                        notes=f"Barang ditahan untuk pengajuan peminjaman #{tx.transaction_number or tx.id}",
                    )

        db.commit()

        db.refresh(tx)

        logger.info("Peminjaman %s dibuat oleh %s (peminjam=%s)", tx.transaction_number or tx.id, current_user.full_name, data.borrower_id)

        self._log(db, tx.id, current_user.id,
                  f"{current_user.full_name} membuat peminjaman #{tx.id} (Menunggu persetujuan)")

        return self._reload_detail(db, tx.id)

    # ── Read ──

    def get_transactions(self, db: Session, *, current_user: User | None = None, page=1, size=10, **filters):
        skip = (page - 1) * size
        txs = self.repo.get_filtered(db, skip=skip, limit=size, **filters)
        total = self.repo.count_filtered(db, **filters)
        if not txs:
            return [], total

        snap_map = self.snapshot_svc.get_snapshot_map(db, "borrow", [t.id for t in txs])
        return [self._to_list_item(tx, snapshot_data=snap_map.get(tx.id)) for tx in txs], total

    def get_transaction_detail(self, db: Session, transaction_id: int) -> BorrowTransactionResponse:
        tx = self._require(self.repo.get_with_details(db, transaction_id))
        return self._to_detail(tx, db)

    # ── Approval ──

    def approve_borrow(
        self, db: Session, transaction_id: int, current_user: User, reason: str | None = None,
    ) -> BorrowTransactionResponse:
        tx = self._lock(db, transaction_id)
        if tx.status != BorrowStatus.PENDING:
            raise HTTPException(status_code=409, detail="Hanya transaksi dengan status Menunggu yang bisa disetujui")

        if not tx.signed_document:
            raise HTTPException(status_code=409, detail="Dokumen tertandatangan harus diunggah terlebih dahulu sebelum menyetujui peminjaman")

        # Validasi ulang: semua item yang dipilih masih Ditahan (milik transaksi ini)
        for detail, item in _iter_detail_items(tx):
            if item.status_id != ItemStatusId.ON_HOLD:  # mungkin sudah diambil transaksi lain
                raise HTTPException(
                    status_code=409,
                    detail=f"Item SN '{item.serial_number or '-'}' pada unit '{detail.inventory_component.item_name}' "
                           f"sudah tidak tersedia (status: {item.status.status_name if item.status else 'N/A'})",
                )

        # Set status ke Borrowed
        tx.status = BorrowStatus.BORROWED

        # Mark item yang dipilih sebagai "Borrowed" dan catat riwayat
        for _, item in _iter_detail_items(tx):
            if item.status_id == ItemStatusId.ON_HOLD:
                change_item_status(
                    db, item, ItemStatusId.BORROWED,
                    source=HistorySource.BORROW, borrow_id=tx.id, user_id=current_user.id,
                    notes=f"Peminjaman #{tx.transaction_number or tx.id} disetujui",
                )

        db.commit()
        db.refresh(tx)

        logger.info("Peminjaman %s disetujui oleh %s", tx.transaction_number or transaction_id, current_user.full_name)

        self._log(db, tx.id, current_user.id,
                  _with_reason(f"{current_user.full_name} menyetujui peminjaman #{transaction_id}", reason))

        return self._reload_detail(db, tx.id)

    def reject_borrow(self, db: Session, transaction_id: int, reason: str | None, current_user: User) -> BorrowTransactionResponse:
        tx = self._lock(db, transaction_id)
        if tx.status != BorrowStatus.PENDING:
            raise HTTPException(status_code=409, detail="Hanya transaksi dengan status Menunggu yang bisa ditolak")

        self._release_held_items(db, tx, current_user.id)

        tx.status = BorrowStatus.CANCELLED
        self.snapshot_svc.create_borrow_snapshot(db, tx, archived_by=current_user.id)
        db.commit()
        db.refresh(tx)

        logger.info("Peminjaman %s ditolak oleh %s", tx.transaction_number or transaction_id, current_user.full_name)

        self._log(db, tx.id, current_user.id,
                  _with_reason(f"{current_user.full_name} menolak peminjaman #{transaction_id}", reason))

        return self._reload_detail(db, tx.id)

    def cancel_borrow(self, db: Session, transaction_id: int, current_user: User) -> BorrowTransactionResponse:
        """Batalkan transaksi yang sedang Dipinjam — Admin only."""
        tx = self._lock(db, transaction_id)
        if tx.status != BorrowStatus.BORROWED:
            raise HTTPException(status_code=409, detail="Hanya transaksi dengan status Dipinjam yang bisa dibatalkan")

        tx.status = BorrowStatus.CANCELLED
        self._return_selected_items_to_available(db, tx)
        # Catat riwayat status untuk setiap item
        for _, item in _iter_detail_items(tx):
            if item.status_id == ItemStatusId.AVAILABLE and item.status:  # seharusnya Available setelah _return
                record_status_change(
                    db, item_id=item.id, component_id=item.inventory_component_id,
                    from_status_id=ItemStatusId.BORROWED, to_status_id=ItemStatusId.AVAILABLE,
                    source=HistorySource.BORROW, borrow_id=tx.id, user_id=current_user.id,
                )
        self.snapshot_svc.create_borrow_snapshot(db, tx, archived_by=current_user.id)
        db.commit()
        db.refresh(tx)

        logger.info("Peminjaman %s dibatalkan oleh %s", tx.transaction_number or transaction_id, current_user.full_name)

        self._log(db, tx.id, current_user.id,
                  f"{current_user.full_name} membatalkan peminjaman #{transaction_id}")

        return self._reload_detail(db, tx.id)

    def _return_selected_items_to_available(self, db: Session, tx) -> None:
        """Kembalikan item yang dipinjam ke status Available (untuk cancel/return)."""
        for _, item in _iter_detail_items(tx):
            if item.status_id == ItemStatusId.BORROWED:
                item.status_id = ItemStatusId.AVAILABLE

    def get_selected_items(self, tx) -> dict[int, list[InventoryItem]]:
        """Dapatkan dictionary mapping component_id → list of items per borrow_detail."""
        result = {}
        for d in tx.borrow_details:
            cid = d.inventory_component_id
            if cid not in result:
                result[cid] = []
            for bdi in d.borrow_detail_items:
                result[cid].append(bdi.inventory_item)
        return result

    # ── Update ──

    def _apply_metadata_changes(self, db: Session, tx: BorrowTransaction, update_data: dict, is_pending: bool) -> None:
        """Terapkan perubahan selain daftar barang. Sebagian field hanya boleh saat Menunggu."""

        def require_pending(message: str) -> None:
            if not is_pending:
                raise HTTPException(status_code=400, detail=message)

        if update_data.get("borrow_date") is not None:
            require_pending("Tanggal pinjam hanya bisa diubah saat status Menunggu")
            tx.borrow_date = update_data["borrow_date"]

        if update_data.get("expected_return_date") is not None:
            tx.expected_return_date = update_data["expected_return_date"]

        if "issued_by" in update_data:
            require_reference(db, Officer, update_data["issued_by"], "Petugas")
            tx.issued_by = update_data["issued_by"] if update_data["issued_by"] else None

        if update_data.get("borrower_id") is not None:
            require_pending("Peminjam hanya bisa diubah saat status Menunggu")
            borrower = db.query(Borrower).filter(Borrower.id == update_data["borrower_id"]).first()
            if not borrower:
                raise HTTPException(status_code=404, detail="Data peminjam tidak ditemukan")
            if borrower.deleted_at is not None:
                raise HTTPException(status_code=400, detail="Peminjam sudah dihapus dan tidak bisa digunakan")
            tx.borrower_id = update_data["borrower_id"]

        if "photo" in update_data:
            tx.photo = update_data["photo"].strip() if update_data["photo"] else None

        # Deskripsi & tujuan barang — hanya bisa diubah saat Pending
        if update_data.get("item_description") is not None:
            require_pending("Deskripsi barang hanya bisa diubah saat status Menunggu")
            tx.item_description = update_data["item_description"].strip()

        if update_data.get("purpose") is not None:
            require_pending("Tujuan barang hanya bisa diubah saat status Menunggu")
            tx.purpose = update_data["purpose"].strip()

    def _validate_replacement_detail(
        self, db: Session, tx: BorrowTransaction, detail, item_map: dict[int, InventoryItem],
    ) -> None:
        """Validasi satu detail pengganti saat mengedit transaksi Menunggu."""
        comp = self.comp_repo.get(db, detail.inventory_component_id)
        if not comp:
            raise HTTPException(status_code=404, detail=f"Unit ID {detail.inventory_component_id} tidak ditemukan")
        item_ids = detail.inventory_item_ids
        if not item_ids:
            raise HTTPException(status_code=400, detail="inventory_item_ids wajib diisi (minimal 1 SN)")
        for item_id in item_ids:
            item = item_map.get(item_id)
            if not item or item.inventory_component_id != detail.inventory_component_id:
                raise HTTPException(status_code=404, detail=f"Item ID {item_id} tidak ditemukan pada unit '{comp.item_name}'")
            # Item baru harus Available, atau sudah milik transaksi ini (Ditahan)
            is_owned = any(
                item_id == bdi.inventory_item_id
                for d in (tx.borrow_details or [])
                for bdi in (d.borrow_detail_items or [])
            )
            if item.status_id != ItemStatusId.AVAILABLE and not is_owned:
                raise HTTPException(
                    status_code=409,
                    detail=f"Item SN '{item.serial_number or '-'}' pada unit '{comp.item_name}' tidak tersedia",
                )

    def _replace_details(self, db: Session, tx: BorrowTransaction, new_details, current_user: User) -> None:
        """Ganti seluruh daftar barang transaksi Menunggu."""
        if not new_details:
            raise HTTPException(status_code=400, detail="Minimal 1 unit harus dipilih")

        # Fetch all selected items in ONE query to avoid N+1 per serial number.
        item_map = load_items_by_id(db, _selected_item_ids(new_details), lock=True)
        reject_duplicate_items(_selected_item_ids(new_details), item_map)

        # Validasi setiap detail baru (data.details adalah objek Pydantic, bukan dict)
        for detail in new_details:
            self._validate_replacement_detail(db, tx, detail, item_map)

        # Kembalikan semua item lama dari Ditahan → Available
        self._release_held_items(db, tx, current_user.id)

        # Hapus borrow_detail_items & borrow_details lama
        for d in list(tx.borrow_details or []):
            for bdi in list(d.borrow_detail_items or []):
                db.delete(bdi)
            db.delete(d)
        db.flush()

        # Buat borrow_details baru + borrow_detail_items
        for detail in new_details:
            bd = self._add_detail(db, tx.id, detail.inventory_component_id, len(detail.inventory_item_ids))
            insert_rows(db, BorrowDetailItem, [
                {"borrow_detail_id": bd.id, "inventory_item_id": item_id} for item_id in detail.inventory_item_ids
            ])
            for item_id in detail.inventory_item_ids:
                item = item_map.get(item_id)
                if item and item.status_id == ItemStatusId.AVAILABLE:  # Available → Ditahan
                    item.status_id = ItemStatusId.ON_HOLD

    def update_borrow(self, db: Session, transaction_id: int, data, current_user: User) -> BorrowTransactionResponse:
        """Update transaksi peminjaman.
        - Status Menunggu: boleh edit peminjam, tanggal, petugas, dan daftar barang.
        - Status Dipinjam: hanya boleh edit tanggal rencana kembali & petugas (metadata).
        - Status Dikembalikan / Dibatalkan: tidak bisa diedit."""
        tx = self._lock(db, transaction_id)

        if tx.status not in (BorrowStatus.PENDING, BorrowStatus.BORROWED):
            raise HTTPException(
                status_code=409,
                detail=f"Transaksi dengan status '{status_label(tx.status)}' tidak bisa diedit. "
                       f"Hanya status Menunggu dan Dipinjam yang bisa diedit.",
            )

        is_pending = tx.status == BorrowStatus.PENDING

        # Validasi & update metadata
        self._apply_metadata_changes(db, tx, data.model_dump(exclude_unset=True), is_pending)

        # Validasi tanggal: expected_return_date >= borrow_date
        if tx.expected_return_date < tx.borrow_date:
            raise HTTPException(status_code=422, detail="Tanggal rencana pengembalian harus >= tanggal peminjaman")

        # Update daftar barang (hanya Pending)
        if data.details is not None:
            if not is_pending:
                raise HTTPException(status_code=400, detail="Daftar barang hanya bisa diubah saat status Menunggu")
            self._replace_details(db, tx, data.details, current_user)

        db.commit()
        db.refresh(tx)

        self._log(db, tx.id, current_user.id,
                  f"{current_user.full_name} memperbarui peminjaman #{transaction_id}")

        return self._reload_detail(db, tx.id)

    # ── Bulk Delete ──

    def _detach_history(self, db: Session, attribute: str, ids: list[int], label: str) -> None:
        """Putuskan referensi riwayat ke transaksi yang akan dihapus agar riwayat tetap ada."""
        column = getattr(ItemStatusHistory, attribute)
        for history in db.query(ItemStatusHistory).filter(column.in_(ids)).all():
            note = f"{label} #{getattr(history, attribute)} telah dihapus"
            history.notes = f"{history.notes} | {note}" if history.notes else note
            setattr(history, attribute, None)
        db.flush()

    def bulk_delete_transactions(self, db: Session, ids: list[int], current_user: User) -> dict:
        """Hapus transaksi secara massal. Hanya transaksi status Pending yang bisa dihapus."""
        txs = self.repo.get_by_ids(db, ids, lock=True)

        if not txs:
            raise HTTPException(status_code=404, detail=NOT_FOUND)

        blocked_ids = [tx.id for tx in txs if tx.status != BorrowStatus.PENDING]
        if blocked_ids:
            raise HTTPException(
                status_code=409,
                detail={
                    "message": "Beberapa transaksi tidak bisa dihapus. Hanya transaksi berstatus 'Menunggu' yang bisa dihapus.",
                    "blocked_ids": blocked_ids,
                },
            )
        deletable_ids = [tx.id for tx in txs]

        # Kembalikan item dari Ditahan → Available untuk transaksi Menunggu
        for tx in txs:
            self._release_held_items(db, tx, current_user.id)
        db.flush()

        # Riwayat status tetap disimpan, hanya referensinya yang diputus
        self._detach_history(db, "borrow_transaction_id", deletable_ids, "Transaksi peminjaman")
        linked_return_ids = [
            r[0] for r in db.query(Return.id).filter(Return.borrow_id.in_(deletable_ids)).all()
        ]
        if linked_return_ids:
            self._detach_history(db, "return_id", linked_return_ids, "Pengembalian")

        # Hapus terkait: return_detail_items → return_details → returns → borrow_detail_items → borrow_details → activity_logs → transaksi
        self.repo.delete_return_detail_items_by_transaction_ids(db, deletable_ids)
        self.repo.delete_return_details_by_transaction_ids(db, deletable_ids)
        self.repo.delete_returns_by_transaction_ids(db, deletable_ids)
        self.repo.delete_borrow_detail_items_by_transaction_ids(db, deletable_ids)
        self.repo.delete_details_by_transaction_ids(db, deletable_ids)
        self.repo.delete_activity_logs_by_transaction_ids(db, deletable_ids)
        deleted_count = self.repo.delete_by_ids(db, deletable_ids)

        db.commit()

        logger.info("%d transaksi peminjaman dihapus massal oleh %s", deleted_count, current_user.full_name)

        self.log_svc.log(db, user_id=current_user.id,
                         activity=f"{current_user.full_name} menghapus {deleted_count} transaksi peminjaman secara massal (IDs: {deletable_ids})",
                         reference_table="borrow_transactions", reference_id=None)

        return {"deleted_count": deleted_count, "deleted_ids": deletable_ids}

    # ── Signed Document ──

    def _set_signed_document(self, db: Session, transaction_id: int, document_path: str) -> BorrowTransaction:
        """Simpan path dokumen tertandatangan. Hanya untuk transaksi status Pending."""
        tx = self._require(lock_row(db, BorrowTransaction, transaction_id))

        if tx.status != BorrowStatus.PENDING:
            raise HTTPException(status_code=400, detail=f"Upload dokumen hanya bisa dilakukan saat status Menunggu. Status saat ini: {status_label(tx.status)}.")

        previous_path = tx.signed_document
        tx.signed_document = document_path
        db.commit()
        delete_upload(previous_path)
        db.refresh(tx)
        return tx

    def upload_signed_document(self, db: Session, transaction_id: int, document_path: str, current_user: User) -> BorrowTransactionResponse:
        """Upload dokumen yang sudah ditandatangani. Hanya untuk transaksi status Pending."""
        tx = self._set_signed_document(db, transaction_id, document_path)

        user_name = current_user.full_name
        user_id_val = current_user.id
        logger.info("Dokumen peminjaman %s diupload oleh %s", tx.transaction_number or transaction_id, user_name)
        self._log(db, tx.id, user_id_val,
                  f"{user_name} mengupload dokumen tertandatangan untuk peminjaman #{transaction_id}")

        return self._reload_detail(db, tx.id)

    def upload_signed_document_public(self, db: Session, transaction_id: int, document_path: str) -> BorrowTransactionResponse:
        """Upload dokumen tanda tangan — publik (tanpa login)."""
        tx = self._set_signed_document(db, transaction_id, document_path)

        self._log(db, tx.id, None,
                  f"Upload dokumen tertandatangan untuk peminjaman #{transaction_id} (public)")

        return self._reload_detail(db, tx.id)

    def get_signed_document_path(self, db: Session, transaction_id: int) -> str | None:
        """Ambil path dokumen tertandatangan."""
        return self._require(self.repo.get(db, transaction_id)).signed_document
