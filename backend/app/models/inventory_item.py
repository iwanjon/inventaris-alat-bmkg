from sqlalchemy import BigInteger, Column, DateTime, ForeignKey, String, Text
from sqlalchemy.orm import relationship

from app.core.database import Base


class InventoryItem(Base):
    """Tabel untuk tracking barang individual (per fisik, bukan per jenis)."""
    __tablename__ = "inventory_items"

    id = Column(BigInteger, primary_key=True, autoincrement=True)
    inventory_component_id = Column(BigInteger, ForeignKey("inventory_components.id"), nullable=False)
    serial_number = Column(String(100), nullable=True, comment="Serial number per barang fisik")
    status_id = Column(BigInteger, ForeignKey("inventory_status.id"), nullable=False, default=1)
    notes = Column(Text, nullable=True)
    deleted_at = Column(DateTime, nullable=True, comment="Timestamp saat item dihapus (soft delete)")

    component = relationship("InventoryComponent", back_populates="items", lazy="select")
    status = relationship("InventoryStatus", lazy="select")
    borrow_detail_items = relationship("BorrowDetailItem", back_populates="inventory_item", lazy="select")
    return_detail_items = relationship("ReturnDetailItem", back_populates="inventory_item", lazy="select")
    maintenance_items = relationship("MaintenanceItem", back_populates="inventory_item", lazy="select")
    status_history = relationship("ItemStatusHistory", back_populates="inventory_item", lazy="select")

    def __repr__(self):
        return f"<InventoryItem(id={self.id}, sn='{self.serial_number}')>"
