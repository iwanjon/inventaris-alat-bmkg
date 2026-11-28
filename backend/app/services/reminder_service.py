"""Layanan Bisnis Pengingat Email & Alert Tenggat Peminjaman (Khusus Admin BMKG)."""
import asyncio
import json
from datetime import date, datetime, time, timedelta
from pathlib import Path

import jinja2
from sqlalchemy.orm import Session, selectinload

from app.core.config import settings
from app.core.constants import MONTHS_ID, BorrowStatus
from app.core.logging_config import get_logger
from app.core.mail import send_email_async
from app.models.borrow_detail import BorrowDetail
from app.models.borrow_detail_item import BorrowDetailItem
from app.models.borrow_transaction import BorrowTransaction
from app.models.email_notification_log import EmailNotificationLog
from app.models.role import Role
from app.models.user import User
from app.services.activity_log_service import ActivityLogService

logger = get_logger()

TEMPLATE_DIR = Path(__file__).resolve().parent.parent / "templates" / "emails"
jinja_env = jinja2.Environment(
    loader=jinja2.FileSystemLoader(str(TEMPLATE_DIR)),
    autoescape=jinja2.select_autoescape(["html", "xml"]),
)

# Status transaksi yang dianggap masih dipinjam ("Dipinjam" = data lama)
ACTIVE_BORROW_STATUSES = [BorrowStatus.BORROWED, "Dipinjam"]

# Selisih hari ke jatuh tempo untuk pengingat awal
EARLY_REMINDER_DAYS = 2


def get_active_admin_users(db: Session) -> list[User]:
    """Mengambil semua pengguna aktif ber-role 'Admin' yang memiliki email valid."""
    return (
        db.query(User)
        .join(Role, User.role_id == Role.id)
        .filter(
            Role.role_name.ilike("%admin%"),
            User.is_active == True,
            User.email.isnot(None),
            User.email != "",
        )
        .all()
    )


def _to_json(data: dict) -> str:
    """Teks JSON untuk kolom extra_data log aktivitas (aman dari tanda kutip)."""
    return json.dumps(data, ensure_ascii=False)


def format_date_id(dt: date | datetime | None) -> str:
    """Format tanggal Indonesia (DD MMMM YYYY)."""
    if not dt:
        return "-"
    return f"{dt.day} {MONTHS_ID[dt.month - 1]} {dt.year}"


# ═══════════ ISI EMAIL ═══════════

def _describe_notification(transaction: BorrowTransaction, notification_type: str) -> dict:
    """Badge, subjek, dan pesan sesuai tipe notifikasi atau jarak ke jatuh tempo."""
    days_diff = (transaction.expected_return_date - date.today()).days
    number = transaction.transaction_number

    def borrower_name() -> str:
        return transaction.borrower.borrower_name if transaction.borrower else "Peminjam"

    if notification_type == "h_minus_2" or days_diff == EARLY_REMINDER_DAYS:
        return {
            "badge_text": "🟡 PERINGATAN H-2 TENGGAT WAKTU",
            "badge_class": "badge-h2",
            "headline": f"Peringatan H-2: Peminjaman {number or 'Alat'} Segera Jatuh Tempo",
            "subject": f"[PERINGATAN H-2] Tenggat Peminjaman {number or ''} ({borrower_name()})",
            "status_days_desc": "Jatuh tempo dalam 2 hari lagi",
            "action_note": "Mohon konfirmasi atau ingatkan peminjam untuk mempersiapkan pengembalian alat sesuai jadwal yang disepakati.",
        }

    if notification_type == "due_date" or days_diff == 0:
        return {
            "badge_text": "🔵 JATUH TEMPO HARI INI",
            "badge_class": "badge-due",
            "headline": f"Pemberitahuan: Peminjaman {number or 'Alat'} Jatuh Tempo Hari Ini",
            "subject": f"[JATUH TEMPO HARI INI] Peminjaman {number or ''} ({borrower_name()})",
            "status_days_desc": "Jatuh tempo HARI INI",
            "action_note": "Harap tunggu konfirmasi kedatangan peminjam untuk proses serah terima pengembalian dan pengecekan fisik kondisi alat.",
        }

    if notification_type == "overdue" or days_diff < 0:
        overdue_days = abs(days_diff)
        return {
            "badge_text": f"🔴 TERLAMBAT {overdue_days} HARI",
            "badge_class": "badge-overdue",
            "headline": f"PERINGATAN KETERLAMBATAN: Peminjaman {number or 'Alat'} Melewati Batas Waktu",
            "subject": f"[TERLAMBAT {overdue_days} HARI] Peminjaman {number or ''} ({borrower_name()})",
            "status_days_desc": f"Terlambat {overdue_days} hari dari jadwal",
            "action_note": "PENTING: Alat belum dikembalikan melewati batas waktu. Segera hubungi peminjam melalui nomor kontak yang tertera untuk meminta pengembalian atau perpanjangan resmi.",
        }

    return {
        "badge_text": "🟣 NOTIFIKASI PEMINJAMAN ALAT",
        "badge_class": "badge-manual",
        "headline": f"Informasi Status Peminjaman {number or 'Alat'}",
        "subject": f"[INFO INVENTARIS] Peminjaman {number or ''} - {borrower_name()}",
        "status_days_desc": f"Batas: {format_date_id(transaction.expected_return_date)}",
        "action_note": "Informasi peminjaman alat BMKG untuk pemantauan sirkulasi inventaris.",
    }


