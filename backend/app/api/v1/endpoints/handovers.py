"""Handover endpoints — pelimpahan inventaris ke UPT."""
from datetime import date

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile
from sqlalchemy.orm import Session

from app.api.v1.responses import paginated, pdf_attachment, success
from app.api.v1.signed_documents import discard_if_rejected, read_signed_document, store_signed_document
from app.core.database import get_db
from app.core.dependencies import get_current_admin_user
from app.core.documents import generate_handover_document
from app.models.handover import Handover
from app.models.user import User
from app.schemas.handover import HandoverCreate, HandoverUpdate
from app.services.handover_service import HandoverService
from app.services.transaction_snapshot_service import TransactionSnapshotService

router = APIRouter(prefix="/api/v1/handovers", tags=["Handovers"])


@router.get("")
def list_handovers(
    page: int = Query(1, ge=1),
    size: int = Query(10, ge=1, le=10000),
    search: str | None = Query(None, description="Cari No. Transaksi atau UPT penerima"),
    status: str | None = Query(None, description="Draft / Transferred / Cancelled"),
    start_date: date | None = Query(None, description="Filter tanggal mulai"),
    end_date: date | None = Query(None, description="Filter tanggal selesai"),
    order_dir: str = Query("desc", description="Urutan asc atau desc"),
    db: Session = Depends(get_db),
):
    """Daftar transaksi pelimpahan — wajib login."""
    handovers, total = HandoverService().get_handovers(
        db, page=page, size=size, search=search, status=status,
        start_date=start_date, end_date=end_date, order_dir=order_dir,
    )
    return paginated(
        "Daftar pelimpahan berhasil diambil", [h.model_dump() for h in handovers],
        page=page, size=size, total=total,
    )


@router.post("", status_code=201)
def create_handover(
    data: HandoverCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_admin_user),
):
    """Buat pelimpahan baru — Admin only. Status awal: Draft."""
    h = HandoverService().create_handover(db, data, current_user)
    return success("Pelimpahan berhasil dibuat", h.model_dump())


@router.get("/{handover_id}")
def get_handover(
    handover_id: int,
    db: Session = Depends(get_db),
):
    """Detail transaksi pelimpahan — wajib login."""
    h = HandoverService().get_handover_detail(db, handover_id)
    return success("Data pelimpahan ditemukan", h.model_dump())


@router.get("/{handover_id}/snapshot")
def get_handover_snapshot(
    handover_id: int,
    db: Session = Depends(get_db),
):
    """Snapshot arsip transaksi pelimpahan saat selesai/dibatalkan — wajib login."""
    snap = TransactionSnapshotService().get_snapshot(db, transaction_type="handover", transaction_id=handover_id)
    return success("Snapshot pelimpahan ditemukan", snap)


@router.put("/{handover_id}/complete")
def complete_handover(
    handover_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_admin_user),
):
    """Selesaikan pelimpahan — Admin only. Draft → Transferred."""
    h = HandoverService().complete_handover(db, handover_id, current_user)
    return success("Pelimpahan berhasil diselesaikan", h.model_dump())


@router.put("/{handover_id}/cancel")
def cancel_handover(
    handover_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_admin_user),
):
    """Batalkan pelimpahan — Admin only. Draft → Cancelled."""
    h = HandoverService().cancel_handover(db, handover_id, current_user)
    return success("Pelimpahan dibatalkan", h.model_dump())


# ═══════════ DOKUMEN ═══════════

@router.get("/{handover_id}/document")
def download_document(
    handover_id: int,
    db: Session = Depends(get_db),
):
    """Download dokumen BAST PDF pelimpahan — public."""
    h = db.query(Handover).filter(Handover.id == handover_id).first()
    if not h:
        raise HTTPException(status_code=404, detail="Data pelimpahan tidak ditemukan")

    return pdf_attachment(generate_handover_document(h), f"BAST_Pelimpahan_{handover_id}.pdf")


@router.post("/{handover_id}/document")
def upload_signed_document(
    handover_id: int,
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
):
    """Upload dokumen pelimpahan — publik (tanpa login). Hanya saat status Draft."""
    contents, ext = read_signed_document(file)

    # Ambil data pelimpahan untuk cek status SEBELUM menulis file
    service = HandoverService()
    h = service.get_handover_detail(db, handover_id)
    if h.status != "Draft":
        raise HTTPException(status_code=400, detail=f"Upload dokumen hanya bisa saat status Draft. Status saat ini: {h.status}.")

    doc_path = store_signed_document(contents, ext)
    with discard_if_rejected(doc_path):
        h = service.upload_signed_document_public(db, handover_id, doc_path)
    return success("Dokumen pelimpahan berhasil diupload", h.model_dump())


# ═══════════ UPDATE ═══════════

@router.put("/{handover_id}")
def update_handover(
    handover_id: int,
    data: HandoverUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_admin_user),
):
    """Update pelimpahan — Admin only. Hanya status Draft."""
    h = HandoverService().update_handover(db, handover_id, data, current_user)
    return success("Pelimpahan berhasil diperbarui", h.model_dump())


# ═══════════ DELETE ═══════════

@router.delete("/{handover_id}")
def delete_handover(
    handover_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_admin_user),
):
    """Hapus pelimpahan — Admin only. Hanya status Draft."""
    return HandoverService().delete_handover(db, handover_id, current_user)
