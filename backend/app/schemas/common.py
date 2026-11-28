"""Schema umum yang dipakai beberapa modul."""
from typing import Annotated, ClassVar

from pydantic import BaseModel, StringConstraints, model_validator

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
