"""MaintenanceService — logika bisnis riwayat pemeliharaan. (UR-08, FR-26)"""
from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.core.constants import HistorySource, ItemStatus, ItemStatusId, MaintenanceStatus
from app.core.locking import lock_row
from app.core.logging_config import get_logger
from app.core.status_labels import status_label
from app.models.inventory_component import InventoryComponent
from app.models.inventory_item import InventoryItem
from app.models.inventory_status import InventoryStatus
from app.models.maintenance import Maintenance
from app.models.maintenance_item import MaintenanceItem
from app.models.officer import Officer
from app.models.user import User
from app.repositories.maintenance_repository import MaintenanceRepository
from app.schemas.maintenance import (
    ComponentBrief,
    MaintenanceCreate,
    MaintenanceItemResponse,
    MaintenanceOfficerBrief,
    MaintenanceResponse,
    MaintenanceUpdate,
)
from app.services.activity_log_service import ActivityLogService
from app.services.checks import require_reference
from app.services.inventory_service import InventoryService
from app.services.item_status import change_item_status, find_status_id, insert_rows, load_items_by_id
from app.services.transaction_number_service import generate_transaction_number
from app.services.transaction_snapshot_service import TransactionSnapshotService

logger = get_logger()

NOT_FOUND = "Data pemeliharaan tidak ditemukan"

# Status yang boleh dimasukkan ke pemeliharaan (hanya barang di gudang)
ALLOWED_PREVIOUS_STATUSES = ["Available", "Broken"]


# Pemeliharaan baru tidak boleh langsung Dibatalkan: barangnya akan tertahan di Perbaikan
CREATE_STATUSES = (MaintenanceStatus.IN_PROGRESS, MaintenanceStatus.COMPLETED)
UPDATE_STATUSES = (*CREATE_STATUSES, MaintenanceStatus.CANCELLED)


def _require_status(status: str | None, allowed: tuple[str, ...]) -> None:
    if status not in allowed:
        choices = ", ".join(f"{status_label(s)} ({s})" for s in allowed)
        raise HTTPException(status_code=422, detail=f"Status pemeliharaan tidak valid. Pilihan: {choices}")


def _component_from_snapshot(c_data: dict | None) -> ComponentBrief | None:
    if not c_data:
        return None
    return ComponentBrief(
        id=c_data.get("id") or 0,
        item_name=c_data.get("item_name") or "",
        serial_number=c_data.get("serial_number"),
        status=c_data.get("status") or "",
    )


def _officer_from_snapshot(o_data: dict | None) -> MaintenanceOfficerBrief | None:
    if not o_data:
        return None
    return MaintenanceOfficerBrief(
        id=o_data.get("id") or 0,
        officer_name=o_data.get("officer_name") or o_data.get("name") or "",
    )


def _items_from_snapshot(items: list[dict]) -> list[MaintenanceItemResponse]:
    return [
        MaintenanceItemResponse(
            id=it.get("id") or 0,
            inventory_item_id=it.get("inventory_item_id") or 0,
            serial_number=it.get("serial_number"),
            previous_status=it.get("previous_status") or "",
        )
        for it in items
    ]


