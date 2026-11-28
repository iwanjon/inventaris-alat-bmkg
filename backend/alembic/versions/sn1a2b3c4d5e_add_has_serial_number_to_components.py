"""unit chooses whether its items have serial numbers

Menambah inventory_components.has_serial_number. Unit lama bernilai "Ya", kecuali
unit yang semua barangnya kosong atau "-". Penanda lama "-" pada barang menjadi NULL.
Riwayat transaksi yang sudah diarsipkan (snapshot) tidak diubah.

Revision ID: sn1a2b3c4d5e
Revises: bk1c2d3e4f5a
Create Date: 2026-11-28
"""
from alembic import op
import sqlalchemy as sa

revision = "sn1a2b3c4d5e"
down_revision = "bk1c2d3e4f5a"
branch_labels = None
depends_on = None

TABLE = "inventory_components"
COLUMN = "has_serial_number"


def _column_exists() -> bool:
    return any(c["name"] == COLUMN for c in sa.inspect(op.get_bind()).get_columns(TABLE))


def upgrade() -> None:
    if not _column_exists():
        op.add_column(TABLE, sa.Column(
            COLUMN, sa.Boolean(), nullable=False, server_default=sa.text("1"),
            comment="1 = setiap barang wajib punya nomor seri",
        ))
    op.execute("""
        UPDATE inventory_components SET has_serial_number = 0
        WHERE id IN (SELECT inventory_component_id FROM inventory_items)
          AND id NOT IN (
              SELECT inventory_component_id FROM inventory_items
              WHERE serial_number IS NOT NULL AND TRIM(serial_number) NOT IN ('', '-')
          )
    """)
    op.execute("UPDATE inventory_items SET serial_number = NULL WHERE TRIM(serial_number) IN ('', '-')")


def downgrade() -> None:
    # Kembalikan penanda "-" untuk barang pada unit tanpa nomor seri
    op.execute("""
        UPDATE inventory_items SET serial_number = '-'
        WHERE serial_number IS NULL AND inventory_component_id IN (
            SELECT id FROM inventory_components WHERE has_serial_number = 0
        )
    """)
    op.drop_column(TABLE, COLUMN)
