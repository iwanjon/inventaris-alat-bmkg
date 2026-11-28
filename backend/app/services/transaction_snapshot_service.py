"""TransactionSnapshotService — arsip data transaksi selesai ke tabel snapshot.

Tujuan: menyimpan data transaksi saat SELESAI (Dikembalikan/Dibatalkan/Dilimpahkan/
Completed/Cancelled) sehingga perubahan master data (unit, peminjam, petugas) di
kemudian hari TIDAK mengubah tampilan historis transaksi yang sudah selesai.
"""
from datetime import datetime

from sqlalchemy.orm import Session

from app.models.transaction_snapshot import TransactionSnapshot


def snapshot_officer_name(snapshot_data: dict | None, record, default: str | None = None) -> str | None:
    """Nama petugas dari snapshot; jika snapshot tidak menyimpannya, dari `record.officer`.

    Relasi `record.officer` hanya diakses bila dibutuhkan agar tidak memicu query tambahan.
    """
    officer_data = snapshot_data.get("officer") if snapshot_data else None
    if officer_data:
        return officer_data.get("officer_name") or officer_data.get("name")
    return record.officer.officer_name if record.officer else default


def _officer_data(officer) -> dict | None:
    if not officer:
        return None
    return {
        "id": officer.id,
        "officer_name": officer.officer_name,
        "nip": officer.nip,
        "position": officer.position,
        "institution": officer.institution,
    }


def _borrower_data(borrower) -> dict | None:
    if not borrower:
        return None
    borrower_type = None
    if borrower.borrower_type:
        borrower_type = (
            borrower.borrower_type.value
            if hasattr(borrower.borrower_type, "value")
            else str(borrower.borrower_type)
        )
    return {
        "id": borrower.id,
        "borrower_name": borrower.borrower_name,
        "borrower_type": borrower_type,
        "institution": borrower.institution,
        "nip": borrower.nip,
        "email": borrower.email,
        "phone": borrower.phone,
        "position": borrower.position,
    }


def _component_data(comp) -> dict:
    """Field dasar unit; pemanggil boleh menambahkan field lain."""
    return {
        "id": comp.id,
        "item_name": comp.item_name,
        "brand": comp.brand,
        "model": comp.model,
        "serial_number": comp.serial_number,
    }


def _status_name(comp) -> str:
    return comp.status.status_name if comp.status else ""


def _isoformat(value) -> str | None:
    return value.isoformat() if value else None


