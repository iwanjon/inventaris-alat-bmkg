"""Borrow endpoints — transaksi peminjaman inventaris. (FR-15 s.d FR-22, FR-27, FR-35)"""
from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile
from sqlalchemy.orm import Session

from app.api.v1.params import parse_optional_date
from app.api.v1.responses import paginated, pdf_attachment, success
from app.api.v1.signed_documents import discard_if_rejected, read_signed_document, store_signed_document
from app.core.database import get_db
from app.core.dependencies import get_current_admin_user, get_current_user
from app.core.documents import generate_borrow_document
from app.core.status_labels import status_label
from app.models.user import User
from app.schemas.borrow import ApprovalUpdate, BorrowTransactionCreate, BorrowTransactionUpdate, BulkDeleteRequest
from app.services.borrow_service import BorrowService
from app.services.transaction_snapshot_service import TransactionSnapshotService

router = APIRouter(prefix="/api/v1/borrow/transactions", tags=["Borrow Transactions"])


@router.get("")
def list_transactions(
    page: int = Query(1, ge=1),
    size: int = Query(10, ge=1, le=10000),
    start_date: str | None = Query(None, description="Filter tanggal awal (YYYY-MM-DD)"),
    end_date: str | None = Query(None, description="Filter tanggal akhir (YYYY-MM-DD)"),
    search: str | None = Query(None, description="Cari No. Transaksi atau Peminjam"),
    borrower_name: str | None = Query(None, description="Cari nama peminjam (legacy)"),
    status: str | None = Query(None, description="Pending / Borrowed / Returned / Cancelled"),
    order_dir: str = Query("desc", description="Urutan asc atau desc"),
    db: Session = Depends(get_db),
):
    """Daftar transaksi peminjaman — wajib login."""
    txs, total = BorrowService().get_transactions(
        db, current_user=None, page=page, size=size,
        start_date=parse_optional_date(start_date), end_date=parse_optional_date(end_date),
        search=search, borrower_name=borrower_name, status=status, order_dir=order_dir,
    )
    return paginated(
        "Daftar transaksi berhasil diambil", [tx.model_dump() for tx in txs],
        page=page, size=size, total=total,
    )


@router.post("", status_code=201)
def create_transaction(
    data: BorrowTransactionCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Buat transaksi peminjaman baru + validasi stok. Status awal: Menunggu."""
    tx = BorrowService().create_borrow(db, data, current_user)
    return success("Transaksi peminjaman berhasil dibuat", tx.model_dump())


@router.get("/{transaction_id}")
def get_transaction(
    transaction_id: int,
    db: Session = Depends(get_db),
):
    """Detail transaksi peminjaman beserta rincian komponen — wajib login."""
    tx = BorrowService().get_transaction_detail(db, transaction_id)
    return success("Data transaksi ditemukan", tx.model_dump())


@router.get("/{transaction_id}/snapshot")
def get_transaction_snapshot(
    transaction_id: int,
    db: Session = Depends(get_db),
):
    """Snapshot arsip transaksi peminjaman saat selesai/dibatalkan — wajib login."""
    snap = TransactionSnapshotService().get_snapshot(db, transaction_type="borrow", transaction_id=transaction_id)
    return success("Snapshot transaksi ditemukan", snap)


@router.put("/{transaction_id}/approve")
def approve_transaction(
    transaction_id: int,
    data: ApprovalUpdate | None = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_admin_user),
):
    """Approve peminjaman — Admin only. Status Menunggu → Dipinjam."""
    reason = data.reason if data else None
    tx = BorrowService().approve_borrow(db, transaction_id, current_user, reason)
    return success("Transaksi peminjaman berhasil disetujui", tx.model_dump())


@router.put("/{transaction_id}/reject")
def reject_transaction(
    transaction_id: int,
    data: ApprovalUpdate | None = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_admin_user),
):
    """Tolak peminjaman — Admin only. Status Pending → Cancelled."""
    reason = data.reason if data else None
    tx = BorrowService().reject_borrow(db, transaction_id, reason, current_user)
    return success("Transaksi peminjaman ditolak", tx.model_dump())


@router.put("/{transaction_id}/cancel")
def cancel_transaction(
    transaction_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_admin_user),
):
    """Batalkan transaksi peminjaman — Admin only. Status Borrowed → Cancelled."""
    tx = BorrowService().cancel_borrow(db, transaction_id, current_user)
    return success("Transaksi peminjaman dibatalkan", tx.model_dump())


@router.put("/{transaction_id}")
def update_transaction(
    transaction_id: int,
    data: BorrowTransactionUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_admin_user),
):
    """Update transaksi peminjaman — Admin only. Menunggu: full edit. Dipinjam: metadata saja."""
    tx = BorrowService().update_borrow(db, transaction_id, data, current_user)
    return success("Transaksi peminjaman berhasil diperbarui", tx.model_dump())


@router.delete("/bulk")
def bulk_delete_transactions(
    data: BulkDeleteRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_admin_user),
):
    """Hapus transaksi peminjaman secara massal — Admin only. Hanya status Menunggu."""
    result = BorrowService().bulk_delete_transactions(db, data.ids, current_user)
    return success(f"{result['deleted_count']} transaksi berhasil dihapus", result)


# ═══════════ DOKUMEN TANDA TANGAN ═══════════

@router.get("/{transaction_id}/document")
def download_document(
    transaction_id: int,
    db: Session = Depends(get_db),
):
    """Download dokumen verifikasi (BAST) peminjaman dalam bentuk PDF — public."""
    tx = BorrowService().repo.get_with_details(db, transaction_id)
    if not tx:
        raise HTTPException(status_code=404, detail="Transaksi tidak ditemukan")

    return pdf_attachment(generate_borrow_document(tx), f"peminjaman_{transaction_id}.pdf")


@router.post("/{transaction_id}/document")
def upload_signed_document(
    transaction_id: int,
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
):
    """Upload dokumen yang sudah ditandatangani — publik (tanpa login). Hanya untuk transaksi status Menunggu."""
    contents, ext = read_signed_document(file)

    # Ambil transaksi untuk cek status SEBELUM menulis file
    service = BorrowService()
    tx = service.get_transaction_detail(db, transaction_id)
    if tx.status != "Pending":
        raise HTTPException(status_code=400, detail=f"Upload dokumen hanya bisa dilakukan saat status Menunggu. Status saat ini: {status_label(tx.status)}.")

    doc_path = store_signed_document(contents, ext)
    with discard_if_rejected(doc_path):
        tx = service.upload_signed_document_public(db, transaction_id, doc_path)
    return success("Dokumen tertandatangan berhasil diupload", tx.model_dump())
