"""InventoryService — logika bisnis untuk komponen inventaris."""
from datetime import datetime
from io import BytesIO

from fastapi import HTTPException, UploadFile
from pydantic import ValidationError
from sqlalchemy import func
from sqlalchemy.orm import Session, joinedload

from app.core.constants import HistorySource, ItemStatus, ItemStatusId
from app.core.locking import lock_row
from app.core.logging_config import get_logger
from app.core.status_labels import status_label
from app.models.borrow_detail_item import BorrowDetailItem
from app.models.handover_item import HandoverItem
from app.models.inventory_component import InventoryComponent
from app.models.inventory_item import InventoryItem
from app.models.inventory_status import InventoryStatus
from app.models.item_status_history import ItemStatusHistory
from app.models.maintenance_item import MaintenanceItem
from app.models.return_detail_item import ReturnDetailItem
from app.repositories.inventory_component_repository import InventoryComponentRepository
from app.schemas.inventory import (
    ComponentCreate, ComponentResponse, ComponentUpdate,
    ItemListResponse, ItemResponse, ItemUpdate,
)
from app.services.activity_log_service import ActivityLogService
from app.services.inventory_excel import (
    GUIDE_SHEET_NAME, ImportFileError, build_template, open_import_workbook, parse_unit_sheet,
)
from app.services.item_status import change_item_status, insert_rows, record_status_change, require_status_id
from app.services.serial_numbers import (
    NO_SERIAL, clean_serial, reject_duplicate_serials, require_no_serials,
    require_quantity_within_limit, require_serials,
)

logger = get_logger()

# Barang pada status ini sedang dipakai transaksi, sehingga unitnya tidak boleh dihapus
ACTIVE_STATUS_IDS = (ItemStatusId.BORROWED, ItemStatusId.MAINTENANCE, ItemStatusId.ON_HOLD)

# Urutan prioritas status unit (dihitung dari barangnya), dipakai untuk respons
# maupun status yang disimpan di database
STATUS_PRIORITY = (
    ItemStatus.AVAILABLE, ItemStatus.ON_HOLD, ItemStatus.BORROWED,
    ItemStatus.MAINTENANCE, ItemStatus.BROKEN,
)


def _status_name(record) -> str:
    return record.status.status_name if record.status else ""


def _insert_items(db: Session, component_id: int, serial_numbers: list[str | None]) -> None:
    """Tambah barang baru berstatus Tersedia dengan satu perintah INSERT."""
    insert_rows(db, InventoryItem, [
        {"inventory_component_id": component_id, "serial_number": serial, "status_id": ItemStatusId.AVAILABLE}
        for serial in serial_numbers
    ])


