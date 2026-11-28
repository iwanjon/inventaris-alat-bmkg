from sqlalchemy import BigInteger, Column, Date, ForeignKey, Integer, String, Text
from sqlalchemy.orm import relationship

from app.core.database import Base


class Maintenance(Base):
    __tablename__ = "maintenance"

    id = Column(BigInteger, primary_key=True, autoincrement=True)
    transaction_number = Column(String(20), unique=True, nullable=True, comment="Nomor transaksi pemeliharaan PM-YYYYMMDDNNN")
    daily_sequence = Column(Integer, nullable=True, comment="Nomor urut transaksi harian")
    inventory_component_id = Column(BigInteger, ForeignKey("inventory_components.id"), nullable=False)
    officer_id = Column(BigInteger, ForeignKey("officers.id", ondelete="SET NULL"), nullable=True,
                        comment="ID petugas yang melakukan pemeliharaan")
    start_date = Column(Date, nullable=False)
    end_date = Column(Date)
    description = Column(Text)
    status = Column(String(50), nullable=False)

    inventory_component = relationship("InventoryComponent", back_populates="maintenance_records", lazy="select")
    officer = relationship("Officer", lazy="select")
    maintenance_items = relationship("MaintenanceItem", back_populates="maintenance", lazy="select", cascade="all, delete-orphan")

    def __repr__(self):
        return f"<Maintenance(id={self.id}, status='{self.status}')>"