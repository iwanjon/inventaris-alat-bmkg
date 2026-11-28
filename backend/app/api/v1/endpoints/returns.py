"""Returns endpoints — pengembalian inventaris. (FR-23 s.d FR-27, UR-07)"""
from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile
from sqlalchemy.orm import Session

from app.api.v1.params import parse_optional_date
from app.api.v1.responses import paginated, pdf_attachment, success
from app.api.v1.signed_documents import discard_if_rejected, read_signed_document, store_signed_document
from app.core.database import get_db
from app.core.dependencies import get_current_admin_user, get_current_user
from app.core.documents import generate_return_document
from app.core.status_labels import status_label
from app.models.user import User
from app.schemas.return_ import ReturnCreate, ReturnUpdate
from app.services.return_service import ReturnService
from app.services.transaction_snapshot_service import TransactionSnapshotService

router = APIRouter(prefix="/api/v1/returns", tags=["Returns"])


@router.get("")
def list_returns(
    page: int = Query(1, ge=1),
    size: int = Query(10, ge=1, le=10000),
    start_date: str | None = Query(None, description="Filter tanggal awal"),
    end_date: str | None = Query(None, description="Filter tanggal akhir"),
    search: str | None = Query(None, description="Cari No. Transaksi, No. Pinjam, Peminjam, atau Diterima Oleh"),
    order_dir: str = Query("desc", description="Urutan asc atau desc"),
    db: Session = Depends(get_db),
):
    rets, total = ReturnService().get_returns(
        db, page=page, size=size,
        start_date=parse_optional_date(start_date), end_date=parse_optional_date(end_date),
        search=search, order_dir=order_dir,
    )
    return paginated(
        "Daftar pengembalian berhasil diambil", [r.model_dump() for r in rets],
        page=page, size=size, total=total,
    )


@router.post("", status_code=201)
def create_return(
    data: ReturnCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_admin_user),
):
    """Proses pengembalian — update status per SN, status komponen otomatis. Admin only."""
    ret = ReturnService().create_return(db, data, current_user)
    return success("Pengembalian berhasil diproses", ret.model_dump())


@router.get("/{return_id}")
def get_return(
    return_id: int,
    db: Session = Depends(get_db),
):
    ret = ReturnService().get_return_detail(db, return_id)
    return success("Data pengembalian ditemukan", ret.model_dump())


@router.get("/{return_id}/snapshot")
def get_return_snapshot(
    return_id: int,
    db: Session = Depends(get_db),
):
    """Snapshot arsip transaksi pengembalian saat selesai/dibatalkan — wajib login."""
    snap = TransactionSnapshotService().get_snapshot(db, transaction_type="return", transaction_id=return_id)
    return success("Snapshot pengembalian ditemukan", snap)


# ═══════════ DOKUMEN TANDA TANGAN ═══════════

@router.get("/{return_id}/document")
def download_document(
    return_id: int,
    db: Session = Depends(get_db),
):
    """Download dokumen verifikasi (BAST) pengembalian dalam bentuk PDF — public."""
    ret = ReturnService().repo.get_with_details(db, return_id)
    if not ret:
        raise HTTPException(status_code=404, detail="Data pengembalian tidak ditemukan")

    return pdf_attachment(generate_return_document(ret), f"pengembalian_{return_id}.pdf")


@router.post("/{return_id}/document")
def upload_signed_document(
    return_id: int,
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Upload dokumen pengembalian yang sudah ditandatangani. Wajib login. Hanya untuk status Menunggu."""
    contents, ext = read_signed_document(file)

    # Ambil data pengembalian untuk cek status SEBELUM menulis file
    service = ReturnService()
    ret = service.get_return_detail(db, return_id)
    if ret.status != "Pending":
        raise HTTPException(status_code=400, detail=f"Upload dokumen hanya bisa dilakukan saat status Menunggu. Status saat ini: {status_label(ret.status)}.")

    doc_path = store_signed_document(contents, ext)
    with discard_if_rejected(doc_path):
        ret = service.upload_signed_document(db, return_id, doc_path, current_user)
    return success("Dokumen tertandatangan berhasil diupload", ret.model_dump())


# ═══════════ VERIFIKASI ═══════════

@router.put("/{return_id}/verify")
def verify_return(
    return_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_admin_user),
):
    """Admin memverifikasi pengembalian — ubah status menjadi Selesai."""
    ret = ReturnService().verify_return(db, return_id, current_user)
    return success("Pengembalian berhasil diverifikasi", ret.model_dump())


@router.put("/{return_id}/reject")
def reject_return(
    return_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_admin_user),
):
    """Admin menolak pengembalian — batalkan return, peminjaman tetap Dipinjam."""
    ret = ReturnService().reject_return(db, return_id, current_user)
    return success("Pengembalian ditolak", ret.model_dump())


# ═══════════ UPDATE ═══════════

@router.put("/{return_id}")
def update_return(
    return_id: int,
    data: ReturnUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_admin_user),
):
    """Update pengembalian — Admin only. Hanya status 'Menunggu'."""
    ret = ReturnService().update_return(db, return_id, data, current_user)
    return success("Pengembalian berhasil diperbarui", ret.model_dump())


# ═══════════ DELETE ═══════════

@router.delete("/{return_id}")
def delete_return(
    return_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_admin_user),
):
    """Hapus pengembalian — Admin only. Hanya status 'Menunggu'."""
    return ReturnService().delete_return(db, return_id, current_user)