class TransactionSnapshotService:
    def _save(self, db: Session, *, transaction_type: str, transaction_id: int,
              snapshot_data: dict, archived_by: int | None) -> None:
        """Simpan snapshot. Bersifat upsert — replace jika sudah ada untuk transaksi ini."""
        existing = (
            db.query(TransactionSnapshot)
            .filter(
                TransactionSnapshot.transaction_type == transaction_type,
                TransactionSnapshot.transaction_id == transaction_id,
            )
            .first()
        )
        if existing:
            existing.snapshot_data = snapshot_data
            existing.completed_at = datetime.utcnow()
            existing.archived_by = archived_by
        else:
            db.add(TransactionSnapshot(
                transaction_type=transaction_type,
                transaction_id=transaction_id,
                snapshot_data=snapshot_data,
                completed_at=datetime.utcnow(),
                archived_by=archived_by,
            ))

    # ── Peminjaman ──

    def create_borrow_snapshot(self, db: Session, tx, archived_by: int | None = None) -> None:
        """Snapshot transaksi peminjaman saat selesai/dibatalkan."""
        details_list = []
        for d in (tx.borrow_details or []):
            comp = d.inventory_component
            selected_items = []
            for bdi in (d.borrow_detail_items or []):
                item = bdi.inventory_item
                selected_items.append({
                    "id": item.id if item else None,
                    "serial_number": item.serial_number if item else None,
                })
            details_list.append({
                "id": d.id,
                "component": {
                    **_component_data(comp),
                    "total_quantity": comp.total_quantity,
                    "status": _status_name(comp),
                } if comp else None,
                "quantity": d.quantity,
                "selected_items": selected_items,
            })

        borrower = tx.borrower
        officer = tx.officer

        snapshot = {
            "transaction_number": tx.transaction_number,
            "status": tx.status,
            "borrower": _borrower_data(borrower),
            "officer": _officer_data(officer),
            "issued_by": tx.issued_by,
            "borrow_date": _isoformat(tx.borrow_date),
            "expected_return_date": _isoformat(tx.expected_return_date),
            "item_description": tx.item_description,
            "purpose": tx.purpose,
            "photo": tx.photo,
            "signed_document": tx.signed_document,
            "details": details_list,
        }
        self._save(db, transaction_type="borrow", transaction_id=tx.id,
                   snapshot_data=snapshot, archived_by=archived_by)

    # ── Pengembalian ──

    def create_return_snapshot(self, db: Session, ret, archived_by: int | None = None) -> None:
        """Snapshot transaksi pengembalian saat selesai/dibatalkan."""
        tx = ret.borrow_transaction
        borrower = tx.borrower if tx else None

        details_list = []
        for d in (ret.return_details or []):
            comp = d.inventory_component
            items = []
            for rdi in (d.return_detail_items or []):
                inv_item = rdi.inventory_item
                items.append({
                    "id": rdi.id,
                    "inventory_item_id": rdi.inventory_item_id,
                    "serial_number": inv_item.serial_number if inv_item else None,
                    "condition": rdi.condition,
                    "notes": rdi.notes,
                    "status_after": inv_item.status.status_name if inv_item and inv_item.status else "",
                })
            details_list.append({
                "id": d.id,
                "component": _component_data(comp) if comp else None,
                "quantity": d.quantity,
                "items": items,
            })

        officer = ret.officer

        snapshot = {
            "transaction_number": ret.transaction_number,
            "status": ret.status,
            "borrow_transaction_number": tx.transaction_number if tx else None,
            "borrower_name": borrower.borrower_name if borrower else "",
            "officer": _officer_data(officer),
            "return_date": _isoformat(ret.return_date),
            "late_reason": ret.late_reason,
            "photo": ret.photo,
            "signed_document": ret.signed_document,
            "details": details_list,
        }
        self._save(db, transaction_type="return", transaction_id=ret.id,
                   snapshot_data=snapshot, archived_by=archived_by)

    # ── Pelimpahan ──

    def create_handover_snapshot(self, db: Session, h, archived_by: int | None = None) -> None:
        """Snapshot transaksi pelimpahan saat selesai/dibatalkan."""
        items = []
        for hi in (h.items or []):
            item = hi.inventory_item
            comp = item.component if item else None
            items.append({
                "id": hi.id,
                "inventory_item_id": hi.inventory_item_id,
                "component_name": comp.item_name if comp else "",
                "brand": comp.brand if comp else "",
                "model": comp.model if comp else "",
                "serial_number": item.serial_number if item else None,
            })

        officer = h.officer

        snapshot = {
            "upt_receiver": h.upt_receiver,
            "upt_id": h.upt_id,
            "recipient_name": h.recipient_name,
            "recipient_nip": h.recipient_nip,
            "status": h.status,
            "officer": _officer_data(officer),
            "handover_date": _isoformat(h.handover_date),
            "notes": h.notes,
            "photo": h.photo,
            "signed_document": h.signed_document,
            "items": items,
        }
        self._save(db, transaction_type="handover", transaction_id=h.id,
                   snapshot_data=snapshot, archived_by=archived_by)

    # ── Perawatan ──

    def create_maintenance_snapshot(self, db: Session, m, archived_by: int | None = None) -> None:
        """Snapshot perawatan saat selesai/dibatalkan."""
        items = []
        for mi in (m.maintenance_items or []):
            item = mi.inventory_item
            items.append({
                "id": mi.id,
                "inventory_item_id": mi.inventory_item_id,
                "serial_number": item.serial_number if item else None,
                "previous_status": mi.previous_status.status_name if mi.previous_status else "",
            })

        comp = m.inventory_component
        officer = m.officer

        snapshot = {
            "status": m.status,
            "component": {**_component_data(comp), "status": _status_name(comp)} if comp else None,
            "officer": _officer_data(officer),
            "start_date": _isoformat(m.start_date),
            "end_date": _isoformat(m.end_date),
            "description": m.description,
            "items": items,
        }
        self._save(db, transaction_type="maintenance", transaction_id=m.id,
                   snapshot_data=snapshot, archived_by=archived_by)

    # ── Read ──

    def get_snapshot(self, db: Session, transaction_type: str, transaction_id: int) -> dict | None:
        """Ambil snapshot terakhir untuk transaksi tertentu."""
        snap = (
            db.query(TransactionSnapshot)
            .filter(
                TransactionSnapshot.transaction_type == transaction_type,
                TransactionSnapshot.transaction_id == transaction_id,
            )
            .order_by(TransactionSnapshot.id.desc())
            .first()
        )
        if not snap:
            return None
        return {
            "id": snap.id,
            "transaction_type": snap.transaction_type,
            "transaction_id": snap.transaction_id,
            "snapshot_data": snap.snapshot_data,
            "completed_at": _isoformat(snap.completed_at),
        }

    def get_snapshot_map(self, db: Session, transaction_type: str, transaction_ids: list[int]) -> dict[int, dict]:
        """Snapshot untuk banyak transaksi dalam satu query: {transaction_id: snapshot_data}."""
        snapshots = (
            db.query(TransactionSnapshot)
            .filter(
                TransactionSnapshot.transaction_type == transaction_type,
                TransactionSnapshot.transaction_id.in_(transaction_ids),
            )
            .all()
        )
        return {s.transaction_id: s.snapshot_data for s in snapshots if s.snapshot_data}
