"""Endpoints REST API untuk Notifikasi Email & Alert Tenggat Peminjaman."""
import asyncio
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session, joinedload

from app.api.v1.responses import paginated, success
from app.core.config import settings
from app.core.database import get_db
from app.core.dependencies import get_current_admin_user
from app.core.locking import exclusive_lock
from app.core.scheduler import DUE_REMINDER_LOCK, reminder_scheduler_running
from app.models.borrow_transaction import BorrowTransaction
from app.models.email_notification_log import EmailNotificationLog
from app.models.user import User
from app.services.reminder_service import (
    scan_and_send_due_reminders,
    send_single_transaction_alert,
    test_smtp_connection,
)

router = APIRouter(prefix="/api/v1/reminders", tags=["Reminders & Email Alerts"])

# Lama tombol cek manual menunggu pemindaian lain selesai (detik)
MANUAL_CHECK_WAIT_SECONDS = 60


class TestSmtpRequest(BaseModel):
    to_email: Optional[str] = Field(None, max_length=100)


def _mask_password(password: str) -> str | None:
    """Samarkan password SMTP: tampilkan 4 karakter terakhir, None jika kosong."""
    if not password:
        return None
    if len(password) >= 4:
        return "*" * 12 + password[-4:]
    return "*" * 8


def _serialize_email_log(log: EmailNotificationLog) -> dict:
    """Ubah ORM EmailNotificationLog menjadi dict respons."""
    tx = log.borrow_transaction
    return {
        "id": log.id,
        "transaction_id": log.transaction_id,
        "transaction_number": tx.transaction_number if tx else None,
        "borrower_name": tx.borrower.borrower_name if (tx and tx.borrower) else None,
        "admin_user_id": log.admin_user_id,
        "recipient_email": log.recipient_email,
        "notification_type": log.notification_type,
        "subject": log.subject,
        "status": log.status,
        "error_message": log.error_message,
        "sent_at": log.sent_at.isoformat() if log.sent_at else None,
    }


@router.get("/status")
def get_email_reminder_status(
    current_user: User = Depends(get_current_admin_user),
):
    """Melihat status konfigurasi SMTP dan scheduler background task."""
    return {
        "status": "success",
        "data": {
            "smtp_enabled": settings.SMTP_ENABLED,
            "smtp_host": settings.SMTP_HOST,
            "smtp_port": settings.SMTP_PORT,
            "smtp_user": settings.SMTP_USER,
            "smtp_from_email": settings.SMTP_FROM_EMAIL or settings.SMTP_USER,
            "smtp_from_name": settings.SMTP_FROM_NAME,
            "has_password": bool(settings.SMTP_PASSWORD),
            "masked_password": _mask_password(settings.SMTP_PASSWORD),
            "cron_schedule": f"{settings.EMAIL_REMINDER_CRON_HOUR:02d}:{settings.EMAIL_REMINDER_CRON_MINUTE:02d} WIB",
            "scheduler_running": reminder_scheduler_running(),
        },
    }


# Endpoint email sengaja `def` biasa: FastAPI menjalankannya di thread terpisah,
# sehingga query database dan pengiriman SMTP tidak memblokir request lain.

@router.post("/test-smtp")
def test_smtp_endpoint(
    req: TestSmtpRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_admin_user),
):
    """Menguji koneksi SMTP dengan mengirimkan email uji coba ke alamat email admin."""
    target_email = req.to_email or current_user.email
    if not target_email:
        raise HTTPException(
            status_code=400,
            detail="Alamat email tujuan pengujian belum ditentukan dan akun admin ini belum memiliki email.",
        )

    result = asyncio.run(test_smtp_connection(
        to_email=str(target_email),
        db=db,
        admin_user_id=current_user.id,
    ))

    if not result["success"]:
        raise HTTPException(status_code=500, detail=result["message"])

    return success(result["message"], result)


@router.post("/trigger-check")
def trigger_due_check_endpoint(
    force: bool = Query(False, description="Kirim ulang email meski sudah pernah terkirim hari ini"),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_admin_user),
):
    """Memicu pemindaian seluruh transaksi peminjaman (H-2, Hari-H, Overdue) dan mengirimkan alert ke admin secara instan."""
    # Menunggu pemindaian lain selesai agar email yang sama tidak terkirim dua kali
    with exclusive_lock(DUE_REMINDER_LOCK, wait_seconds=MANUAL_CHECK_WAIT_SECONDS) as acquired:
        if not acquired:
            raise HTTPException(
                status_code=409,
                detail="Pengecekan pengingat lain masih berjalan. Coba lagi beberapa saat lagi.",
            )
        result = asyncio.run(scan_and_send_due_reminders(db=db, force=force))
    return success("Pengecekan dan pengiriman alert tenggat selesai dieksekusi.", result)


@router.post("/send-transaction/{transaction_id}")
def send_transaction_alert_endpoint(
    transaction_id: int,
    notification_type: str = Query("manual", max_length=50, description="h_minus_2 / due_date / overdue / manual"),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_admin_user),
):
    """Mengirim email alert untuk transaksi peminjaman tertentu ke Admin."""
    result = asyncio.run(send_single_transaction_alert(
        db=db,
        transaction_id=transaction_id,
        notification_type=notification_type,
        specific_admin_id=None,
    ))
    if not result["success"]:
        raise HTTPException(status_code=400, detail=result["message"])

    return success(result["message"], result)


@router.get("/logs")
def list_email_logs_endpoint(
    page: int = Query(1, ge=1, description="Halaman"),
    size: int = Query(20, ge=1, le=100, description="Jumlah per halaman"),
    notification_type: Optional[str] = Query(None, description="Filter jenis notifikasi"),
    status: Optional[str] = Query(None, description="Filter status success/failed"),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_admin_user),
):
    """Melihat daftar riwayat notifikasi email yang telah dikirim ke Admin."""
    query = db.query(EmailNotificationLog)

    if notification_type:
        query = query.filter(EmailNotificationLog.notification_type == notification_type)
    if status:
        query = query.filter(EmailNotificationLog.status == status)

    total = query.count()
    logs = (
        query.options(
            joinedload(EmailNotificationLog.borrow_transaction).joinedload(BorrowTransaction.borrower)
        )
        .order_by(EmailNotificationLog.sent_at.desc(), EmailNotificationLog.id.desc())
        .offset((page - 1) * size)
        .limit(size)
        .all()
    )

    return paginated(
        "Riwayat log email berhasil diambil", [_serialize_email_log(log) for log in logs],
        page=page, size=size, total=total,
    )
