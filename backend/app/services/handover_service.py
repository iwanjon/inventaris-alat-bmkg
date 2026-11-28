"""HandoverService — logika bisnis transaksi pelimpahan ke UPT."""
from datetime import date, datetime

from fastapi import HTTPException
from sqlalchemy import func, or_
from sqlalchemy.orm import Session, selectinload

from app.core.constants import HandoverStatus, HistorySource, ItemStatus, ItemStatusId
from app.core.locking import lock_row
from app.core.logging_config import get_logger
from app.core.upload import delete_upload
from app.models.handover import Handover
from app.models.handover_item import HandoverItem
from app.models.inventory_component import InventoryComponent
from app.models.inventory_item import InventoryItem
from app.models.officer import Officer
from app.models.upt import Upt
from app.models.user import User
from app.schemas.handover import (
    HandoverCreate, HandoverItemResponse, HandoverListResponse, HandoverResponse,
)
from app.services.activity_log_service import ActivityLogService
from app.services.checks import reject_duplicate_items, require_reference
from app.services.item_status import (
    change_item_status, insert_rows, load_items_by_id, require_status_id,
)
from app.services.transaction_number_service import generate_transaction_number
from app.services.transaction_snapshot_service import TransactionSnapshotService, snapshot_officer_name

logger = get_logger()

NOT_FOUND = "Pelimpahan tidak ditemukan"


def _strip_or_none(value: str | None) -> str | None:
    return value.strip() if value else None


def _ensure_item_available(item: InventoryItem, available_id: int) -> None:
    if item.status_id != available_id:
        status_name = item.status.status_name if item.status else "N/A"
        raise HTTPException(
            status_code=409,
            detail=f"Item SN '{item.serial_number or '-'}' tidak tersedia untuk pelimpahan (status: {status_name})",
        )


def _apply_list_filters(query, *, search, status, start_date, end_date):
    """Filter yang sama untuk query data dan query hitung total."""
    if search:
        search_term = search.strip()
        query = query.outerjoin(Upt, Handover.upt_id == Upt.id).filter(or_(
            Handover.transaction_number.ilike(f"%{search_term}%"),
            Handover.upt_receiver.ilike(f"%{search_term}%"),
            Upt.name.ilike(f"%{search_term}%"),
        ))
    if status:
        query = query.filter(Handover.status == status)
    if start_date:
        query = query.filter(Handover.handover_date >= start_date)
    if end_date:
        query = query.filter(Handover.handover_date <= end_date)
    return query


