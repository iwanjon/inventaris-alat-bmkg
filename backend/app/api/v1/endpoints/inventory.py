"""Inventory endpoints — CRUD komponen inventaris. (FR-04 s.d FR-14, FR-32 s.d FR-34)"""
from fastapi import APIRouter, Depends, File, Query, UploadFile
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session

from app.api.v1.responses import paginated, success
from app.core.constants import ADMIN_ROLE
from app.core.database import get_db
from app.core.dependencies import get_current_admin_user, get_current_user_optional
from app.models.user import User
from app.schemas.inventory import (
    AddItemsRequest, ComponentCreate, ComponentUpdate, ItemUpdate,
)
from app.services.inventory_service import InventoryService

router = APIRouter(prefix="/api/v1/inventory", tags=["Inventory"])

XLSX_MEDIA_TYPE = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def _is_admin(user: User | None) -> bool:
    """True jika user yang login memiliki role Admin (None = pengunjung tanpa login)."""
    return user is not None and user.role.role_name == ADMIN_ROLE


# ═══════════ COMPONENTS ═══════════

@router.get("/components")
def list_components(
    page: int = Query(1, ge=1),
    size: int = Query(10, ge=1, le=200),
    search: str | None = Query(None, description="Cari nama/merek/SN"),
    procurement_year: int | None = Query(None, description="Filter tahun pengadaan"),
    division: str | None = Query(None, description="Filter divisi: Gempa Bumi / Tsunami / Percepatan Tanah"),
    db: Session = Depends(get_db),
):
    comps, total = InventoryService().get_components(
        db, page=page, size=size, search=search,
        procurement_year=procurement_year, division=division,
    )
    return paginated(
        "Daftar komponen berhasil diambil", [c.model_dump() for c in comps],
        page=page, size=size, total=total,
    )


@router.post("/components", status_code=201)
def create_component(
    data: ComponentCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_admin_user),
):
    comp = InventoryService().create_component(db, data, current_user)
    return success("Komponen berhasil ditambahkan", comp.model_dump())


# ═══════════ TEMPLATE & IMPORT ═══════════

@router.get("/components/template")
def download_template(
    current_user: User = Depends(get_current_admin_user),
):
    """Download template Excel (.xlsx) untuk import komponen. Admin only."""
    output = InventoryService().generate_template()
    return StreamingResponse(
        output,
        media_type=XLSX_MEDIA_TYPE,
        headers={"Content-Disposition": "attachment; filename=template_komponen.xlsx"},
    )


@router.post("/components/import")
def import_components(
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_admin_user),
):
    """Import komponen dari file Excel (.xlsx). Setiap sheet = 1 komponen. Admin only."""
    return InventoryService().import_from_excel(db, file, current_user)


# ═══════════ COMPONENT BY ID ═══════════

@router.get("/components/{component_id}")
def get_component(
    component_id: int,
    db: Session = Depends(get_db),
):
    comp = InventoryService().get_component(db, component_id)
    return success("Data komponen ditemukan", comp.model_dump())


@router.put("/components/{component_id}")
def update_component(
    component_id: int,
    data: ComponentUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_admin_user),
):
    comp = InventoryService().update_component(db, component_id, data, current_user)
    return success("Komponen berhasil diperbarui", comp.model_dump())


@router.delete("/components/{component_id}")
def delete_component(
    component_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_admin_user),
):
    return InventoryService().delete_component(db, component_id, current_user)


# ═══════════ ITEMS (per barang fisik) ═══════════

@router.get("/items")
def list_all_items(
    page: int = Query(1, ge=1),
    size: int = Query(10, ge=1, le=100),
    search: str | None = Query(None, description="Cari serial number"),
    status_id: int | None = Query(None, description="Filter status barang"),
    component_id: int | None = Query(None, description="Filter unit"),
    db: Session = Depends(get_db),
    current_user: User | None = Depends(get_current_user_optional),
):
    """Daftar semua barang individual (lintas unit) dengan filter status, unit, dan search SN.
    Admin dapat melihat barang Dihapuskan, user biasa tidak."""
    items, total = InventoryService().get_all_items(
        db, page=page, size=size,
        search=search, status_id=status_id, component_id=component_id,
        include_deleted=_is_admin(current_user),
    )
    return paginated(
        "Daftar barang berhasil diambil", [it.model_dump() for it in items],
        page=page, size=size, total=total,
    )


@router.get("/components/{component_id}/items")
def list_items(
    component_id: int,
    status: str | None = Query(None, description="Filter status barang (mis. Available)"),
    db: Session = Depends(get_db),
    current_user: User | None = Depends(get_current_user_optional),
):
    """Daftar item individual dalam satu komponen. Admin dapat melihat barang Dihapuskan."""
    items = InventoryService().get_component_items(
        db, component_id, include_deleted=_is_admin(current_user), status=status,
    )
    return success("Daftar item berhasil diambil", [it.model_dump() for it in items])


@router.post("/components/{component_id}/items", status_code=201)
def add_items(
    component_id: int,
    data: AddItemsRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_admin_user),
):
    """Tambah satu atau lebih barang fisik ke unit yang sudah ada. Admin only."""
    comp = InventoryService().add_items(db, component_id, data.serial_numbers, current_user, quantity=data.quantity)
    return success("Barang berhasil ditambahkan", comp.model_dump())


@router.put("/items/{item_id}")
def update_item(
    item_id: int,
    data: ItemUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_admin_user),
):
    """Update item individual (serial number atau status). Admin only. Status hanya bisa diganti antara Available dan Broken."""
    item = InventoryService().update_item(db, item_id, data, current_user)
    return success("Item berhasil diperbarui", item.model_dump())


@router.delete("/items/{item_id}")
def delete_item(
    item_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_admin_user),
):
    """Hapus item individual (soft delete). Admin only."""
    return InventoryService().delete_item(db, item_id, current_user)


@router.get("/items/{item_id}/history")
def get_item_history(
    item_id: int,
    page: int = Query(1, ge=1),
    size: int = Query(50, ge=1, le=200),
    db: Session = Depends(get_db),
):
    """Riwayat perubahan status barang individual (terpaginasi, eager-loaded)."""
    data, total = InventoryService().get_item_history(db, item_id, page=page, size=size)
    return paginated("Riwayat status berhasil diambil", data, page=page, size=size, total=total)