class MaintenanceService:
    def __init__(self):
        self.repo = MaintenanceRepository()
        self.log_svc = ActivityLogService()
        self.snapshot_svc = TransactionSnapshotService()

    # ── Helper ──

    def _find_status_id(self, db: Session, name: str) -> int:
        """ID status berdasarkan nama; jatuh ke Available jika tidak ditemukan."""
        status_id = find_status_id(db, name)
        return status_id if status_id is not None else ItemStatusId.AVAILABLE

    def _find_status_name(self, db: Session, status_id: int) -> str:
        if not status_id:
            return ""
        s = db.query(InventoryStatus).filter(InventoryStatus.id == status_id).first()
        return s.status_name if s else ""

    def _find_status_name_for_mi(self, mi: MaintenanceItem) -> str:
        """Ambil nama status sebelumnya dari MaintenanceItem."""
        if mi.previous_status:
            return mi.previous_status.status_name
        return ""

    def _build_items(self, m: Maintenance) -> list[MaintenanceItemResponse]:
        """Daftar barang dari data live."""
        responses = []
        for mi in (m.maintenance_items or []):
            item = mi.inventory_item
            responses.append(MaintenanceItemResponse(
                id=mi.id,
                inventory_item_id=mi.inventory_item_id,
                serial_number=item.serial_number if item else None,
                previous_status=self._find_status_name_for_mi(mi),
            ))
        return responses

    def _to_response(self, m: Maintenance, snapshot_data: dict | None = None) -> MaintenanceResponse:
        """Respons pemeliharaan; snapshot arsip diutamakan jika ada."""
        comp = m.inventory_component
        if snapshot_data:
            comp_obj = _component_from_snapshot(snapshot_data.get("component"))
            officer_obj = _officer_from_snapshot(snapshot_data.get("officer"))
            if snapshot_data.get("items"):
                item_responses = _items_from_snapshot(snapshot_data["items"])
            else:
                item_responses = self._build_items(m)
        else:
            item_responses = self._build_items(m)

            comp_obj = ComponentBrief(
                id=comp.id, item_name=comp.item_name,
                serial_number=", ".join(
                    [r.serial_number for r in item_responses if r.serial_number]
                ) or None,
                status=comp.status.status_name if comp.status else "",
            ) if comp else None

            officer_obj = MaintenanceOfficerBrief(
                id=m.officer.id, officer_name=m.officer.officer_name,
            ) if m.officer else None

        return MaintenanceResponse(
            id=m.id,
            transaction_number=m.transaction_number,
            daily_sequence=m.daily_sequence,
            component=comp_obj,
            officer=officer_obj,
            start_date=m.start_date,
            end_date=m.end_date,
            description=m.description,
            status=m.status,
            component_status=comp.status.status_name if comp and comp.status else None,
            items=item_responses,
        )

    def _log(self, db: Session, m: Maintenance, user: User, activity: str) -> None:
        self.log_svc.log(db, user_id=user.id, activity=activity,
                         reference_table="maintenance", reference_id=m.id,
                         reference_path="/maintenance")

    # ── Read ──

    def get_maintenances(self, db: Session, *, page=1, size=10, component_id=None, status=None, start_date=None, end_date=None, search=None, order_dir="desc"):
        filters = {
            "component_id": component_id, "status": status,
            "start_date": start_date, "end_date": end_date, "search": search,
        }
        items = self.repo.get_filtered(db, **filters, skip=(page - 1) * size, limit=size, order_dir=order_dir)
        total = self.repo.count_filtered(db, **filters)
        if not items:
            return [], total

        snap_map = self.snapshot_svc.get_snapshot_map(db, "maintenance", [m.id for m in items])
        return [self._to_response(m, snapshot_data=snap_map.get(m.id)) for m in items], total

    def get_maintenance_detail(self, db: Session, maint_id: int) -> MaintenanceResponse:
        m = self.repo.get_with_details(db, maint_id)
        if not m:
            raise HTTPException(status_code=404, detail=NOT_FOUND)
        snap = self.snapshot_svc.get_snapshot(db, "maintenance", m.id)
        snapshot_data = snap.get("snapshot_data") if snap else None
        return self._to_response(m, snapshot_data=snapshot_data)

    # ── Create ──

    def _validate_new(self, db: Session, data: MaintenanceCreate) -> tuple[InventoryComponent, list[InventoryItem], int, int]:
        """Validasi pengajuan baru. Return (unit, barang, id status Maintenance, id status Available)."""
        _require_status(data.status, CREATE_STATUSES)

        comp = db.query(InventoryComponent).filter(InventoryComponent.id == data.inventory_component_id).first()
        if not comp:
            raise HTTPException(status_code=404, detail="Unit tidak ditemukan")

        # Validasi petugas pemeliharaan
        officer = db.query(Officer).filter(Officer.id == data.officer_id).first()
        if not officer:
            raise HTTPException(status_code=404, detail="Petugas pemeliharaan tidak ditemukan")

        # Validasi item_ids: hanya barang Available atau Broken yang boleh dirawat
        if not data.item_ids:
            raise HTTPException(status_code=400, detail="Minimal pilih 1 barang untuk pemeliharaan")

        items = list(load_items_by_id(db, data.item_ids, lock=True).values())
        if not items:
            raise HTTPException(status_code=400, detail="Barang yang dipilih tidak ditemukan")
        missing_ids = sorted(set(data.item_ids) - {item.id for item in items})
        if missing_ids:
            raise HTTPException(
                status_code=404,
                detail=f"Item ID {', '.join(map(str, missing_ids))} tidak ditemukan",
            )
        for item in items:
            if item.inventory_component_id != comp.id:
                raise HTTPException(
                    status_code=400,
                    detail=f"Barang SN '{item.serial_number or '#'+str(item.id)}' bukan bagian dari unit '{comp.item_name}'",
                )

        maint_status_id = self._find_status_id(db, ItemStatus.MAINTENANCE)
        available_id = self._find_status_id(db, ItemStatus.AVAILABLE)
        broken_id = self._find_status_id(db, ItemStatus.BROKEN)

        for item in items:
            if item.status_id not in (available_id, broken_id):
                status_name = item.status.status_name if item.status else str(item.status_id)
                raise HTTPException(
                    status_code=400,
                    detail=f"Barang SN '{item.serial_number or '#'+str(item.id)}' "
                           f"berstatus '{status_name}'. Hanya barang Tersedia atau Rusak yang bisa dirawat.",
                )

        # Validasi: status Selesai (Completed) wajib mengisi Tanggal Selesai
        if data.status == MaintenanceStatus.COMPLETED and not data.end_date:
            raise HTTPException(
                status_code=422,
                detail="Tanggal Selesai wajib diisi saat status Selesai.",
            )

        return comp, items, maint_status_id, available_id

    def create_maintenance(self, db: Session, data: MaintenanceCreate, current_user: User) -> MaintenanceResponse:
        comp, items, maint_status_id, available_id = self._validate_new(db, data)

        # Simpan record Maintenance dengan nomor transaksi
        m_number, m_seq = generate_transaction_number(db, "maintenance")
        m_data = data.model_dump(exclude={"item_ids"})
        m_data["transaction_number"] = m_number
        m_data["daily_sequence"] = m_seq
        m = Maintenance(**m_data)
        db.add(m)
        db.flush()  # Dapatkan m.id

        # Simpan MaintenanceItem untuk setiap item (status lama dicatat sebelum diubah)
        insert_rows(db, MaintenanceItem, [
            {"maintenance_id": m.id, "inventory_item_id": item.id, "previous_status_id": item.status_id}
            for item in items
        ])
        for item in items:
            # Ubah status item: status Selesai → langsung kembali Tersedia; selain itu → Perbaikan
            change_item_status(
                db, item,
                available_id if data.status == MaintenanceStatus.COMPLETED else maint_status_id,
                source=HistorySource.MAINTENANCE, maintenance_id=m.id, user_id=current_user.id,
                notes=f"Pemeliharaan #{m.id} ({m.description or 'Mulai pemeliharaan'})",
            )

        db.commit()
        db.refresh(m)

        # Recompute status komponen dari items
        InventoryService().recompute_component_status(db, comp.id)

        logger.info("Pemeliharaan komponen '%s' dicatat oleh %s", comp.item_name, current_user.full_name)

        self._log(db, m, current_user,
                  f"{current_user.full_name} mencatat pemeliharaan komponen '{comp.item_name}'")

        return self._to_response(self.repo.get_with_details(db, m.id))

    # ── Update ──

    def _restore_items(self, db: Session, m: Maintenance, status: str, current_user: User) -> None:
        """Kembalikan status barang saat pemeliharaan Selesai atau Dibatalkan.

        Selesai → semua Available. Dibatalkan → status sebelum pemeliharaan.
        """
        completed = status == MaintenanceStatus.COMPLETED
        available_id = self._find_status_id(db, ItemStatus.AVAILABLE) if completed else None

        # Kunci dan muat semua barang dalam satu query
        items = load_items_by_id(db, [mi.inventory_item_id for mi in m.maintenance_items], lock=True)

        for mi in m.maintenance_items:
            target_id = available_id if completed else mi.previous_status_id
            if not target_id:
                continue
            item = items.get(mi.inventory_item_id)
            if not item:
                continue
            notes = (
                f"Pemeliharaan #{m.id} selesai ({m.description or 'Selesai'})"
                if completed
                else f"Pemeliharaan #{m.id} dibatalkan"
            )
            change_item_status(
                db, item, target_id,
                source=HistorySource.MAINTENANCE, maintenance_id=m.id, user_id=current_user.id,
                notes=notes,
            )

    def update_maintenance(self, db: Session, maint_id: int, data: MaintenanceUpdate, current_user: User) -> MaintenanceResponse:
        lock_row(db, Maintenance, maint_id)
        m = self.repo.get_with_details(db, maint_id)
        if not m:
            raise HTTPException(status_code=404, detail=NOT_FOUND)

        if m.status != MaintenanceStatus.IN_PROGRESS:
            raise HTTPException(
                status_code=409,
                detail=f"Pemeliharaan dengan status '{m.status}' tidak bisa diedit. "
                       f"Hanya pemeliharaan Dalam Proses yang bisa diedit.",
            )

        update_data = data.model_dump(exclude_unset=True)
        if "status" in update_data:
            _require_status(update_data["status"], UPDATE_STATUSES)
        require_reference(db, Officer, update_data.get("officer_id"), "Petugas")

        # Validasi: status Selesai (Completed) wajib mengisi Tanggal Selesai
        if data.status == MaintenanceStatus.COMPLETED:
            has_end_date = data.end_date is not None or m.end_date is not None
            if not has_end_date:
                raise HTTPException(
                    status_code=422,
                    detail="Tanggal Selesai wajib diisi saat status diubah menjadi Selesai.",
                )

        for k, v in update_data.items():
            setattr(m, k, v)

        comp = m.inventory_component
        is_finished = data.status in (MaintenanceStatus.COMPLETED, MaintenanceStatus.CANCELLED)

        if is_finished and comp:
            self._restore_items(db, m, data.status, current_user)
            InventoryService().recompute_component_status(db, comp.id, commit=False)

        # Simpan snapshot saat pemeliharaan selesai/dibatalkan
        if is_finished:
            self.snapshot_svc.create_maintenance_snapshot(db, m, archived_by=current_user.id)

        db.commit()
        db.refresh(m)

        logger.info("Pemeliharaan #%s diperbarui menjadi '%s' oleh %s", maint_id, m.status, current_user.full_name)

        self._log(db, m, current_user,
                  f"{current_user.full_name} memperbarui pemeliharaan #{maint_id}")

        return self._to_response(self.repo.get_with_details(db, maint_id))

    # Catatan: fitur hapus pemeliharaan dihapus karena tidak ada status yang boleh dihapus
    # (Dalam Proses tidak bisa dihapus, Selesai & Dibatalkan final, Terjadwal sudah dihapus).
