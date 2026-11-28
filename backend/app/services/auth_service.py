"""Auth service — logika bisnis autentikasi."""
from datetime import datetime, timedelta

from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.security import (
    create_access_token, generate_refresh_token, hash_refresh_token,
    password_version, verify_password, REFRESH_TOKEN_EXPIRE_DAYS,
)
from app.models.refresh_token import RefreshToken
from app.models.user import User
from app.schemas.auth import LoginResponse, UserInfo


class AuthService:
    def authenticate(self, db: Session, username: str, password: str):
        """Verifikasi kredensial user. Return User jika valid, None jika gagal."""
        user = db.query(User).filter(User.username == username).first()
        if not user:
            return None
        if not user.is_active:
            return None
        if not verify_password(password, user.password):
            return None
        return user

    def _issue_tokens(self, db: Session, user: User) -> LoginResponse:
        """Buat access token + refresh token baru, simpan hash refresh token (commit)."""
        access_token = create_access_token(
            {"sub": str(user.id), "username": user.username, "pv": password_version(user.password)}
        )

        refresh_token = generate_refresh_token()
        db.add(RefreshToken(
            user_id=user.id,
            token_hash=hash_refresh_token(refresh_token),
            expires_at=datetime.utcnow() + timedelta(days=REFRESH_TOKEN_EXPIRE_DAYS),
        ))
        db.commit()

        return LoginResponse(
            access_token=access_token,
            token_type="bearer",
            expires_in=settings.ACCESS_TOKEN_EXPIRE_MINUTES * 60,
            user=UserInfo(
                id=user.id,
                username=user.username,
                full_name=user.full_name,
                role=user.role.role_name if user.role else "User",
            ),
            refresh_token=refresh_token,
        )

    def login(self, db: Session, username: str, password: str) -> LoginResponse:
        """Login user — verifikasi kredensial dan generate access + refresh token."""
        user = self.authenticate(db, username, password)
        if not user:
            raise HTTPException(status_code=401, detail="Username atau password salah")
        return self._issue_tokens(db, user)

    def _lock_refresh_token(self, db: Session, refresh_token: str) -> RefreshToken | None:
        """Baris refresh token, dikunci agar tidak bisa ditukar dua kali bersamaan."""
        return db.query(RefreshToken).filter(
            RefreshToken.token_hash == hash_refresh_token(refresh_token),
        ).populate_existing().with_for_update().first()

    def logout(self, db: Session, refresh_token: str) -> None:
        """Cabut refresh token. Token yang tidak dikenal diabaikan."""
        stored = self._lock_refresh_token(db, refresh_token)
        if stored and stored.revoked_at is None:
            stored.revoked_at = datetime.utcnow()
        db.commit()

    @staticmethod
    def revoke_all_tokens(db: Session, user_id: int) -> None:
        """Cabut semua refresh token seorang user (disimpan saat transaksi di-commit)."""
        db.query(RefreshToken).filter(
            RefreshToken.user_id == user_id, RefreshToken.revoked_at.is_(None),
        ).update({RefreshToken.revoked_at: datetime.utcnow()}, synchronize_session=False)

    def refresh(self, db: Session, refresh_token: str) -> LoginResponse:
        """Refresh access token — validate refresh token, rotate, return new tokens."""
        stored = self._lock_refresh_token(db, refresh_token)

        if not stored or stored.revoked_at is not None:
            raise HTTPException(status_code=401, detail="Refresh token tidak valid")

        if stored.expires_at < datetime.utcnow():
            stored.revoked_at = datetime.utcnow()
            db.commit()
            raise HTTPException(status_code=401, detail="Refresh token sudah kadaluarsa")

        # Revoke old token
        stored.revoked_at = datetime.utcnow()

        user = db.query(User).filter(User.id == stored.user_id).first()
        if not user or not user.is_active:
            raise HTTPException(status_code=401, detail="User tidak aktif")

        return self._issue_tokens(db, user)
