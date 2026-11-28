"""Penguncian data agar dua request bersamaan tidak mengubah hal yang sama."""
from contextlib import contextmanager

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.core.database import engine


def lock_row(db: Session, model, row_id):
    """Ambil satu baris dengan SELECT ... FOR UPDATE (None jika tidak ada).

    Kunci dilepas saat transaksi database di-commit atau di-rollback. Request lain
    yang mengunci baris yang sama akan menunggu, lalu membaca data terbaru.
    Panggil SEBELUM mengubah objek, karena isinya dimuat ulang dari database.
    """
    return db.query(model).filter(model.id == row_id).populate_existing().with_for_update().first()


@contextmanager
def exclusive_lock(name: str, *, wait_seconds: int = 0):
    """Kunci bernama antar proses/server. Menghasilkan False jika sedang dipegang pihak lain.

    `wait_seconds` adalah lama menunggu pemegang kunci selesai sebelum menyerah.
    Memakai GET_LOCK MySQL; pada database lain (pengujian) selalu True.
    """
    if engine.dialect.name != "mysql":
        yield True
        return

    # Nama kunci berlaku se-server, jadi diawali nama database
    parameters = {"name": f"{engine.url.database}.{name}"[:64]}
    with engine.connect() as connection:
        acquired = connection.execute(
            text("SELECT GET_LOCK(:name, :wait)"), {**parameters, "wait": wait_seconds},
        ).scalar() == 1
        try:
            yield acquired
        finally:
            if acquired:
                connection.execute(text("SELECT RELEASE_LOCK(:name)"), parameters)
