"""Aturan nomor seri barang.

Setiap unit memilih apakah barangnya memakai nomor seri (`has_serial_number`):
- Ya    : setiap barang wajib punya nomor seri yang unik di dalam unit;
- Tidak : barang disimpan tanpa nomor seri (NULL), cukup ditentukan jumlahnya.
"""
from fastapi import HTTPException

# Penanda lama "tanpa nomor seri"; diperlakukan sama dengan kosong
NO_SERIAL = "-"
# Batas sekali tambah untuk barang tanpa nomor seri, agar salah ketik tidak membuat jutaan baris
MAX_ITEMS_WITHOUT_SERIAL = 10_000


def clean_serial(value: str | None) -> str | None:
    """Nomor seri tanpa spasi tepi; None jika kosong atau "-"."""
    text = (value or "").strip()
    return None if text in ("", NO_SERIAL) else text


def require_serials(serial_numbers: list | None, indexes: range, label: str) -> list[str]:
    """Nomor seri untuk setiap index; error 400 jika ada yang kosong atau "-".

    `label` dipakai pada pesan error, diikuti nomor urut barang (mulai dari 1).
    """
    result = []
    for position, index in enumerate(indexes, 1):
        in_range = serial_numbers and index < len(serial_numbers)
        serial = clean_serial(serial_numbers[index]) if in_range else None
        if not serial:
            raise HTTPException(status_code=400, detail=f"Serial Number untuk {label} ke-{position} wajib diisi")
        result.append(serial)
    return result


def reject_duplicate_serials(new_serials: list[str], all_serials: list[str | None]) -> None:
    """Error 400 jika salah satu nomor seri baru muncul lebih dari sekali di unit.

    `all_serials` adalah daftar nomor seri unit SESUDAH perubahan (termasuk yang baru).
    """
    repeated = [serial for serial in dict.fromkeys(new_serials) if all_serials.count(serial) > 1]
    if repeated:
        raise HTTPException(status_code=400, detail=f"Nomor seri duplikat pada unit ini: {', '.join(repeated)}")


def require_no_serials(serial_numbers: list | None) -> None:
    """Error 400 jika nomor seri diisikan untuk unit yang tidak memakainya."""
    if any(clean_serial(serial) for serial in serial_numbers or []):
        raise HTTPException(status_code=400, detail="Unit ini tidak memakai nomor seri. Isi jumlah barangnya saja")


def require_quantity_within_limit(count: int) -> None:
    if count > MAX_ITEMS_WITHOUT_SERIAL:
        raise HTTPException(
            status_code=400,
            detail=f"Maksimal {MAX_ITEMS_WITHOUT_SERIAL} barang tanpa nomor seri sekali tambah",
        )
