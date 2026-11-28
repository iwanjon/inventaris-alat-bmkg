"""Schema Inventory — request/response untuk komponen inventaris."""
from typing import List, Optional

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.common import RejectsNullFields, SerialNumber
from app.services.serial_numbers import MAX_ITEMS_WITHOUT_SERIAL


# ── Component ──

class ComponentCreate(BaseModel):
    item_name: str = Field(..., min_length=1, max_length=100, description="Nama komponen")
    brand: str = Field(..., min_length=1, max_length=100, description="Merek")
    model: str = Field(..., min_length=1, max_length=100, description="Model")
    serial_number: Optional[str] = Field(None, max_length=100)
    procurement_year: int = Field(..., ge=2000, le=2100, description="Tahun Pengadaan")
    procurement_month: int = Field(..., ge=1, le=12, description="Bulan Pengadaan (1-12)")
    supplier: Optional[str] = Field(None, max_length=150)
    total_quantity: int = Field(..., gt=0, description="Jumlah total")
    has_serial_number: bool = Field(True, description="True: setiap barang wajib punya nomor seri")
    specifications: Optional[str] = Field(None, description="Spesifikasi teknis komponen")
    photo_url: Optional[str] = Field(None, max_length=500, description="URL absolut foto (localhost)")
    photo_path: Optional[str] = Field(None, max_length=500, description="Path absolut filesystem foto")
    division: str = Field(..., min_length=1, max_length=50, description="Divisi: Gempa Bumi, Tsunami, Percepatan Tanah")
    bmn_status: str = Field(default="BMN Pusat", max_length=50, description="Status BMN (default: BMN Pusat)")
    serial_numbers: Optional[List[Optional[SerialNumber]]] = Field(
        default_factory=list, description="Serial number untuk setiap barang fisik (sesuai quantity)"
    )
    notes: Optional[str] = None


class ItemSerialUpdate(BaseModel):
    """Mapping item id -> serial number for editing existing items."""
    id: int
    serial_number: Optional[str] = Field(None, max_length=100)


class ComponentUpdate(RejectsNullFields):
    NOT_NULL = ("item_name", "total_quantity", "procurement_month", "division", "bmn_status", "has_serial_number")

    item_name: Optional[str] = Field(None, min_length=1, max_length=100)
    brand: Optional[str] = Field(None, max_length=100)
    model: Optional[str] = Field(None, max_length=100)
    serial_number: Optional[str] = Field(None, max_length=100)
    procurement_year: Optional[int] = Field(None, ge=2000, le=2100)
    procurement_month: Optional[int] = Field(None, ge=1, le=12, description="Bulan Pengadaan (1-12)")
    supplier: Optional[str] = Field(None, max_length=150)
    total_quantity: Optional[int] = Field(None, gt=0)
    has_serial_number: Optional[bool] = None
    specifications: Optional[str] = Field(None, description="Spesifikasi teknis komponen")
    photo_url: Optional[str] = Field(None, max_length=500, description="URL absolut foto (localhost)")
    photo_path: Optional[str] = Field(None, max_length=500, description="Path absolut filesystem foto")
    division: Optional[str] = Field(None, max_length=50)
    bmn_status: Optional[str] = Field(None, max_length=50)
    notes: Optional[str] = None
    serial_numbers: Optional[List[Optional[SerialNumber]]] = Field(
        None, description="Serial number untuk barang baru (jika quantity bertambah)"
    )
    items: Optional[List[ItemSerialUpdate]] = Field(
        None, description="Update serial number barang yang sudah ada (by id)"
    )


class ComponentBrief(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    item_name: str
    brand: Optional[str] = None
    model: Optional[str] = None
    serial_number: Optional[str] = None
    total_quantity: int
    status: str = ""
    bmn_status: str = "BMN Pusat"


class ComponentResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    item_name: str
    brand: Optional[str] = None
    model: Optional[str] = None
    serial_number: Optional[str] = None
    procurement_year: Optional[int] = None
    procurement_month: Optional[int] = None
    supplier: Optional[str] = None
    total_quantity: int
    has_serial_number: bool = True
    specifications: str = ""
    photo_url: Optional[str] = None
    photo_path: Optional[str] = None
    division: str = ""
    bmn_status: str = "BMN Pusat"
    available_quantity: int = 0
    status: str = ""
    status_counts: dict[str, int] = Field(
        default_factory=dict,
        description="Per-status physical item counts (Available, Borrowed, Maintenance, Broken, ...)",
    )
    notes: Optional[str] = None
    items: list["ItemResponse"] = []


# ── Item (per barang fisik) ──

class ItemUpdate(BaseModel):
    serial_number: Optional[str] = Field(None, max_length=100, description="Serial number per barang")
    status_id: Optional[int] = Field(None, description="ID status baru (hanya Available/Broken yang diizinkan)")


class ItemResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    inventory_component_id: int
    serial_number: Optional[str] = None
    status: str = ""
    notes: Optional[str] = None


class ItemListResponse(BaseModel):
    """Schema response untuk daftar barang individual (dengan info unit)."""
    model_config = ConfigDict(from_attributes=True)

    id: int
    inventory_component_id: int
    serial_number: Optional[str] = None
    status: str = ""
    component_name: str = ""
    brand: Optional[str] = None
    division: str = ""
    has_serial_number: bool = True
    notes: Optional[str] = None


class AddItemsRequest(BaseModel):
    """Request body untuk menambah barang fisik ke unit yang sudah ada.

    Unit bernomor seri mengisi `serial_numbers`; unit tanpa nomor seri mengisi `quantity`.
    """
    serial_numbers: List[SerialNumber] = Field(default_factory=list, description="Nomor seri barang baru")
    quantity: Optional[int] = Field(
        None, ge=1, le=MAX_ITEMS_WITHOUT_SERIAL, description="Jumlah barang baru tanpa nomor seri"
    )