def _build_item_rows(transaction: BorrowTransaction) -> list[dict]:
    """Rincian barang fisik dan serial number untuk tabel di email."""
    rows = []
    for idx, detail in enumerate(transaction.borrow_details, start=1):
        comp = detail.inventory_component
        comp_name = comp.item_name if comp else "Alat/Komponen"

        specs = f"{comp.brand or ''} {comp.model or ''}".strip() if comp else ""
        if comp and comp.division:
            specs = f"[{comp.division}] {specs}" if specs else f"[{comp.division}]"

        # Kumpulkan SN dari borrow_detail_items
        serial_numbers = [
            detail_item.inventory_item.serial_number
            for detail_item in detail.borrow_detail_items
            if detail_item.inventory_item and detail_item.inventory_item.serial_number
        ]

        rows.append({
            "loop_index": idx,
            "name": comp_name,
            "specs": specs,
            "serial_numbers": serial_numbers,
            "quantity": detail.quantity or len(serial_numbers) or 1,
        })
    return rows


def prepare_alert_email_content(
    transaction: BorrowTransaction,
    notification_type: str,
    admin_user: User,
) -> tuple[str, str]:
    """Menyiapkan subjek dan konten HTML email alert peminjaman untuk Admin."""
    description = _describe_notification(transaction, notification_type)
    subject = description.pop("subject")
    items = _build_item_rows(transaction)
    borrower = transaction.borrower

    template = jinja_env.get_template("admin_borrow_alert.html")
    html_content = template.render(
        **description,
        email_title=subject,
        admin_name=admin_user.full_name or admin_user.username,
        transaction_number=transaction.transaction_number or f"PJ-{transaction.id}",
        borrower_name=borrower.borrower_name if borrower else "-",
        borrower_institution=(borrower.institution if borrower else None) or "-",
        borrower_phone=(borrower.phone if borrower else None) or "-",
        borrower_email=(borrower.email if borrower else None) or None,
        borrow_date=format_date_id(transaction.borrow_date),
        expected_return_date=format_date_id(transaction.expected_return_date),
        officer_name=transaction.officer.officer_name if transaction.officer else "Petugas BMKG",
        purpose=transaction.purpose or transaction.item_description or "-",
        items=items,
        total_items=sum(item["quantity"] for item in items),
        generated_at=datetime.now().strftime("%d-%m-%Y %H:%M:%S"),
    )

    return subject, html_content


# ═══════════ PENGIRIMAN ═══════════

def _save_email_log(
    db: Session, *, transaction_id: int | None, admin_user_id: int | None,
    recipient_email: str, notification_type: str, subject: str,
    success: bool, error: str | None,
) -> EmailNotificationLog:
    """Simpan hasil pengiriman ke tabel email_notification_logs (commit)."""
    log_entry = EmailNotificationLog(
        transaction_id=transaction_id,
        admin_user_id=admin_user_id,
        recipient_email=recipient_email,
        notification_type=notification_type,
        subject=subject[:EmailNotificationLog.subject.type.length],
        status="success" if success else "failed",
        error_message=error,
    )
    db.add(log_entry)
    db.commit()
    return log_entry


async def _send_alert(
    db: Session, transaction: BorrowTransaction, admin: User, notification_type: str,
) -> tuple[bool, str | None]:
    """Kirim satu alert ke satu admin dan catat hasilnya. Return (sukses, error)."""
    subject, html_content = prepare_alert_email_content(transaction, notification_type, admin)
    success, error = await send_email_async(
        to_email=admin.email,
        subject=subject,
        html_content=html_content,
    )
    _save_email_log(
        db, transaction_id=transaction.id, admin_user_id=admin.id,
        recipient_email=admin.email, notification_type=notification_type,
        subject=subject, success=success, error=error,
    )
    return success, error


