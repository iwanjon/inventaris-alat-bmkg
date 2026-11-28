"""Schema umum — response wrapper dan pagination."""
from typing import Annotated, Any, ClassVar, Generic, TypeVar

from pydantic import BaseModel, Field, StringConstraints, model_validator

T = TypeVar("T")

# Panjang kolom inventory_items.serial_number
SerialNumber = Annotated[str, StringConstraints(max_length=100)]


class RejectsNullFields(BaseModel):
    """Field pada NOT_NULL boleh tidak dikirim, tetapi tidak boleh dikirim bernilai null."""
    NOT_NULL: ClassVar[tuple[str, ...]] = ()

    @model_validator(mode="after")
    def _reject_explicit_null(self):
        empty = [name for name in self.NOT_NULL if name in self.model_fields_set and getattr(self, name) is None]
        if empty:
            raise ValueError(f"Field tidak boleh kosong (null): {', '.join(empty)}")
        return self


class ResponseWrapper(BaseModel):
    """Bungkus standar untuk semua response API."""
    status: str = "success"
    message: str = "OK"
    data: Any = None


class PaginationParams(BaseModel):
    """Parameter pagination untuk endpoint list."""
    page: int = Field(default=1, ge=1, description="Halaman saat ini")
    size: int = Field(default=10, ge=1, le=100, description="Jumlah data per halaman")

    @property
    def skip(self) -> int:
        return (self.page - 1) * self.size


class PaginationMeta(BaseModel):
    page: int
    size: int
    total: int
    total_pages: int
