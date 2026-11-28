"""Pemeriksaan input yang dipakai bersama oleh service transaksi."""
from fastapi import HTTPException
from sqlalchemy.orm import Session


def require_reference(db: Session, model, row_id: int | None, label: str) -> None:
    """Error 404 jika ID rujukan diisi tetapi datanya tidak ada."""
    if row_id and not db.query(model.id).filter(model.id == row_id).first():
        raise HTTPException(status_code=404, detail=f"{label} ID {row_id} tidak ditemukan")


def reject_duplicate_items(item_ids: list[int], item_map: dict) -> None:
    """Satu barang hanya boleh dipilih sekali dalam satu transaksi."""
    seen: set[int] = set()
    for item_id in item_ids:
        if item_id in seen:
            item = item_map.get(item_id)
            label = (item.serial_number if item else None) or f"#{item_id}"
            raise HTTPException(status_code=400, detail=f"Item SN '{label}' dipilih lebih dari sekali")
        seen.add(item_id)