def _log_alert_activity(
    db: Session, transaction: BorrowTransaction, admin: User, notification_type: str,
    success: bool, error: str | None,
) -> None:
    """Catat hasil pengiriman alert manual ke log aktivitas sistem."""
    prefix = "Mengirim" if success else "Gagal mengirim"
    result = {"status": "success"} if success else {"error": error}
    ActivityLogService().log(
        db,
        user_id=admin.id,
        activity=f"{prefix} notifikasi email alert peminjaman {transaction.transaction_number or ''} ke {admin.email}",
        reference_table="borrow_transactions",
        reference_id=transaction.id,
        reference_path=f"/borrow/transactions/{transaction.id}",
        extra_data=_to_json({"recipient": admin.email, "type": notification_type, **result}),
    )


async def send_single_transaction_alert(
    db: Session,
    transaction_id: int,
    notification_type: str = "manual",
    specific_admin_id: int | None = None,
) -> dict:
    """Mengirim alert/notifikasi untuk 1 transaksi peminjaman tertentu ke Admin (Hanya untuk status Dipinjam)."""
    db.expire_on_commit = False
    transaction = db.query(BorrowTransaction).filter(BorrowTransaction.id == transaction_id).first()
    if not transaction:
        return {"success": False, "message": f"Transaksi peminjaman ID {transaction_id} tidak ditemukan."}

    if transaction.status not in ACTIVE_BORROW_STATUSES:
        return {
            "success": False,
            "message": f"Peringatan email hanya dapat dikirim untuk transaksi yang berstatus 'Dipinjam' (status saat ini: {transaction.status}).",
        }

    # Ambil penerima admin
    if specific_admin_id:
        admins = db.query(User).filter(User.id == specific_admin_id, User.is_active == True).all()
    else:
        admins = get_active_admin_users(db)

    if not admins:
        return {
            "success": False,
            "message": "Tidak ada akun Admin aktif yang memiliki alamat email di database.",
        }

    sent_count = 0
    errors = []

    for admin in admins:
        if not admin.email:
            continue

        success, err = await _send_alert(db, transaction, admin, notification_type)
        if success:
            sent_count += 1
        else:
            errors.append(f"{admin.email}: {err}")
        _log_alert_activity(db, transaction, admin, notification_type, success, err)

    if sent_count > 0:
        return {
            "success": True,
            "message": f"Berhasil mengirim email alert ke {sent_count} admin.",
            "sent_count": sent_count,
            "errors": errors if errors else None,
        }
    return {
        "success": False,
        "message": f"Gagal mengirim email: {'; '.join(errors)}",
        "errors": errors,
    }


def _due_notification_type(days_diff: int) -> str | None:
    """Tipe pengingat otomatis, atau None jika belum perlu dikirim."""
    if days_diff == EARLY_REMINDER_DAYS:
        return "h_minus_2"
    if days_diff == 0:
        return "due_date"
    if days_diff < 0:
        return "overdue"
    return None


def _sent_today(db: Session, today: date) -> set[tuple[int, int, str]]:
    """(transaksi, admin, tipe) yang sudah berhasil dikirim hari ini, dalam satu query."""
    start = datetime.combine(today, time.min)
    rows = (
        db.query(
            EmailNotificationLog.transaction_id,
            EmailNotificationLog.admin_user_id,
            EmailNotificationLog.notification_type,
        )
        .filter(
            EmailNotificationLog.sent_at >= start,
            EmailNotificationLog.sent_at < start + timedelta(days=1),
            EmailNotificationLog.status == "success",
            EmailNotificationLog.transaction_id.isnot(None),
        )
        .all()
    )
    return {tuple(row) for row in rows}


async def _send_all(db: Session, alerts: list[tuple[BorrowTransaction, User, str]]) -> list[tuple[bool, str | None]]:
    """Kirim banyak alert, beberapa sekaligus. Hasil sesuai urutan `alerts`.

    Isi email disusun dan hasilnya dicatat satu per satu (session database tidak
    boleh dipakai bersamaan); hanya pengiriman SMTP yang berjalan paralel. Setiap
    hasil langsung disimpan, agar email terkirim tidak terkirim ulang jika proses terhenti.
    """
    slots = asyncio.Semaphore(max(1, settings.REMINDER_CONCURRENCY))
    results: list[tuple[bool, str | None]] = [(False, None)] * len(alerts)

    async def deliver(index: int, transaction: BorrowTransaction, admin: User, notification_type: str):
        async with slots:
            subject, html_content = prepare_alert_email_content(transaction, notification_type, admin)
            success, error = await send_email_async(to_email=admin.email, subject=subject, html_content=html_content)
            _save_email_log(
                db, transaction_id=transaction.id, admin_user_id=admin.id,
                recipient_email=admin.email, notification_type=notification_type,
                subject=subject, success=success, error=error,
            )
            results[index] = (success, error)

    await asyncio.gather(*(deliver(i, *alert) for i, alert in enumerate(alerts)))
    return results


