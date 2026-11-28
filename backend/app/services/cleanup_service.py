"""Pembersihan data yang tidak dipakai lagi, agar tabel tidak tumbuh tanpa batas."""
from datetime import datetime, timedelta

from sqlalchemy import or_
from sqlalchemy.orm import Session

from app.core.config import settings
from app.models.activity_log import ActivityLog
from app.models.email_notification_log import EmailNotificationLog
from app.models.refresh_token import RefreshToken

# Token mati disimpan sebentar untuk keperluan penelusuran
DEAD_TOKEN_KEEP_DAYS = 1
BATCH_SIZE = 5000


def _delete_in_batches(db: Session, model, *conditions) -> int:
    """Hapus bertahap (commit per tahap) agar tabel tidak terkunci lama."""
    total = 0
    while True:
        ids = [row[0] for row in db.query(model.id).filter(*conditions).limit(BATCH_SIZE).all()]
        if not ids:
            return total
        total += db.query(model).filter(model.id.in_(ids)).delete(synchronize_session=False)
        db.commit()


def delete_dead_refresh_tokens(db: Session) -> int:
    """Token yang sudah kedaluwarsa atau dicabut; keduanya sudah pasti ditolak."""
    limit = datetime.utcnow() - timedelta(days=DEAD_TOKEN_KEEP_DAYS)
    return _delete_in_batches(
        db, RefreshToken, or_(RefreshToken.expires_at < limit, RefreshToken.revoked_at < limit),
    )


def delete_old_logs(db: Session, model, column, keep_days: int) -> int:
    """Hapus log yang lebih tua dari `keep_days`. 0 atau kurang berarti simpan selamanya."""
    if keep_days <= 0:
        return 0
    return _delete_in_batches(db, model, column < datetime.now() - timedelta(days=keep_days))


def run_cleanup(db: Session) -> dict[str, int]:
    return {
        "refresh_tokens": delete_dead_refresh_tokens(db),
        "activity_logs": delete_old_logs(
            db, ActivityLog, ActivityLog.created_at, settings.ACTIVITY_LOG_RETENTION_DAYS),
        "email_logs": delete_old_logs(
            db, EmailNotificationLog, EmailNotificationLog.sent_at, settings.EMAIL_LOG_RETENTION_DAYS),
    }