class InventoryService:
    def __init__(self):
        self.comp_repo = InventoryComponentRepository()
        self.log_svc = ActivityLogService()

    # ── Helper ──

    def _require_component(self, db: Session, component_id: int, *, lock: bool = False) -> InventoryComponent:
        comp = lock_row(db, InventoryComponent, component_id) if lock else self.comp_repo.get(db, component_id)
        if not comp:
            raise HTTPException(status_code=404, detail="Unit tidak ditemukan")
        return comp

    def _require_item(self, db: Session, item_id: int, *, lock: bool = False) -> InventoryItem:
        if lock:
            item = lock_row(db, InventoryItem, item_id)
        else:
            item = db.query(InventoryItem).filter(InventoryItem.id == item_id).first()
        if not item:
            raise HTTPException(status_code=404, detail="Item tidak ditemukan")
        return item

    def _log_component(self, db: Session, comp: InventoryComponent, user_id: int, activity: str) -> None:
        self.log_svc.log(db, user_id=user_id, activity=activity,
                         reference_table="inventory_components", reference_id=comp.id,
                         reference_path=f"/inventory/components/{comp.id}")

    # ── Component ──

    def _build_status_map(self, db: Session) -> dict[int, str]:
        """Load all inventory statuses once and return {id: status_name}."""
        statuses = db.query(InventoryStatus).all()
        return {s.id: s.status_name for s in statuses}

    def _build_component_stats(self, db: Session, component_ids: list[int]) -> dict[int, dict[str, int]]:
        """Aggregate per-status item counts for a list of components in ONE query.

        This replaces the old N+1 pattern (load all items + separate COUNT per
        component) so list/detail responses no longer touch inventory_items row by row.
        """
        if not component_ids:
            return {}
        status_map = self._build_status_map(db)
        rows = (
            db.query(
                InventoryItem.inventory_component_id,
                InventoryItem.status_id,
                func.count(InventoryItem.id),
            )
            .filter(InventoryItem.inventory_component_id.in_(component_ids))
            .group_by(InventoryItem.inventory_component_id, InventoryItem.status_id)
            .all()
        )
        stats: dict[int, dict[str, int]] = {}
        for component_id, status_id, count in rows:
            bucket = stats.setdefault(component_id, {})
            bucket[status_map.get(status_id, str(status_id))] = int(count)
        return stats

    @staticmethod
    def _derive_status_from_counts(counts: dict[str, int]) -> str:
        """Derive a component status from per-status item counts (priority order)."""
        return next(
            (name for name in STATUS_PRIORITY if counts.get(name, 0) > 0),
            ItemStatus.AVAILABLE,
        )

    def _to_item_response(self, item: InventoryItem) -> ItemResponse:
        return ItemResponse(
            id=item.id,
            inventory_component_id=item.inventory_component_id,
            serial_number=item.serial_number,
            status=_status_name(item),
            notes=item.notes,
        )

    def _build_component_response(
        self,
        comp: InventoryComponent,
        *,
        counts: dict[str, int] | None = None,
        items: list[InventoryItem] | None = None,
    ) -> ComponentResponse:
        """Build a ComponentResponse from a component plus optional aggregate counts."""
        counts = counts or {}
        status = self._derive_status_from_counts(counts) if counts else _status_name(comp)
        item_responses = [self._to_item_response(it) for it in (items or [])]
        return ComponentResponse(
            id=comp.id,
            item_name=comp.item_name,
            brand=comp.brand,
            model=comp.model,
            serial_number=comp.serial_number,
            has_serial_number=comp.has_serial_number,
            procurement_year=comp.procurement_year,
            procurement_month=comp.procurement_month,
            supplier=comp.supplier,
            total_quantity=comp.total_quantity,
            specifications=comp.specifications or "",
            photo_url=comp.photo_url,
            photo_path=comp.photo_path,
            division=comp.division or "",
            bmn_status=comp.bmn_status or "BMN Pusat",
            available_quantity=counts.get(ItemStatus.AVAILABLE, 0),
            status=status,
            status_counts=counts,
            notes=comp.notes,
            items=item_responses,
        )

    def _load_response(self, db: Session, comp: InventoryComponent) -> ComponentResponse:
        """Unit beserta jumlah barang per status, tanpa daftar barangnya.

        Daftar barang diambil lewat GET /inventory/components/{id}/items.
        """
        stats = self._build_component_stats(db, [comp.id])
        return self._build_component_response(comp, counts=stats.get(comp.id, {}))

    def get_components(
        self, db: Session, *, page: int = 1, size: int = 10,
        search: str | None = None,
        procurement_year: int | None = None, division: str | None = None,
    ):
        filters = {"search": search, "procurement_year": procurement_year, "division": division}
        comps = self.comp_repo.search_components(db, **filters, skip=(page - 1) * size, limit=size)
        total = self.comp_repo.count_filtered(db, **filters)
        stats = self._build_component_stats(db, [c.id for c in comps])
        return [self._build_component_response(c, counts=stats.get(c.id, {})) for c in comps], total

    def get_component(self, db: Session, component_id: int) -> ComponentResponse:
        comp = self._require_component(db, component_id)
        stats = self._build_component_stats(db, [comp.id])
        return self._build_component_response(comp, counts=stats.get(comp.id, {}))

    def create_component(self, db: Session, data: ComponentCreate, current_user=None) -> ComponentResponse:
        # Validasi nomor seri sebelum menyimpan apa pun
        if data.has_serial_number:
            serial_numbers = require_serials(data.serial_numbers, range(data.total_quantity), "barang")
            reject_duplicate_serials(serial_numbers, serial_numbers)
        else:
            require_no_serials(data.serial_numbers)
            require_quantity_within_limit(data.total_quantity)
            serial_numbers = [None] * data.total_quantity

        comp_data = data.model_dump()
        comp_data.pop("serial_numbers", None)
        comp_data["status_id"] = ItemStatusId.AVAILABLE
        comp = InventoryComponent(**comp_data)
        db.add(comp)
        db.flush()  # dapatkan comp.id; commit sekali bersama barangnya
        _insert_items(db, comp.id, serial_numbers)
        db.commit()
        db.refresh(comp)

        if current_user is not None:
            logger.info("Unit inventaris '%s' ditambahkan oleh %s", comp.item_name, current_user.full_name)
            self._log_component(db, comp, current_user.id,
                                f"{current_user.full_name} menambah unit inventaris '{comp.item_name}'")

        return self._load_response(db, comp)

    def _find_removable_items(self, db: Session, comp: InventoryComponent, diff: int) -> list[InventoryItem]:
        """Barang Available yang akan dihapus saat quantity berkurang; error jika kurang."""
        items_to_delete = (
            db.query(InventoryItem)
            .filter(
                InventoryItem.inventory_component_id == comp.id,
                InventoryItem.status_id == ItemStatusId.AVAILABLE,
            )
            .order_by(InventoryItem.id.desc())
            .limit(diff)
            .populate_existing()
            .with_for_update()
            .all()
        )
        if len(items_to_delete) < diff:
            raise HTTPException(
                status_code=400,
                detail=f"Tidak bisa mengurangi quantity karena hanya {len(items_to_delete)} barang tersedia (sisanya sedang dipinjam/diperbaiki)"
            )
        return items_to_delete

    def _items_with_history(self, db: Session, item_ids: list[int]) -> set[int]:
        """Barang yang pernah tercatat di transaksi atau riwayat status (satu query per tabel)."""
        found: set[int] = set()
        for model in (ItemStatusHistory, BorrowDetailItem, ReturnDetailItem, HandoverItem, MaintenanceItem):
            rows = db.query(model.inventory_item_id).filter(model.inventory_item_id.in_(item_ids)).distinct()
            found.update(row[0] for row in rows.all())
        return found

    def _remove_items(self, db: Session, items: list[InventoryItem], current_user) -> None:
        """Buang barang saat quantity dikurangi.

        Barang tanpa riwayat dihapus permanen (mis. salah ketik jumlah). Barang yang
        punya riwayat hanya ditandai Dihapuskan agar riwayatnya tetap utuh.
        """
        if not items:
            return
        with_history = self._items_with_history(db, [item.id for item in items])
        unused = [item for item in items if item.id not in with_history]
        if unused:
            db.query(InventoryItem).filter(InventoryItem.id.in_([item.id for item in unused])).delete(
                synchronize_session=False
            )
            for item in unused:
                db.expunge(item)
        if not with_history:
            return
        deleted_id = require_status_id(db, ItemStatus.DELETED)
        for item in items:
            if item.id in with_history:
                item.deleted_at = datetime.utcnow()
                change_item_status(
                    db, item, deleted_id, source=HistorySource.DELETE,
                    user_id=current_user.id if current_user else None,
                )

    def _plan_serial_changes(
        self, db: Session, comp: InventoryComponent, *,
        uses_serial: bool, item_updates: list[dict], new_serials: list | None, added_count: int,
    ) -> tuple[list[tuple[InventoryItem, str | None]], list[str | None]]:
        """Periksa semua perubahan nomor seri sebelum ada yang disimpan.

        Return (barang yang nomor serinya diubah, nomor seri untuk barang baru).
        `new_serials` memakai index posisi barang, seperti yang dikirim form.
        """
        items = {
            item.id: item for item in
            db.query(InventoryItem).filter(InventoryItem.inventory_component_id == comp.id).all()
        }
        # Barang yang masih ada di unit (bukan dihapuskan atau dilimpahkan)
        active = [
            item for item in items.values()
            if item.deleted_at is None and item.status_id != ItemStatusId.TRANSFERRED
        ]
        requested = {u["id"]: u["serial_number"] for u in item_updates if u["id"] in items}

        if not uses_serial:
            require_no_serials([*requested.values(), *((new_serials or []) if added_count else [])])
            if comp.has_serial_number:
                filled = sum(1 for item in active if clean_serial(item.serial_number))
                if filled:
                    raise HTTPException(
                        status_code=409,
                        detail=f"Tidak bisa diubah menjadi tanpa nomor seri: {filled} barang sudah punya nomor seri",
                    )
            require_quantity_within_limit(added_count)
            cleared = [(item, None) for item in active if item.serial_number is not None]
            return cleared, [None] * added_count

        first_new = comp.total_quantity
        added = require_serials(new_serials, range(first_new, first_new + added_count), "barang baru")
        final = {item_id: clean_serial(item.serial_number) for item_id, item in items.items()}
        changes = []
        for item_id, raw in requested.items():
            serial = clean_serial(raw)
            if serial == final[item_id]:
                continue  # tidak berubah, termasuk data lama yang belum diisi
            if serial is None:
                raise HTTPException(status_code=400, detail="Nomor seri barang tidak boleh dikosongkan")
            final[item_id] = serial
            changes.append((items[item_id], serial))

        if not comp.has_serial_number:
            missing = sum(1 for item in active if final[item.id] is None)
            if missing:
                raise HTTPException(
                    status_code=400,
                    detail=f"Isi nomor seri semua barang sebelum memakai nomor seri ({missing} barang belum diisi)",
                )
        reject_duplicate_serials([serial for _, serial in changes] + added, [*final.values(), *added])
        return changes, added

    def update_component(
        self, db: Session, component_id: int, data: ComponentUpdate, current_user=None,
    ) -> ComponentResponse:
        comp = self._require_component(db, component_id, lock=True)

        old_quantity = comp.total_quantity
        new_quantity = data.total_quantity if data.total_quantity is not None else old_quantity

        # Update komponen (exclude serial_numbers dari data mentah, urus manual)
        update_data = data.model_dump(exclude_unset=True)
        serial_nums = update_data.pop("serial_numbers", None) or []
        item_updates = update_data.pop("items", None) or []

        # Validasi perubahan quantity dan nomor seri SEBELUM mengubah apa pun
        removed_items = []
        if new_quantity < old_quantity:
            removed_items = self._find_removable_items(db, comp, old_quantity - new_quantity)
        uses_serial = update_data.get("has_serial_number", comp.has_serial_number)
        # SN untuk barang baru ada pada index old_quantity ke atas
        serial_changes, added_serials = self._plan_serial_changes(
            db, comp, uses_serial=uses_serial, item_updates=item_updates,
            new_serials=serial_nums, added_count=max(0, new_quantity - old_quantity),
        )

        for field, value in update_data.items():
            setattr(comp, field, value)

        # Update serial number of existing items (by id) — used in edit mode
        for item, serial in serial_changes:
            item.serial_number = serial

        # ── Sinkronisasi inventory_items ──
        _insert_items(db, comp.id, added_serials)
        self._remove_items(db, removed_items, current_user)
        # Status tersimpan ikut diperbarui jika jumlah barang berubah
        if added_serials or removed_items:
            self.recompute_component_status(db, comp.id, commit=False)

        db.commit()
        db.refresh(comp)

        if current_user is not None:
            self._log_component(db, comp, current_user.id,
                                f"{current_user.full_name} memperbarui unit inventaris '{comp.item_name}'")

        return self._load_response(db, comp)

    def _serials_for_new_items(self, db: Session, component_id: int, serial_numbers: list[str]) -> list[str]:
        """Nomor seri barang baru: minimal satu, tanpa "-", dan belum dipakai di unit ini."""
        # Normalize: trim and drop empty entries
        cleaned = [s.strip() for s in (serial_numbers or []) if s and s.strip()]
        if not cleaned:
            raise HTTPException(status_code=400, detail="Minimal 1 nomor seri harus diisi")
        if NO_SERIAL in cleaned:
            raise HTTPException(status_code=400, detail="Unit ini memakai nomor seri; '-' tidak bisa dipakai")

        # Validate duplicates within the submitted input
        seen: set[str] = set()
        for sn in cleaned:
            if sn in seen:
                raise HTTPException(status_code=400, detail=f"Nomor seri duplikat dalam input: {sn}")
            seen.add(sn)

        # Validate against existing serial numbers of this component
        existing = {
            row[0]
            for row in db.query(InventoryItem.serial_number)
            .filter(InventoryItem.inventory_component_id == component_id)
            .all()
            if row[0]
        }
        conflicts = [sn for sn in cleaned if sn in existing]
        if conflicts:
            raise HTTPException(
                status_code=409,
                detail=f"Nomor seri sudah ada pada unit ini: {', '.join(conflicts)}",
            )
        return cleaned

    def add_items(
        self, db: Session, component_id: int, serial_numbers: list[str], current_user=None,
        *, quantity: int | None = None,
    ) -> ComponentResponse:
        """Tambah barang fisik ke unit: per nomor seri, atau per jumlah untuk unit tanpa nomor seri."""
        comp = self._require_component(db, component_id, lock=True)
        if comp.deleted_at is not None:
            raise HTTPException(status_code=400, detail="Unit sudah dihapus dan tidak bisa ditambah barang")

        if comp.has_serial_number:
            new_serials = self._serials_for_new_items(db, component_id, serial_numbers)
        else:
            require_no_serials(serial_numbers)
            if quantity is None:
                raise HTTPException(status_code=400, detail="Jumlah barang wajib diisi")
            new_serials = [None] * quantity

        _insert_items(db, component_id, new_serials)

        # Keep total_quantity in sync with the added items
        comp.total_quantity = (comp.total_quantity or 0) + len(new_serials)
        self.recompute_component_status(db, component_id, commit=False)

        db.commit()
        db.refresh(comp)

        if current_user is not None:
            logger.info("Menambahkan %d barang ke unit '%s' oleh %s", len(new_serials), comp.item_name, current_user.full_name)
            self._log_component(db, comp, current_user.id,
                                f"{current_user.full_name} menambah {len(new_serials)} barang ke unit '{comp.item_name}'")

        return self._load_response(db, comp)

    def delete_component(self, db: Session, component_id: int, current_user=None) -> dict:
        comp = self._require_component(db, component_id, lock=True)
        # Kunci barangnya agar tidak dipinjam saat unit sedang dihapus
        db.query(InventoryItem.id).filter(
            InventoryItem.inventory_component_id == component_id,
        ).with_for_update().all()

        active_count = (
            db.query(InventoryItem)
            .filter(
                InventoryItem.inventory_component_id == component_id,
                InventoryItem.status_id.in_(ACTIVE_STATUS_IDS),
                InventoryItem.deleted_at.is_(None),
            )
            .count()
        )
        if active_count > 0:
            raise HTTPException(
                status_code=409,
                detail="Unit tidak bisa dihapus karena masih ada barang yang dipinjam, ditahan, atau sedang diperbaiki",
            )

        # Soft delete unit + semua barangnya (riwayat transaksi selesai tetap aman via snapshot)
        comp.deleted_at = datetime.utcnow()
        items = (
            db.query(InventoryItem)
            .filter(
                InventoryItem.inventory_component_id == component_id,
                InventoryItem.deleted_at.is_(None),
            )
            .all()
        )
        for item in items:
            item.deleted_at = datetime.utcnow()

        db.commit()
        logger.info("Unit inventaris '%s' dihapus (soft delete)", comp.item_name)
        if current_user is not None:
            self.log_svc.log(db, user_id=current_user.id,
                             activity=f"{current_user.full_name} menghapus unit inventaris '{comp.item_name}'",
                             reference_table="inventory_components", reference_id=comp.id,
                             reference_path="/inventory/components")
        return {"status": "success", "message": f"Unit '{comp.item_name}' berhasil dihapus"}

    # ── Item (per barang fisik) ──

    def _apply_item_filters(self, query, *, search, status_id, component_id, include_deleted):
        """Filter yang sama untuk query data dan query hitung total."""
        # Exclude soft-deleted & Transferred items unless admin
        if not include_deleted:
            query = query.filter(InventoryItem.deleted_at.is_(None))
            query = query.filter(InventoryItem.status_id != ItemStatusId.TRANSFERRED)
        if search:
            query = query.filter(InventoryItem.serial_number.ilike(f"%{search}%"))
        if status_id is not None:
            query = query.filter(InventoryItem.status_id == status_id)
        if component_id is not None:
            query = query.filter(InventoryItem.inventory_component_id == component_id)
        return query

    def get_all_items(
        self, db: Session, *,
        page: int = 1, size: int = 10,
        search: str | None = None,
        status_id: int | None = None,
        component_id: int | None = None,
        include_deleted: bool = False,
    ) -> tuple[list[ItemListResponse], int]:
        """Daftar semua barang individual lintas unit dengan filter.
        Jika include_deleted=False, sembunyikan barang Deleted (soft-deleted)."""
        filters = {
            "search": search, "status_id": status_id,
            "component_id": component_id, "include_deleted": include_deleted,
        }
        query = self._apply_item_filters(
            db.query(
                InventoryItem, InventoryComponent.item_name, InventoryComponent.brand,
                InventoryComponent.division, InventoryComponent.has_serial_number,
            )
            .join(InventoryComponent, InventoryItem.inventory_component_id == InventoryComponent.id),
            **filters,
        )
        total = self._apply_item_filters(db.query(func.count(InventoryItem.id)), **filters).scalar() or 0

        skip = (page - 1) * size
        # Tentukan dulu ID halaman ini (cukup membaca indeks), baru ambil isinya. Pada
        # halaman jauh ini menghindari membaca seluruh kolom baris yang dilewati.
        ids = self._apply_item_filters(db.query(InventoryItem.id), **filters)
        page_ids = [row[0] for row in ids.order_by(InventoryItem.id.desc()).offset(skip).limit(size).all()]
        rows = query.filter(InventoryItem.id.in_(page_ids)).order_by(InventoryItem.id.desc()).all() if page_ids else []

        items = [
            ItemListResponse(
                id=item.id,
                inventory_component_id=item.inventory_component_id,
                serial_number=item.serial_number,
                status=_status_name(item),
                component_name=item_name,
                brand=brand,
                division=division or "",
                has_serial_number=uses_serial,
                notes=item.notes,
            )
            for item, item_name, brand, division, uses_serial in rows
        ]
        return items, total

    def get_component_items(self, db: Session, component_id: int, include_deleted: bool = False, status: str | None = None) -> list[ItemResponse]:
        self._require_component(db, component_id)
        query = db.query(InventoryItem).filter(
            InventoryItem.inventory_component_id == component_id,
        )
        if not include_deleted:
            query = query.filter(InventoryItem.deleted_at.is_(None))
            query = query.filter(InventoryItem.status_id != ItemStatusId.TRANSFERRED)
        if status:
            query = query.join(InventoryStatus, InventoryItem.status_id == InventoryStatus.id).filter(
                InventoryStatus.status_name == status
            )
        return [self._to_item_response(it) for it in query.all()]

    # ── Item status history ──

    SOURCE_LABELS = {
        "RETURN": "Pengembalian",
        "ADMIN_TOGGLE": "Admin (Manual)",
        "MAINTENANCE": "Pemeliharaan",
        "DELETE": "Penghapusan",
        "BORROW": "Peminjaman",
        "HANDOVER": "Pelimpahan",
    }

    def _to_history_entry(self, h: ItemStatusHistory) -> dict:
        return {
            "id": h.id,
            "from_status": h.from_status.status_name if h.from_status else "-",
            "to_status": h.to_status.status_name if h.to_status else "-",
            "source": h.source,
            "source_label": self.SOURCE_LABELS.get(h.source, h.source),
            "notes": h.notes,
            "created_at": h.created_at.isoformat() if h.created_at else None,
            "return_id": h.return_id,
            "return_transaction_number": h.return_record.transaction_number if h.return_record else None,
            "borrow_transaction_id": h.borrow_transaction_id,
            "borrow_transaction_number": h.borrow_transaction.transaction_number if h.borrow_transaction else None,
            "maintenance_id": h.maintenance_id,
            "handover_id": h.handover_id,
            "user_name": h.user.full_name if h.user else None,
        }

    def get_item_history(
        self, db: Session, item_id: int, *, page: int = 1, size: int = 50
    ) -> tuple[list[dict], int]:
        """Return paginated status history for a physical item.

        Uses explicit eager loading so all related statuses/transactions/user are
        fetched in a single query instead of triggering one extra query per row.
        """
        self._require_item(db, item_id)

        total = db.query(ItemStatusHistory).filter(
            ItemStatusHistory.inventory_item_id == item_id
        ).count()
        history = (
            db.query(ItemStatusHistory)
            .options(
                joinedload(ItemStatusHistory.from_status),
                joinedload(ItemStatusHistory.to_status),
                joinedload(ItemStatusHistory.return_record),
                joinedload(ItemStatusHistory.borrow_transaction),
                joinedload(ItemStatusHistory.user),
            )
            .filter(ItemStatusHistory.inventory_item_id == item_id)
            .order_by(ItemStatusHistory.created_at.desc(), ItemStatusHistory.id.desc())
            .offset((page - 1) * size)
            .limit(size)
            .all()
        )
        return [self._to_history_entry(h) for h in history], total

    def _validate_manual_status(self, db: Session, item: InventoryItem, status_id: int) -> None:
        """Admin hanya boleh mengganti status antara Available dan Broken."""
        status = db.query(InventoryStatus).filter(InventoryStatus.id == status_id).first()
        if not status:
            raise HTTPException(status_code=400, detail="Status tidak valid")
        if status.status_name not in (ItemStatus.AVAILABLE, ItemStatus.BROKEN):
            raise HTTPException(
                status_code=400,
                detail=f"Status '{status.status_name}' tidak diizinkan. Hanya Tersedia (Available) atau Rusak (Broken) yang bisa diatur manual.",
            )
        # Cegah mengubah item yang sedang Borrowed/Maintenance ke Available/Broken
        current_status = _status_name(item)
        if current_status in (ItemStatus.BORROWED, ItemStatus.MAINTENANCE):
            raise HTTPException(
                status_code=409,
                detail=f"Item berstatus '{current_status}'. Ubah status hanya bisa untuk item Tersedia atau Rusak.",
            )

    def _set_item_serial(self, db: Session, item: InventoryItem, raw: str) -> None:
        """Ganti nomor seri satu barang sesuai aturan unitnya."""
        if not item.component.has_serial_number:
            require_no_serials([raw])
            item.serial_number = None
            return
        serial = clean_serial(raw)
        if serial == clean_serial(item.serial_number):
            return
        if serial is None:
            raise HTTPException(status_code=400, detail="Nomor seri barang tidak boleh dikosongkan")
        others = db.query(InventoryItem.serial_number).filter(
            InventoryItem.inventory_component_id == item.inventory_component_id,
            InventoryItem.id != item.id,
        )
        reject_duplicate_serials([serial], [serial, *(row[0] for row in others.all())])
        item.serial_number = serial

    def update_item(self, db: Session, item_id: int, data: ItemUpdate, current_user=None) -> ItemResponse:
        item = self._require_item(db, item_id, lock=True)
        if data.serial_number is not None:
            self._set_item_serial(db, item, data.serial_number)
        if data.status_id is not None:
            old_status_id = item.status_id  # simpan sebelum diubah
            self._validate_manual_status(db, item, data.status_id)
            item.status_id = data.status_id
        db.commit()
        db.refresh(item)
        # Recompute status komponen jika status item berubah
        if data.status_id is not None:
            record_status_change(
                db, item_id=item.id, component_id=item.inventory_component_id,
                from_status_id=old_status_id, to_status_id=data.status_id,
                source=HistorySource.ADMIN_TOGGLE,
                user_id=current_user.id if current_user else None,
            )
            self.recompute_component_status(db, item.inventory_component_id)

        if current_user is not None:
            comp = item.component
            activity = (
                f"{current_user.full_name} memperbarui barang SN '{item.serial_number or f'#{item.id}'}' "
                f"pada unit '{comp.item_name}'"
            )
            if data.status_id is not None:
                activity += f" (status: {status_label(_status_name(item))})"
            self._log_component(db, comp, current_user.id, activity)

        return self._to_item_response(item)

    def delete_item(self, db: Session, item_id: int, current_user=None) -> dict:
        """Soft delete item — ubah status jadi Deleted. Hanya item Available/Broken yang bisa dihapus."""
        item = self._require_item(db, item_id, lock=True)

        status_name = _status_name(item)
        if status_name not in (ItemStatus.AVAILABLE, ItemStatus.BROKEN):
            raise HTTPException(
                status_code=409,
                detail=f"Item tidak bisa dihapus karena status '{status_name}'. Hanya item Tersedia dan Rusak yang bisa dihapus.",
            )

        cid = item.inventory_component_id
        comp = self._require_component(db, cid, lock=True)

        # Kurangi total_quantity
        comp.total_quantity = max(0, comp.total_quantity - 1)

        # Cari status Deleted
        deleted_status = db.query(InventoryStatus).filter(
            InventoryStatus.status_name == ItemStatus.DELETED
        ).first()
        if not deleted_status:
            raise HTTPException(status_code=500, detail="Status 'Deleted' tidak ditemukan. Jalankan seed/migrasi terlebih dahulu.")

        old_status_id = item.status_id
        sn = item.serial_number or f"#{item.id}"

        # Soft delete: ubah status + set deleted_at
        item.status_id = deleted_status.id
        item.deleted_at = datetime.utcnow()

        record_status_change(
            db, item_id=item.id, component_id=cid,
            from_status_id=old_status_id, to_status_id=deleted_status.id,
            source=HistorySource.DELETE,
            user_id=current_user.id if current_user else None,
        )

        # Recompute status komponen (skip item Deleted)
        self.recompute_component_status(db, cid, commit=False)

        db.commit()
        if current_user is not None:
            self._log_component(db, comp, current_user.id,
                                f"{current_user.full_name} menghapus barang SN '{sn}' dari unit '{comp.item_name}'")
        return {"status": "success", "message": f"Item {sn} berhasil dihapuskan"}

    def update_item_status(self, db: Session, item_id: int, status_name: str) -> None:
        item = db.query(InventoryItem).filter(InventoryItem.id == item_id).first()
        if not item:
            return
        st = db.query(InventoryStatus).filter(InventoryStatus.status_name == status_name).first()
        if st:
            item.status_id = st.id

    def recompute_component_status(self, db: Session, component_id: int, *, commit: bool = True) -> None:
        """Simpan status unit berdasarkan status barangnya."""
        db.flush()  # perubahan status barang yang belum tersimpan ikut dihitung
        comp = self.comp_repo.get(db, component_id)
        if not comp:
            return
        status_ids = {
            row[0] for row in db.query(InventoryItem.status_id)
            .filter(InventoryItem.inventory_component_id == component_id)
            .all()
        }
        if not status_ids:
            return

        statuses = db.query(InventoryStatus).all()
        status_map = {s.status_name: s.id for s in statuses}

        item_status_names = {
            s.status_name for s in statuses
            if s.id in status_ids and s.status_name != ItemStatus.DELETED
        }
        # Tidak ada status yang dikenal (mis. semua Transferred) → komponen jadi Broken
        new_status = next(
            (name for name in STATUS_PRIORITY if name in item_status_names),
            ItemStatus.BROKEN,
        )
        comp.status_id = status_map.get(new_status, comp.status_id)

        if commit:
            db.commit()

    # ── Template & import Excel ──

    def generate_template(self) -> BytesIO:
        """Template .xlsx untuk import unit (lihat inventory_excel)."""
        return build_template()

    def import_from_excel(self, db: Session, file: UploadFile, current_user=None) -> dict:
        """Import komponen dari file .xlsx. Setiap sheet = 1 komponen (lihat inventory_excel)."""
        if not file.filename.endswith(('.xlsx', '.xlsm')):
            raise HTTPException(status_code=400, detail="File harus berformat .xlsx atau .xlsm")

        try:
            wb = open_import_workbook(file.file)
        except ImportFileError as error:
            logger.warning("File impor '%s' ditolak: %s (%r)", file.filename, error, error.__cause__)
            raise HTTPException(status_code=400, detail=str(error))

        created = 0
        total_sheets = 0
        errors = []
        all_sns_seen: set[str] = set()  # deteksi duplikat SN antar sheet

        for sheet_name in wb.sheetnames:
            if sheet_name.lower() == GUIDE_SHEET_NAME:
                continue

            total_sheets += 1
            component_fields, error = parse_unit_sheet(wb[sheet_name], sheet_name, all_sns_seen)
            if error:
                errors.append(error)
                continue

            try:
                self.create_component(db, ComponentCreate(**component_fields))
                created += 1
            except HTTPException as he:
                db.rollback()
                errors.append(f"Sheet '{sheet_name}': Gagal membuat unit: {he.detail}")
            except ValidationError as e:
                db.rollback()
                problems = ", ".join(f"{item['loc'][-1]}: {item['msg']}" for item in e.errors())
                errors.append(f"Sheet '{sheet_name}': Data tidak valid ({problems})")
            except Exception:
                db.rollback()
                logger.exception("Gagal membuat unit dari sheet '%s'", sheet_name)
                errors.append(f"Sheet '{sheet_name}': Gagal membuat unit karena kesalahan pada server")

        wb.close()

        if created == 0 and not errors:
            errors.append(
                "Tidak ada data unit yang valid untuk diimpor. "
                "Pastikan sheet (selain Petunjuk) berisi data sesuai format template."
            )

        user_name = current_user.full_name if current_user else "Publik"
        logger.info(
            "Import Excel: %d unit berhasil diimport dari %d sheet oleh %s (file: %s, error: %d)",
            created, total_sheets, user_name, file.filename, len(errors),
        )

        if current_user is not None:
            self.log_svc.log(
                db, user_id=current_user.id,
                activity=f"{user_name} mengimpor {created} unit dari file Excel '{file.filename}'",
                reference_table="inventory_components",
                reference_id=None,
                reference_path="/inventory/components",
            )

        return {
            "status": "success",
            "message": f"Berhasil import {created} unit dari {total_sheets} sheet",
            "created": created,
            "total_sheets": total_sheets,
            "errors": errors,
        }