class HandoverService:
    def __init__(self):
        self.log_svc = ActivityLogService()
        self.snapshot_svc = TransactionSnapshotService()

    # ── Helper respons ──

    def _build_items(self, h: Handover) -> list[HandoverItemResponse]:
        """Daftar barang dari data live."""
        items = []
        for hi in (h.items or []):
            item = hi.inventory_item
            comp = item.component if item else None
            items.append(HandoverItemResponse(
                id=hi.id,
                inventory_item_id=hi.inventory_item_id,
                serial_number=item.serial_number if item else None,
                component_name=comp.item_name if comp else "",
            ))
        return items

    def _resolve_items(self, h: Handover, snapshot_data: dict | None) -> list[HandoverItemResponse]:
        """Daftar barang dari snapshot arsip jika ada, selain itu dari data live."""
        if not (snapshot_data and snapshot_data.get("items")):
            return self._build_items(h)
        return [
            HandoverItemResponse(
                id=it.get("id") or 0,
                inventory_item_id=it.get("inventory_item_id") or 0,
                serial_number=it.get("serial_number"),
                component_name=it.get("component_name") or "",
            )
            for it in snapshot_data["items"]
        ]

    def _common_fields(self, h: Handover, snapshot_data: dict | None) -> dict:
        """Field yang sama pada respons daftar dan detail (snapshot diutamakan)."""
        snapshot = snapshot_data or {}
        return {
            "id": h.id,
            "transaction_number": h.transaction_number,
            "daily_sequence": h.daily_sequence,
            "upt_receiver": h.upt_receiver,
            "recipient_name": snapshot.get("recipient_name") or h.recipient_name,
            "recipient_nip": snapshot.get("recipient_nip") or h.recipient_nip,
            "handover_date": h.handover_date,
            "status": h.status,
            "items": self._resolve_items(h, snapshot_data),
            "officer_name": snapshot_officer_name(snapshot_data, h),
            "created_at": h.created_at,
        }

    def _to_list_item(self, h: Handover, snapshot_data: dict | None = None) -> HandoverListResponse:
        common = self._common_fields(h, snapshot_data)
        return HandoverListResponse(**common, items_count=len(common["items"]))

    def _to_detail(self, h: Handover, db: Session | None = None) -> HandoverResponse:
        """Respons detail. Tanpa `db`, snapshot arsip tidak dipakai (data live)."""
        snapshot_data = None
        if db:
            snap = self.snapshot_svc.get_snapshot(db, "handover", h.id)
            if snap and snap.get("snapshot_data"):
                snapshot_data = snap["snapshot_data"]

        return HandoverResponse(
            **self._common_fields(h, snapshot_data),
            upt_id=(snapshot_data or {}).get("upt_id") or h.upt_id,
            issued_by=h.issued_by,
            photo=h.photo,
            signed_document=h.signed_document,
            notes=h.notes,
            completed_at=h.completed_at,
        )

    # ── Helper umum ──

    def _get_or_404(self, db: Session, handover_id: int, *, lock: bool = False) -> Handover:
        """Ambil pelimpahan beserta barangnya (query tidak bertambah per barang).

        `lock=True` untuk operasi yang mengubah datanya.
        """
        if lock:
            lock_row(db, Handover, handover_id)
        h = (
            db.query(Handover)
            .options(
                selectinload(Handover.items)
                .selectinload(HandoverItem.inventory_item)
                .selectinload(InventoryItem.component)
            )
            .filter(Handover.id == handover_id)
            .first()
        )
        if not h:
            raise HTTPException(status_code=404, detail=NOT_FOUND)
        return h

    def _reload_detail(self, db: Session, handover_id: int) -> HandoverResponse:
        """Muat ulang setelah commit lalu bentuk respons detail (data live)."""
        return self._to_detail(self._get_or_404(db, handover_id))

    def _log(self, db: Session, handover_id: int, user_id: int | None, activity: str, **extra) -> None:
        self.log_svc.log(db, user_id=user_id, activity=activity,
                         reference_table="handovers", reference_id=handover_id, **extra)

    def _reserve_item(self, db: Session, item: InventoryItem, on_hold_id: int, user_id: int) -> None:
        """Tahan barang selama pelimpahan masih Draft."""
        change_item_status(db, item, on_hold_id, source=HistorySource.HANDOVER, user_id=user_id)

    def _release_item(self, db: Session, item, available_id: int, on_hold_id: int, user_id: int) -> None:
        """Kembalikan barang yang Ditahan menjadi Tersedia."""
        if item and item.status_id == on_hold_id:
            change_item_status(db, item, available_id, source=HistorySource.HANDOVER, user_id=user_id)

    # ── Create ──

    def create_handover(self, db: Session, data: HandoverCreate, current_user: User) -> HandoverResponse:
        require_reference(db, Officer, data.issued_by, "Petugas")
        require_reference(db, Upt, data.upt_id, "UPT")
        # Fetch all selected items in ONE query; dikunci agar tidak dipakai request lain.
        item_ids = [it.inventory_item_id for it in data.items]
        item_map = load_items_by_id(db, item_ids, lock=True)
        reject_duplicate_items(item_ids, item_map)

        # Validasi setiap item
        for it in data.items:
            item = item_map.get(it.inventory_item_id)
            if not item:
                raise HTTPException(status_code=404, detail=f"Item ID {it.inventory_item_id} tidak ditemukan")
            _ensure_item_available(item, ItemStatusId.AVAILABLE)

        h_number, h_seq = generate_transaction_number(db, "handover")
        h = Handover(
            transaction_number=h_number,
            daily_sequence=h_seq,
            upt_receiver=data.upt_receiver.strip(),
            upt_id=data.upt_id,
            recipient_name=_strip_or_none(data.recipient_name),
            recipient_nip=_strip_or_none(data.recipient_nip),
            issued_by=data.issued_by if data.issued_by else None,
            handover_date=data.handover_date,
            photo=_strip_or_none(data.photo),
            notes=_strip_or_none(data.notes),
            status=HandoverStatus.DRAFT,
        )
        db.add(h)
        db.flush()

        on_hold_id = require_status_id(db, ItemStatus.ON_HOLD)

        insert_rows(db, HandoverItem, [
            {"handover_id": h.id, "inventory_item_id": it.inventory_item_id} for it in data.items
        ])
        for it in data.items:
            # Set item ke status On Hold selama Draft
            item = item_map.get(it.inventory_item_id)
            if item:
                self._reserve_item(db, item, on_hold_id, current_user.id)

        db.commit()
        db.refresh(h)

        logger.info("Pelimpahan %s ke UPT '%s' dibuat (Draft) oleh %s", h.id, h.upt_receiver, current_user.full_name)

        self._log(db, h.id, current_user.id,
                  f"{current_user.full_name} membuat pelimpahan #{h.id} ke UPT '{h.upt_receiver}' (Draft)")

        return self._reload_detail(db, h.id)

    # ── Read ──

    def get_handovers(
        self, db: Session, *,
        page: int = 1, size: int = 10,
        search: str | None = None, status: str | None = None,
        start_date: date | None = None, end_date: date | None = None,
        order_dir: str = "desc",
    ):
        filters = {"search": search, "status": status, "start_date": start_date, "end_date": end_date}

        # Eager-load all relations touched by _to_list_item so the list stays at a
        # constant number of queries (no per-row follow-ups).
        query = db.query(Handover).options(
            selectinload(Handover.items)
                .selectinload(HandoverItem.inventory_item)
                .selectinload(InventoryItem.component),
            selectinload(Handover.officer),
        )
        query = _apply_list_filters(query, **filters)
        total = _apply_list_filters(db.query(func.count(Handover.id)), **filters).scalar() or 0

        skip = (page - 1) * size
        order_col = Handover.id.asc() if order_dir == "asc" else Handover.id.desc()
        handovers = query.order_by(order_col).offset(skip).limit(size).all()
        if not handovers:
            return [], total

        snap_map = self.snapshot_svc.get_snapshot_map(db, "handover", [h.id for h in handovers])
        return [self._to_list_item(h, snapshot_data=snap_map.get(h.id)) for h in handovers], total

    def get_handover_detail(self, db: Session, handover_id: int) -> HandoverResponse:
        h = self._get_or_404(db, handover_id)
        return self._to_detail(h, db)

    # ── Complete (Draft → Transferred) ──

    def complete_handover(self, db: Session, handover_id: int, current_user: User) -> HandoverResponse:
        h = self._get_or_404(db, handover_id, lock=True)
        if h.status != HandoverStatus.DRAFT:
            raise HTTPException(status_code=409, detail="Hanya pelimpahan dengan status Draft yang bisa dilimpahkan")

        if not h.signed_document:
            raise HTTPException(status_code=409, detail="Dokumen tertandatangan harus diunggah terlebih dahulu sebelum melimpahkan")

        transferred_id = require_status_id(db, ItemStatus.TRANSFERRED)
        require_status_id(db, ItemStatus.ON_HOLD)  # pastikan data master status lengkap

        # Kumpulkan component yang terpengaruh untuk update quantity
        affected_components: dict[int, int] = {}  # component_id → count

        # Ubah status setiap item jadi Transferred
        for hi in (h.items or []):
            item = hi.inventory_item
            cid = item.inventory_component_id
            affected_components[cid] = affected_components.get(cid, 0) + 1
            change_item_status(
                db, item, transferred_id,
                source=HistorySource.HANDOVER, handover_id=h.id, user_id=current_user.id,
                notes=f"Pelimpahan #{h.id} ke UPT {h.upt_receiver}",
            )

        # Kurangi total_quantity setiap komponen yang terdampak
        for cid, count in sorted(affected_components.items()):
            comp = lock_row(db, InventoryComponent, cid)
            if comp:
                comp.total_quantity = max(0, comp.total_quantity - count)

        h.status = HandoverStatus.TRANSFERRED
        h.completed_at = datetime.utcnow()
        self.snapshot_svc.create_handover_snapshot(db, h, archived_by=current_user.id)
        db.commit()
        db.refresh(h)

        logger.info("Pelimpahan %s ke UPT '%s' diselesaikan oleh %s", h.id, h.upt_receiver, current_user.full_name)

        self._log(db, h.id, current_user.id,
                  f"{current_user.full_name} menyelesaikan pelimpahan #{handover_id} ke UPT '{h.upt_receiver}'")

        return self._reload_detail(db, h.id)

    # ── Cancel (Draft → Dibatalkan) ──

    def cancel_handover(self, db: Session, handover_id: int, current_user: User) -> HandoverResponse:
        h = self._get_or_404(db, handover_id, lock=True)
        if h.status != HandoverStatus.DRAFT:
            raise HTTPException(status_code=409, detail="Hanya pelimpahan dengan status Draft yang bisa dibatalkan")

        available_id = require_status_id(db, ItemStatus.AVAILABLE)
        on_hold_id = require_status_id(db, ItemStatus.ON_HOLD)

        # Kembalikan item dari Ditahan ke Available
        for hi in (h.items or []):
            self._release_item(db, hi.inventory_item, available_id, on_hold_id, current_user.id)

        h.status = HandoverStatus.CANCELLED
        self.snapshot_svc.create_handover_snapshot(db, h, archived_by=current_user.id)
        db.commit()
        db.refresh(h)

        logger.info("Pelimpahan %s ke UPT '%s' dibatalkan oleh %s", h.id, h.upt_receiver, current_user.full_name)

        self._log(db, h.id, current_user.id,
                  f"{current_user.full_name} membatalkan pelimpahan #{handover_id} ke UPT '{h.upt_receiver}'")

        return self._reload_detail(db, h.id)

    # ── Dokumen ──

    def _set_signed_document(self, db: Session, handover_id: int, document_path: str) -> Handover:
        """Simpan path dokumen tertandatangan. Hanya saat status Draft."""
        h = self._get_or_404(db, handover_id, lock=True)

        if h.status != HandoverStatus.DRAFT:
            raise HTTPException(status_code=400, detail=f"Upload dokumen hanya bisa saat status Draft. Status saat ini: {h.status}")

        previous_path = h.signed_document
        h.signed_document = document_path
        db.commit()
        delete_upload(previous_path)
        db.refresh(h)
        return h

    def upload_signed_document(self, db: Session, handover_id: int, document_path: str, current_user: User) -> HandoverResponse:
        h = self._set_signed_document(db, handover_id, document_path)

        logger.info("Dokumen pelimpahan %s ke UPT '%s' diupload oleh %s", h.id, h.upt_receiver, current_user.full_name)

        self._log(db, h.id, current_user.id,
                  f"{current_user.full_name} mengupload dokumen untuk pelimpahan #{handover_id}",
                  reference_path=f"/handovers/{h.id}")

        return self._reload_detail(db, h.id)

    def upload_signed_document_public(self, db: Session, handover_id: int, document_path: str) -> HandoverResponse:
        """Upload dokumen tanpa login — untuk public upload."""
        h = self._set_signed_document(db, handover_id, document_path)

        self._log(db, h.id, None, f"Upload dokumen untuk pelimpahan #{handover_id} (public)")

        return self._reload_detail(db, h.id)

    # ── Update ──

    def _apply_metadata_changes(self, h: Handover, update_data: dict) -> None:
        """Terapkan perubahan selain daftar barang."""
        if update_data.get("upt_receiver") is not None:
            h.upt_receiver = update_data["upt_receiver"].strip()
        if "upt_id" in update_data:
            h.upt_id = update_data["upt_id"]
        if "issued_by" in update_data:
            h.issued_by = update_data["issued_by"] if update_data["issued_by"] else None
        if update_data.get("handover_date") is not None:
            h.handover_date = update_data["handover_date"]
        for field in ("recipient_name", "recipient_nip", "photo", "notes"):
            if field in update_data:
                setattr(h, field, _strip_or_none(update_data[field]))

    def _replace_items(self, db: Session, h: Handover, new_items: list[dict], current_user: User) -> None:
        """Ganti seluruh daftar barang pelimpahan Draft."""
        if not new_items:
            raise HTTPException(status_code=400, detail="Minimal 1 barang harus dipilih")

        available_id = require_status_id(db, ItemStatus.AVAILABLE)
        on_hold_id = require_status_id(db, ItemStatus.ON_HOLD)

        # Kembalikan item lama dari Ditahan → Available
        for hi in list(h.items or []):
            self._release_item(db, hi.inventory_item, available_id, on_hold_id, current_user.id)
            db.delete(hi)
        db.flush()

        # Tambah item baru → Ditahan
        item_ids = [it["inventory_item_id"] for it in new_items]
        item_map = load_items_by_id(db, item_ids, lock=True)
        reject_duplicate_items(item_ids, item_map)
        for it in new_items:
            item = item_map.get(it["inventory_item_id"])
            if not item:
                raise HTTPException(status_code=404, detail=f"Item ID {it['inventory_item_id']} tidak ditemukan")
            _ensure_item_available(item, available_id)
            self._reserve_item(db, item, on_hold_id, current_user.id)
        insert_rows(db, HandoverItem, [{"handover_id": h.id, "inventory_item_id": item_id} for item_id in item_ids])

    def update_handover(self, db: Session, handover_id: int, data, current_user: User) -> HandoverResponse:
        """Update pelimpahan. Hanya status Draft yang bisa diedit."""
        h = self._get_or_404(db, handover_id, lock=True)

        if h.status != HandoverStatus.DRAFT:
            raise HTTPException(
                status_code=409,
                detail=f"Pelimpahan dengan status '{h.status}' tidak bisa diedit. Hanya status Draft yang bisa diedit.",
            )

        update_data = data.model_dump(exclude_unset=True)
        require_reference(db, Officer, update_data.get("issued_by"), "Petugas")
        require_reference(db, Upt, update_data.get("upt_id"), "UPT")
        self._apply_metadata_changes(h, update_data)

        # Update daftar barang (Draft only)
        if update_data.get("items") is not None:
            self._replace_items(db, h, update_data["items"], current_user)

        db.commit()
        db.refresh(h)

        self._log(db, h.id, current_user.id,
                  f"{current_user.full_name} memperbarui pelimpahan #{handover_id}")

        return self._reload_detail(db, h.id)

    # ── Delete ──

    def delete_handover(self, db: Session, handover_id: int, current_user: User) -> dict:
        """Hapus pelimpahan. Hanya status Draft yang bisa dihapus.
        Untuk Draft: kembalikan item dari Ditahan ke Available."""
        h = self._get_or_404(db, handover_id, lock=True)

        if h.status != HandoverStatus.DRAFT:
            raise HTTPException(
                status_code=409,
                detail=f"Pelimpahan dengan status '{h.status}' tidak bisa dihapus. Hanya Draft yang bisa dihapus.",
            )

        hid = h.id
        upt = h.upt_receiver

        # Kembalikan item dari Ditahan ke Available
        available_id = require_status_id(db, ItemStatus.AVAILABLE)
        on_hold_id = require_status_id(db, ItemStatus.ON_HOLD)
        for hi in (h.items or []):
            self._release_item(db, hi.inventory_item, available_id, on_hold_id, current_user.id)

        document_path = h.signed_document

        db.delete(h)  # cascade: handover_items via relationship cascade="all, delete-orphan"
        db.commit()
        delete_upload(document_path)  # file baru dihapus setelah data benar-benar tersimpan

        logger.info("Pelimpahan %s ke UPT '%s' dihapus oleh %s", hid, upt, current_user.full_name)

        self._log(db, hid, current_user.id,
                  f"{current_user.full_name} menghapus pelimpahan #{hid} ke UPT '{upt}'")

        return {"status": "success", "message": f"Pelimpahan #{hid} berhasil dihapus"}
