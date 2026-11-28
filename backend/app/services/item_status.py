"""Operasi status barang fisik yang dipakai bersama oleh seluruh service transaksi."""
from fastapi import HTTPException
from sqlalchemy import event, insert
from sqlalchemy.orm import Session

from app.models.inventory_item import InventoryItem
from app.models.inventory_status import InventoryStatus
from app.models.item_status_history import ItemStatusHistory

# Kolom riwayat yang diisi aplikasi (id dan created_at diisi database)
_HISTORY_COLUMNS = tuple(
    column.key for column in ItemStatusHistory.__table__.columns if column.key not in ("id", "created_at")
)


def insert_rows(db: Session, model, rows: list[dict]) -> None:
    """Simpan banyak baris dengan satu perintah INSERT (tanpa commit).

    ID baris baru tidak dikembalikan. Semua dict harus memiliki kunci yang sama.
    """
    if rows:
        db.connection().execute(insert(model.__table__), rows)


@event.listens_for(Session, "before_flush")
def _insert_history_in_one_batch(session, flush_context, instances) -> None:
    """Riwayat status disimpan sekaligus, bukan satu perintah per barang.

    Baris riwayat hanya ditulis: tidak ada kode yang memakai ID-nya setelah disimpan.
    """
    pending = [record for record in session.new if isinstance(record, ItemStatusHistory)]
    if len(pending) < 2:
        return
    rows = [{column: getattr(record, column) for column in _HISTORY_COLUMNS} for record in pending]
    for record in pending:
        session.expunge(record)
    insert_rows(session, ItemStatusHistory, rows)


def find_status_id(db: Session, name: str) -> int | None:
    """ID status berdasarkan nama, None jika tidak ada."""
    status = db.query(InventoryStatus).filter(InventoryStatus.status_name == name).first()
    return status.id if status else None


def require_status_id(db: Session, name: str) -> int:
    """ID status berdasarkan nama; error 500 jika data master tidak lengkap."""
    status_id = find_status_id(db, name)
    if status_id is None:
        raise HTTPException(status_code=500, detail=f"Status '{name}' tidak ditemukan di database")
    return status_id


def load_items_by_id(db: Session, item_ids: list[int], *, lock: bool = False) -> dict[int, InventoryItem]:
    """Ambil banyak barang dalam SATU query. Return {id: item}.

    `lock=True` mengunci barisnya sampai commit, agar tidak dipilih request lain
    di saat yang sama. Dikunci berurutan menurut ID untuk menghindari deadlock.
    """
    if not item_ids:
        return {}
    query = db.query(InventoryItem).filter(InventoryItem.id.in_(item_ids)).order_by(InventoryItem.id)
    if lock:
        query = query.populate_existing().with_for_update()
    return {item.id: item for item in query.all()}


def record_status_change(
    db: Session, *, item_id: int, component_id: int,
    from_status_id: int | None, to_status_id: int, source: str,
    return_id: int | None = None, borrow_id: int | None = None,
    maintenance_id: int | None = None, handover_id: int | None = None,
    user_id: int | None = None, notes: str | None = None,
) -> None:
    """Catat riwayat perubahan status ke tabel item_status_history (tanpa commit)."""
    db.add(ItemStatusHistory(
        inventory_item_id=item_id,
        inventory_component_id=component_id,
        from_status_id=from_status_id,
        to_status_id=to_status_id,
        source=source,
        return_id=return_id,
        borrow_transaction_id=borrow_id,
        maintenance_id=maintenance_id,
        handover_id=handover_id,
        user_id=user_id,
        notes=notes,
    ))


def change_item_status(db: Session, item: InventoryItem, to_status_id: int, *, source: str, **history) -> None:
    """Ubah status barang sekaligus catat riwayatnya (tanpa commit).

    `history` diteruskan ke record_status_change (borrow_id, user_id, notes, dll).
    """
    from_status_id = item.status_id
    item.status_id = to_status_id
    record_status_change(
        db, item_id=item.id, component_id=item.inventory_component_id,
        from_status_id=from_status_id, to_status_id=to_status_id, source=source,
        **history,
    )
