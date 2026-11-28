"""UserService — logika bisnis untuk pengelolaan user."""
import re

from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.core.logging_config import get_logger
from app.core.security import hash_password
from app.models.activity_log import ActivityLog
from app.models.item_status_history import ItemStatusHistory
from app.models.refresh_token import RefreshToken
from app.models.transaction_snapshot import TransactionSnapshot
from app.models.user import User
from app.repositories.user_repository import UserRepository
from app.schemas.user import UserCreate, UserResponse, UserUpdate
from app.services.activity_log_service import ActivityLogService
from app.services.auth_service import AuthService

logger = get_logger()

# Hanya admin yang punya akun
ADMIN_ROLE_ID = 1


class UserService:
    def __init__(self):
        self.repo = UserRepository()
        self.log_svc = ActivityLogService()

    def _to_response(self, user) -> UserResponse:
        """Konversi ORM object ke response schema."""
        return UserResponse(
            id=user.id,
            username=user.username,
            full_name=user.full_name,
            phone=user.phone,
            email=user.email,
            role=user.role.role_name if user.role else "Unknown",
            is_active=user.is_active,
            created_at=user.created_at,
            updated_at=user.updated_at,
        )

    def _require(self, db: Session, user_id: int) -> User:
        user = self.repo.get(db, user_id)
        if not user:
            raise HTTPException(status_code=404, detail="User tidak ditemukan")
        return user

    def _ensure_email_available(self, db: Session, email: str, *, exclude_user_id: int | None = None) -> None:
        filters = [User.email == email]
        if exclude_user_id is not None:
            filters.append(User.id != exclude_user_id)
        if db.query(User).filter(*filters).first():
            raise HTTPException(status_code=409, detail=f"Email '{email}' sudah digunakan")

    def _ensure_admin_remains(self, db: Session, user: User, current_user, action: str) -> None:
        """Tolak menonaktifkan/menghapus akun sendiri atau admin aktif terakhir."""
        if current_user is not None and user.id == current_user.id:
            raise HTTPException(status_code=409, detail=f"Anda tidak bisa {action} akun Anda sendiri")
        # Akun aktif dikunci agar dua admin tidak bisa saling menonaktifkan bersamaan
        active = {row[0] for row in db.query(User.id).filter(User.is_active.is_(True)).with_for_update().all()}
        if current_user is not None and current_user.id not in active:
            raise HTTPException(status_code=409, detail="Akun Anda sudah tidak aktif")
        if not active - {user.id}:
            raise HTTPException(status_code=409, detail="Minimal satu admin harus tetap aktif")

    def _log(self, db: Session, current_user, user_id: int, activity: str) -> None:
        """Catat aktivitas Admin terhadap sebuah akun (dilewati jika tanpa pelaku)."""
        if current_user is not None:
            self.log_svc.log(db, user_id=current_user.id,
                             activity=f"{current_user.full_name} {activity}",
                             reference_table="users", reference_id=user_id,
                             reference_path="/users")

    def get_user(self, db: Session, user_id: int) -> UserResponse:
        return self._to_response(self._require(db, user_id))

    def get_users(self, db: Session, page: int = 1, size: int = 10, is_active: bool | None = None):
        """Daftar user, opsional difilter berdasarkan status aktif."""
        skip = (page - 1) * size
        if is_active is not None:
            users = self.repo.get_by_active(db, is_active, skip=skip, limit=size)
            total = self.repo.count_by_active(db, is_active)
        else:
            users = self.repo.get_multi(db, skip=skip, limit=size)
            total = self.repo.count(db)
        return [self._to_response(u) for u in users], total

    def create_user(self, db: Session, data: UserCreate, current_user=None) -> UserResponse:
        existing = self.repo.get_by_username(db, data.username)
        if existing:
            raise HTTPException(status_code=409, detail=f"Username '{data.username}' sudah digunakan")

        self._ensure_email_available(db, data.email)

        user_data = data.model_dump()
        user_data["password"] = hash_password(user_data.pop("password"))
        user_data["role_id"] = ADMIN_ROLE_ID
        user = self.repo.create(db, user_data)

        if current_user is not None:
            logger.info("Admin '%s' ditambahkan oleh %s", user.full_name, current_user.full_name)
            self._log(db, current_user, user.id, f"menambah admin baru '{user.full_name}'")

        return self._to_response(user)

    def update_user(self, db: Session, user_id: int, data: UserUpdate, current_user=None) -> UserResponse:
        user = self._require(db, user_id)

        update_data = data.model_dump(exclude_unset=True)

        # Cek email duplikat (kecuali email milik user ini sendiri)
        if update_data.get("email") and update_data["email"] != user.email:
            self._ensure_email_available(db, update_data["email"], exclude_user_id=user_id)

        # Validasi phone hanya angka
        if update_data.get("phone") and not re.match(r"^[0-9]+$", update_data["phone"]):
            raise HTTPException(status_code=400, detail="Nomor HP hanya boleh berisi angka (0-9)")

        # Validasi email mengandung @
        if update_data.get("email") and not re.match(r"^[^@\s]+@[^@\s]+$", update_data["email"]):
            raise HTTPException(status_code=400, detail="Email tidak valid (harus mengandung @)")

        # Cegah perubahan role — hanya admin yang punya akun
        update_data.pop("role_id", None)
        if update_data.get("password"):
            update_data["password"] = hash_password(update_data["password"])
        deactivating = update_data.get("is_active") is False
        if deactivating:
            self._ensure_admin_remains(db, user, current_user, "menonaktifkan")
        # Password baru atau akun nonaktif: semua sesi lama dicabut
        if update_data.get("password") or deactivating:
            AuthService.revoke_all_tokens(db, user.id)

        user = self.repo.update(db, user, update_data)
        self._log(db, current_user, user.id, f"memperbarui akun admin '{user.full_name}'")
        return self._to_response(user)

    def _has_history(self, db: Session, user: User) -> bool:
        """True jika user direferensikan tabel riwayat."""
        activity_count = db.query(ActivityLog).filter(ActivityLog.user_id == user.id).count()
        history_count = db.query(ItemStatusHistory).filter(ItemStatusHistory.user_id == user.id).count()
        extension_count = len(user.requested_extensions or []) + len(user.approved_extensions or [])
        snapshot_count = db.query(TransactionSnapshot).filter(TransactionSnapshot.archived_by == user.id).count()

        return (activity_count > 0 or history_count > 0
                or extension_count > 0 or snapshot_count > 0)

    def delete_user(self, db: Session, user_id: int, current_user=None) -> dict:
        user = self._require(db, user_id)
        username = user.username
        self._ensure_admin_remains(db, user, current_user, "menghapus")

        if self._has_history(db, user):
            # Punya riwayat → soft delete (nonaktifkan), karena FK activity_logs bersifat RESTRICT
            AuthService.revoke_all_tokens(db, user.id)
            self.repo.update(db, user, {"is_active": False})
            logger.info("Admin '%s' dinonaktifkan (punya riwayat transaksi)", username)
            self._log(db, current_user, user_id, f"menonaktifkan akun admin '{username}'")
            return {"status": "success", "message": f"User '{username}' dinonaktifkan (memiliki riwayat transaksi)"}

        # Tidak punya riwayat → hapus refresh token dulu (FK RESTRICT), lalu hard delete
        db.query(RefreshToken).filter(RefreshToken.user_id == user_id).delete()
        db.flush()

        self.repo.delete(db, user_id)
        logger.info("Admin '%s' dihapus", username)
        self._log(db, current_user, user_id, f"menghapus akun admin '{username}'")
        return {"status": "success", "message": f"User '{username}' berhasil dihapus"}
