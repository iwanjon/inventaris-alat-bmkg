"""Dependency injection — autentikasi dan otorisasi."""
from typing import Optional

from fastapi import Depends, HTTPException
from fastapi.security import OAuth2PasswordBearer
from jose import JWTError
from sqlalchemy.orm import Session

from app.core.constants import ADMIN_ROLE
from app.core.database import get_db
from app.core.security import decode_access_token, password_version
from app.models.user import User

oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/api/v1/auth/login", auto_error=False)


def _claims_from_token(token: Optional[str]) -> dict:
    """Isi token; kosong jika token tidak ada atau tidak valid."""
    if not token:
        return {}
    try:
        return decode_access_token(token)
    except JWTError:
        return {}


def _user_from_claims(db: Session, claims: dict) -> User | None:
    user_id = claims.get("sub")
    if user_id is None:
        return None
    return db.query(User).filter(User.id == int(user_id)).first()


def _password_unchanged(user: User, claims: dict) -> bool:
    """False jika password sudah diganti sejak token dibuat."""
    return claims.get("pv") == password_version(user.password)


def get_current_user(
    token: str = Depends(oauth2_scheme),
    db: Session = Depends(get_db),
) -> User:
    """Mendapatkan user yang sedang login dari JWT token (wajib — 401 jika tidak ada)."""
    credentials_exception = HTTPException(
        status_code=401,
        detail="Token tidak valid atau telah kedaluwarsa",
        headers={"WWW-Authenticate": "Bearer"},
    )
    claims = _claims_from_token(token)
    user = _user_from_claims(db, claims)
    if user is None:
        raise credentials_exception
    if not user.is_active:
        raise HTTPException(status_code=401, detail="Akun tidak aktif")
    if not _password_unchanged(user, claims):
        raise credentials_exception
    return user


def get_current_user_optional(
    token: Optional[str] = Depends(oauth2_scheme),
    db: Session = Depends(get_db),
) -> User | None:
    """User dari token jika ada; None jika tidak ada atau tidak berlaku (halaman publik)."""
    claims = _claims_from_token(token)
    user = _user_from_claims(db, claims)
    if user is None or not user.is_active or not _password_unchanged(user, claims):
        return None
    return user


def get_current_admin_user(
    current_user: User = Depends(get_current_user),
) -> User:
    """Memastikan user memiliki role Admin."""
    if current_user.role.role_name != ADMIN_ROLE:
        raise HTTPException(
            status_code=403,
            detail="Akses ditolak. Hanya Admin yang dapat mengakses",
        )
    return current_user
