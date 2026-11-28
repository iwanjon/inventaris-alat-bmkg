"""Helper parsing parameter request yang dipakai bersama oleh endpoint."""
from datetime import date

from fastapi import HTTPException


def parse_optional_date(value: str | None) -> date | None:
    """Ubah string YYYY-MM-DD menjadi `date`; None atau string kosong → None.

    Format yang salah → HTTP 422.
    """
    if not value:
        return None
    try:
        return date.fromisoformat(value)
    except ValueError:
        raise HTTPException(status_code=422, detail=f"Format tanggal tidak valid: '{value}'. Gunakan YYYY-MM-DD.")
