"""Background Task Scheduler menggunakan APScheduler (AsyncIOScheduler).

Setiap proses server menjalankan scheduler sendiri; kunci di database memastikan
hanya satu yang benar-benar bekerja, dan proses lain mengambil alih jika ia mati.
"""
import asyncio
from datetime import datetime, timedelta

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.cron import CronTrigger
from apscheduler.triggers.interval import IntervalTrigger

from app.core.config import settings
from app.core.database import SessionLocal
from app.core.locking import exclusive_lock
from app.core.logging_config import get_logger

logger = get_logger()
scheduler = AsyncIOScheduler()

# Kunci yang sama dipakai jadwal harian dan tombol cek manual
DUE_REMINDER_LOCK = "due_reminder_job"
CLEANUP_LOCK = "cleanup_job"
REMINDER_JOB_ID = "daily_due_reminder_job"
CLEANUP_JOB_ID = "daily_cleanup_job"
CLEANUP_DELAY_MINUTES = 5


def _run_daily_due_reminders() -> None:
    """Pindai dan kirim pengingat. Hanya satu proses yang boleh menjalankannya sekaligus."""
    try:
        with exclusive_lock(DUE_REMINDER_LOCK) as acquired:
            if not acquired:
                logger.info("⏰ Cron pengingat dilewati: sedang dijalankan proses lain.")
                return
            logger.info("⏰ Memulai eksekusi jadwal cron pengingat tenggat peminjaman harian...")
            db = SessionLocal()
            try:
                from app.services.reminder_service import scan_and_send_due_reminders
                result = asyncio.run(scan_and_send_due_reminders(db, force=False))
                logger.info("⏰ Hasil cron pengingat harian: %s", result)
            finally:
                db.close()
    except Exception as e:
        logger.error("⏰ Terjadi error pada cron pengingat harian: %s", e, exc_info=True)


async def scheduled_daily_due_reminder_job():
    """Job otomatis harian; pekerjaannya dijalankan di thread agar server tetap responsif."""
    await asyncio.to_thread(_run_daily_due_reminders)


def _run_cleanup() -> None:
    """Hapus token mati dan log lama. Hanya satu proses yang mengerjakannya."""
    try:
        with exclusive_lock(CLEANUP_LOCK) as acquired:
            if not acquired:
                return
            db = SessionLocal()
            try:
                from app.services.cleanup_service import run_cleanup
                removed = run_cleanup(db)
                logger.info("🧹 Pembersihan harian selesai: %s", removed)
            finally:
                db.close()
    except Exception as e:
        logger.error("🧹 Pembersihan harian gagal: %s", e, exc_info=True)


async def scheduled_cleanup_job():
    await asyncio.to_thread(_run_cleanup)


def _add_cleanup_job() -> None:
    scheduler.add_job(
        scheduled_cleanup_job,
        # Pertama kali sebentar setelah server hidup, lalu setiap 24 jam
        trigger=IntervalTrigger(hours=24),
        next_run_time=datetime.now() + timedelta(minutes=CLEANUP_DELAY_MINUTES),
        id=CLEANUP_JOB_ID,
        name="Daily cleanup of dead tokens and old logs",
        replace_existing=True,
    )


def _add_reminder_job() -> None:
    # Tambahkan cron job harian pada jam & menit yang ditentukan di .env
    cron_trigger = CronTrigger(
        hour=settings.EMAIL_REMINDER_CRON_HOUR,
        minute=settings.EMAIL_REMINDER_CRON_MINUTE,
    )
    scheduler.add_job(
        scheduled_daily_due_reminder_job,
        trigger=cron_trigger,
        id=REMINDER_JOB_ID,
        name="Daily Borrow Due Date Reminder to Admin",
        replace_existing=True,
    )
    logger.info(
        "Scheduler pengingat email aktif: berjalan setiap hari pukul %02d:%02d WIB.",
        settings.EMAIL_REMINDER_CRON_HOUR,
        settings.EMAIL_REMINDER_CRON_MINUTE,
    )


def reminder_scheduler_running() -> bool:
    """True jika pengingat email dijadwalkan di proses ini."""
    return scheduler.running and scheduler.get_job(REMINDER_JOB_ID) is not None


def start_scheduler():
    """Memulai scheduler background task saat server FastAPI startup."""
    try:
        _add_cleanup_job()
        if settings.SMTP_ENABLED:
            _add_reminder_job()
        else:
            logger.info("Scheduler pengingat email tidak diaktifkan karena SMTP_ENABLED=False.")
        scheduler.start()
    except Exception as e:
        logger.error("Gagal memulai scheduler background task: %s", e, exc_info=True)


def stop_scheduler():
    """Menghentikan scheduler saat server FastAPI shutdown."""
    if scheduler.running:
        scheduler.shutdown(wait=False)
        logger.info("Scheduler pengingat email telah dihentikan.")
