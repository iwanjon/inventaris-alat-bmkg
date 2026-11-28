"""allow a new return after a rejected one

returns.borrow_id tidak lagi unik, sehingga peminjaman yang pengembaliannya ditolak
bisa diajukan kembali. Aturan "hanya satu pengembalian aktif" dijaga aplikasi.

Revision ID: bk1c2d3e4f5a
Revises: 442ac3e77362
Create Date: 2026-11-28
"""
from alembic import op
import sqlalchemy as sa

revision = "bk1c2d3e4f5a"
down_revision = "442ac3e77362"
branch_labels = None
depends_on = None

INDEX_NAME = "ix_returns_borrow_id"


def _indexes_on_borrow_id() -> list[dict]:
    inspector = sa.inspect(op.get_bind())
    return [i for i in inspector.get_indexes("returns") if i["column_names"] == ["borrow_id"]]


def upgrade() -> None:
    indexes = _indexes_on_borrow_id()
    # Index biasa dibuat dulu karena foreign key borrow_id wajib punya index
    if not any(not i["unique"] for i in indexes):
        op.create_index(INDEX_NAME, "returns", ["borrow_id"])
    for index in indexes:
        if index["unique"]:
            op.drop_index(index["name"], table_name="returns")


def downgrade() -> None:
    # Gagal jika sudah ada peminjaman dengan lebih dari satu pengembalian
    op.create_index("borrow_id", "returns", ["borrow_id"], unique=True)
    for index in _indexes_on_borrow_id():
        if index["name"] == INDEX_NAME:
            op.drop_index(INDEX_NAME, table_name="returns")
