"""MaintenanceRepository — query untuk tabel maintenance."""
from sqlalchemy import func, or_
from sqlalchemy.orm import Session, selectinload

from app.models.inventory_component import InventoryComponent
from app.models.inventory_item import InventoryItem
from app.models.maintenance import Maintenance
from app.models.maintenance_item import MaintenanceItem
from app.models.officer import Officer
from app.repositories.base import BaseRepository


def _apply_filters(query, *, component_id, status, start_date, end_date, search):
    """Filter yang sama untuk query data dan query hitung total."""
    if component_id:
        query = query.filter(Maintenance.inventory_component_id == component_id)
    if status:
        query = query.filter(Maintenance.status == status)
    if start_date:
        query = query.filter(Maintenance.start_date >= start_date)
    if end_date:
        query = query.filter(Maintenance.start_date <= end_date)
    if search:
        search_term = search.strip()
        query = (
            query
            .outerjoin(InventoryComponent, Maintenance.inventory_component_id == InventoryComponent.id)
            .outerjoin(Officer, Maintenance.officer_id == Officer.id)
            .outerjoin(MaintenanceItem, Maintenance.id == MaintenanceItem.maintenance_id)
            .outerjoin(InventoryItem, MaintenanceItem.inventory_item_id == InventoryItem.id)
            .filter(
                or_(
                    Maintenance.transaction_number.ilike(f"%{search_term}%"),
                    InventoryComponent.item_name.ilike(f"%{search_term}%"),
                    Officer.officer_name.ilike(f"%{search_term}%"),
                    InventoryItem.serial_number.ilike(f"%{search_term}%"),
                )
            )
        )
    return query


class MaintenanceRepository(BaseRepository[Maintenance]):
    def __init__(self):
        super().__init__(Maintenance)

    def get_with_details(self, db: Session, maintenance_id: int) -> Maintenance | None:
        """Satu pemeliharaan beserta barangnya (query tidak bertambah per barang)."""
        return (
            db.query(Maintenance)
            .options(
                selectinload(Maintenance.inventory_component).selectinload(InventoryComponent.status),
                selectinload(Maintenance.officer),
                selectinload(Maintenance.maintenance_items).selectinload(MaintenanceItem.inventory_item),
                selectinload(Maintenance.maintenance_items).selectinload(MaintenanceItem.previous_status),
            )
            .filter(Maintenance.id == maintenance_id)
            .first()
        )

    def get_by_component(self, db: Session, component_id: int, *, skip=0, limit=100) -> list[Maintenance]:
        return (
            db.query(Maintenance)
            .filter(Maintenance.inventory_component_id == component_id)
            .order_by(Maintenance.id.desc())
            .offset(skip).limit(limit).all()
        )

    def get_filtered(
        self, db: Session, *,
        component_id=None, status=None,
        start_date=None, end_date=None,
        search: str | None = None,
        skip=0, limit=100, order_dir="desc",
        **kwargs,
    ) -> list[Maintenance]:
        order_col = Maintenance.id.asc() if order_dir == "asc" else Maintenance.id.desc()
        # Eager-load all relations touched by MaintenanceService._to_response so the
        # list stays at a constant number of queries (no per-row follow-ups).
        query = (
            db.query(Maintenance)
            .options(
                selectinload(Maintenance.inventory_component).selectinload(InventoryComponent.status),
                selectinload(Maintenance.officer),
                selectinload(Maintenance.maintenance_items).selectinload(MaintenanceItem.inventory_item),
                selectinload(Maintenance.maintenance_items).selectinload(MaintenanceItem.previous_status),
            )
        )
        query = _apply_filters(
            query, component_id=component_id, status=status,
            start_date=start_date, end_date=end_date, search=search,
        )
        if search:
            query = query.distinct()  # join ke barang bisa menggandakan baris
        return query.order_by(order_col).offset(skip).limit(limit).all()

    def count_filtered(
        self, db: Session, *,
        component_id=None, status=None,
        start_date=None, end_date=None,
        search: str | None = None,
    ) -> int:
        query = _apply_filters(
            db.query(func.count(func.distinct(Maintenance.id))),
            component_id=component_id, status=status,
            start_date=start_date, end_date=end_date, search=search,
        )
        return query.scalar() or 0
