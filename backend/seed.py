"""
Seeder script — mengisi data awal ke database inventaris_bmkg.
Jalankan: python seed.py
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(__file__))

from app.core.constants import ADMIN_ROLE, ItemStatus, ItemStatusId
from app.core.database import SessionLocal
from app.core.security import hash_password
from app.models.inventory_status import InventoryStatus
from app.models.role import Role
from app.models.upt import Upt
from app.models.user import User

UPT_DATA_PATH = os.path.join(os.path.dirname(__file__), "bmkg_upts.json")

ROLES = [
    {"id": 1, "role_name": ADMIN_ROLE},
]

INVENTORY_STATUSES = [
    {"id": ItemStatusId.AVAILABLE, "status_name": ItemStatus.AVAILABLE},
    {"id": ItemStatusId.BORROWED, "status_name": ItemStatus.BORROWED},
    {"id": ItemStatusId.MAINTENANCE, "status_name": ItemStatus.MAINTENANCE},
    {"id": ItemStatusId.BROKEN, "status_name": ItemStatus.BROKEN},
    {"id": ItemStatusId.DELETED, "status_name": ItemStatus.DELETED},
    {"id": ItemStatusId.TRANSFERRED, "status_name": ItemStatus.TRANSFERRED},
    {"id": ItemStatusId.ON_HOLD, "status_name": ItemStatus.ON_HOLD},
]

# Dipakai hanya jika bmkg_upts.json tidak ada
SAMPLE_UPTS = [
    {
        "name": "Stasiun Geofisika Bandung",
        "address": "Jl. Cemara No. 66, Pasteur, Kec. Sukajadi, Kota Bandung, Jawa Barat 40161",
        "phone": "(022) 2038794",
    },
    {
        "name": "Balai Besar MKG Wilayah II Tangerang Selatan",
        "address": "Jl. Meteorologi No. 5, Pondok Betung, Pondok Aren, Tangerang Selatan, Banten 15221",
        "phone": "(021) 73691621",
    },
    {
        "name": "Stasiun Klimatologi Jawa Barat",
        "address": "Jl. Raya Dramaga KM 8, Babakan, Kec. Dramaga, Kabupaten Bogor, Jawa Barat 16680",
        "phone": "(0251) 8622144",
    },
]


def _seed_by_id(db, model, rows: list[dict], name_field: str, label: str) -> None:
    """Tambahkan baris master data yang ID-nya belum ada."""
    for data in rows:
        existing = db.query(model).filter(model.id == data["id"]).first()
        if not existing:
            db.add(model(**data))
            print(f"  + {label}: {data[name_field]}")
        else:
            print(f"  = {label}: {data[name_field]} (already exists)")
    db.commit()


def seed_roles(db):
    """Insert default roles: Admin only."""
    _seed_by_id(db, Role, ROLES, "role_name", "Role")


def seed_inventory_statuses(db):
    """Insert default inventory statuses."""
    _seed_by_id(db, InventoryStatus, INVENTORY_STATUSES, "status_name", "Status")


def seed_admin_user(db):
    """Insert default admin user — username: admin, password: admin123."""
    existing = db.query(User).filter(User.username == "admin").first()
    if not existing:
        admin = User(
            role_id=1,
            username="admin",
            password=hash_password("admin123"),
            full_name="Administrator",
            is_active=True,
        )
        db.add(admin)
        db.commit()
        print(f"  + User: admin (password: admin123)")
    else:
        print(f"  = User: admin (already exists)")


def _upt_exists(db, name: str) -> bool:
    return db.query(Upt).filter(Upt.name == name).first() is not None


def _seed_upts_from_file(db) -> None:
    with open(UPT_DATA_PATH, "r", encoding="utf-8") as f:
        upts_data = json.load(f)
    for data in upts_data:
        if not _upt_exists(db, data["name"]):
            db.add(Upt(
                name=data["name"][:150],
                address=data.get("address"),
                phone=data.get("phone")[:50] if data.get("phone") else None,
            ))
    db.commit()
    total_upts = db.query(Upt).filter(Upt.deleted_at.is_(None)).count()
    print(f"  + Seeded {total_upts} UPTs from bmkg_upts.json")


def seed_upts(db):
    """Insert seluruh 191 UPT BMKG se-Indonesia dari file bmkg_upts.json.
    Jika file tidak ada, fallback memasukkan 3 sample UPT."""
    if os.path.exists(UPT_DATA_PATH):
        _seed_upts_from_file(db)
        return

    for data in SAMPLE_UPTS:
        if not _upt_exists(db, data["name"]):
            db.add(Upt(**data))
            print(f"  + UPT: {data['name']}")
        else:
            print(f"  = UPT: {data['name']} (already exists)")
    db.commit()


def main():
    db = SessionLocal()
    try:
        print("Seeding roles...")
        seed_roles(db)

        print("Seeding inventory statuses...")
        seed_inventory_statuses(db)

        print("Seeding admin user...")
        seed_admin_user(db)

        print("Seeding UPTs...")
        seed_upts(db)

        print("\nSeeder completed successfully!")
    except Exception as e:
        db.rollback()
        print(f"\nSeeder failed: {e}")
        raise
    finally:
        db.close()


if __name__ == "__main__":
    main()
