"""Dashboard endpoint — statistik & grafik. (FR-30, FR-31, UR-11)"""
from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.api.v1.responses import success
from app.core.database import get_db
from app.services.dashboard_service import DashboardService

router = APIRouter(prefix="/api/v1/dashboard", tags=["Dashboard"])


@router.get("/summary")
def get_summary(
    year: int | None = Query(None, description="Tahun data (opsional)"),
    db: Session = Depends(get_db),
):
    """Ringkasan statistik inventaris — public. Dapat difilter per tahun pengadaan/peminjaman."""
    return success("Data dashboard berhasil diambil", DashboardService().get_summary(db, year))


@router.get("/charts")
def get_charts(
    year: int | None = Query(None, description="Tahun data (opsional)"),
    db: Session = Depends(get_db),
):
    """Data grafik — tren peminjaman per bulan, distribusi status, pengadaan per tahun — public."""
    return success("Data grafik berhasil diambil", DashboardService().get_charts(db, year))