async def scan_and_send_due_reminders(db: Session, force: bool = False) -> dict:
    """Memindai seluruh peminjaman berstatus Dipinjam (Borrowed) dan mengirimkan alert ke Admin jika mendekati atau melewati jatuh tempo."""
    # Menyimpan log email tidak boleh membuat seluruh data dimuat ulang dari database
    db.expire_on_commit = False
    today = date.today()
    admins = get_active_admin_users(db)

    if not admins:
        logger.warning("Cron reminder: Tidak ada akun Admin dengan email terdaftar di database.")
        return {
            "success": False,
            "message": "Tidak ada akun Admin dengan email aktif untuk menerima notifikasi.",
            "processed_transactions": 0,
            "emails_sent": 0,
        }

    # Hanya ambil transaksi yang sedang aktif dipinjam (Borrowed / Dipinjam)
    active_transactions = (
        db.query(BorrowTransaction)
        .options(
            selectinload(BorrowTransaction.borrower),
            selectinload(BorrowTransaction.officer),
            selectinload(BorrowTransaction.borrow_details).selectinload(BorrowDetail.inventory_component),
            selectinload(BorrowTransaction.borrow_details)
            .selectinload(BorrowDetail.borrow_detail_items)
            .selectinload(BorrowDetailItem.inventory_item),
        )
        .filter(BorrowTransaction.status.in_(ACTIVE_BORROW_STATUSES))
        .all()
    )

    processed_count = 0
    skipped_count = 0
    already_sent = set() if force else _sent_today(db, today)
    alerts: list[tuple[BorrowTransaction, User, str]] = []

    for tx in active_transactions:
        notif_type = _due_notification_type((tx.expected_return_date - today).days)
        if notif_type is None:
            continue  # Belum masuk kategori pengingat (misal > 2 hari)

        processed_count += 1

        for admin in admins:
            if not admin.email:
                continue
            if (tx.id, admin.id, notif_type) in already_sent:
                skipped_count += 1
                continue
            alerts.append((tx, admin, notif_type))

    sent_count = 0
    details = []
    for (tx, admin, notif_type), (success, err) in zip(alerts, await _send_all(db, alerts)):
        if success:
            sent_count += 1
            details.append(f"Kirim ke {admin.email} untuk {tx.transaction_number} ({notif_type})")
        else:
            details.append(f"Gagal ke {admin.email}: {err}")

    # Catat pemindaian ke log aktivitas jika ada pemrosesan
    if sent_count > 0:
        ActivityLogService().log(
            db,
            user_id=None,
            activity=f"Pemindaian cron: Berhasil mengirim {sent_count} email alert peminjaman jatuh tempo ke Admin",
            reference_table="borrow_transactions",
            reference_id=None,
            reference_path="/borrow/transactions",
            extra_data=_to_json(
                {"emails_sent": sent_count, "processed_transactions": processed_count, "skipped": skipped_count}
            ),
        )

    logger.info(
        "Cron reminder selesai: %d transaksi diproses, %d email dikirim, %d diskip (sudah terkirim hari ini).",
        processed_count, sent_count, skipped_count,
    )

    return {
        "success": True,
        "processed_transactions": processed_count,
        "emails_sent": sent_count,
        "skipped_duplicates": skipped_count,
        "details": details,
    }


async def test_smtp_connection(to_email: str, db: Session | None = None, admin_user_id: int | None = None) -> dict:
    """Menguji koneksi SMTP dengan mengirim email uji coba ke alamat yang ditentukan."""
    template = jinja_env.get_template("test_smtp_email.html")
    now_str = datetime.now().strftime("%d-%m-%Y %H:%M:%S")

    html_content = template.render(
        sender_email=settings.SMTP_FROM_EMAIL or settings.SMTP_USER,
        recipient_email=to_email,
        smtp_host=settings.SMTP_HOST,
        smtp_port=settings.SMTP_PORT,
        test_time=now_str,
    )

    subject = "[TEST] Uji Coba Koneksi SMTP Sistem Inventaris BMKG"
    success, err = await send_email_async(
        to_email=to_email,
        subject=subject,
        html_content=html_content,
    )

    if db:
        log_entry = _save_email_log(
            db, transaction_id=None, admin_user_id=admin_user_id,
            recipient_email=to_email, notification_type="test",
            subject=subject, success=success, error=err,
        )

        # Catat ke Activity Log sistem
        ActivityLogService().log(
            db,
            user_id=admin_user_id,
            activity=f"Uji coba koneksi SMTP email ke {to_email} ({'Berhasil' if success else 'Gagal'})",
            reference_table="email_notification_logs",
            reference_id=log_entry.id,
            reference_path="/borrow/transactions",
            extra_data=_to_json({"recipient": to_email, "status": "success" if success else "failed"}),
        )

    return {
        "success": success,
        "message": "Email uji coba berhasil dikirim! Silakan periksa inbox/spam email Anda." if success else f"Gagal mengirim email uji coba: {err}",
        "recipient": to_email,
        "error": err,
    }
