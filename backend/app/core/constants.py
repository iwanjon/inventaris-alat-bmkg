"""Konstanta domain yang dipakai bersama di seluruh backend.

Nilai-nilai ini tersimpan di database; mengubahnya berarti butuh migrasi data.
"""


class ItemStatusId:
    """ID baris tabel inventory_status (lihat seed.py)."""
    AVAILABLE = 1
    BORROWED = 2
    MAINTENANCE = 3
    BROKEN = 4
    DELETED = 5
    TRANSFERRED = 6
    ON_HOLD = 7


class ItemStatus:
    """Nama status barang fisik (inventory_status.status_name)."""
    AVAILABLE = "Available"
    BORROWED = "Borrowed"
    MAINTENANCE = "Maintenance"
    BROKEN = "Broken"
    DELETED = "Deleted"
    TRANSFERRED = "Transferred"
    ON_HOLD = "On Hold"


class BorrowStatus:
    PENDING = "Pending"
    BORROWED = "Borrowed"
    RETURNED = "Returned"
    CANCELLED = "Cancelled"


class ReturnStatus:
    PENDING = "Pending"
    COMPLETED = "Completed"
    CANCELLED = "Cancelled"


class HandoverStatus:
    DRAFT = "Draft"
    TRANSFERRED = "Transferred"
    CANCELLED = "Cancelled"


class MaintenanceStatus:
    IN_PROGRESS = "In Progress"
    COMPLETED = "Completed"
    CANCELLED = "Cancelled"


class ExtensionStatus:
    PENDING = "Pending"
    APPROVED = "Approved"
    REJECTED = "Rejected"


class HistorySource:
    """Nilai item_status_history.source."""
    BORROW = "BORROW"
    RETURN = "RETURN"
    HANDOVER = "HANDOVER"
    MAINTENANCE = "MAINTENANCE"
    ADMIN_TOGGLE = "ADMIN_TOGGLE"
    DELETE = "DELETE"


ADMIN_ROLE = "Admin"

# Kondisi barang (huruf kecil) yang dianggap baik saat pengembalian
GOOD_CONDITIONS = ("good", "ok", "normal")

MONTHS_ID = [
    "Januari", "Februari", "Maret", "April", "Mei", "Juni",
    "Juli", "Agustus", "September", "Oktober", "November", "Desember",
]

MONTHS_SHORT_ID = [
    "Jan", "Feb", "Mar", "Apr", "Mei", "Jun",
    "Jul", "Agu", "Sep", "Okt", "Nov", "Des",
]
