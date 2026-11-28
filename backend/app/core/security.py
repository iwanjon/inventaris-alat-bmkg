"""Keamanan — password hashing, JWT, dan refresh token."""
import hashlib
import hmac
import secrets
from datetime import datetime, timedelta
from typing import Optional

import bcrypt
from jose import jwt

from app.core.config import settings

REFRESH_TOKEN_EXPIRE_DAYS = 7

# bcrypt hanya memproses 72 byte pertama
BCRYPT_MAX_BYTES = 72


def _password_bytes(password: str) -> bytes:
    return password.encode("utf-8")[:BCRYPT_MAX_BYTES]


def hash_password(password: str) -> str:
    """Hash password menggunakan native bcrypt (dibatasi 72 byte)."""
    return bcrypt.hashpw(_password_bytes(password), bcrypt.gensalt()).decode("utf-8")


def verify_password(plain_password: str, hashed_password: str) -> bool:
    """Verifikasi plain password terhadap hash."""
    try:
        return bcrypt.checkpw(_password_bytes(plain_password), hashed_password.encode("utf-8"))
    except (ValueError, TypeError):
        return False


def password_version(password_hash: str) -> str:
    """Sidik jari password tersimpan, disertakan di access token.

    Berubah setiap password diganti, sehingga token lama langsung tidak berlaku.
    """
    key = settings.SECRET_KEY.encode()
    return hmac.new(key, password_hash.encode(), hashlib.sha256).hexdigest()[:16]


def create_access_token(data: dict, expires_delta: Optional[timedelta] = None) -> str:
    """Buat JWT access token."""
    to_encode = data.copy()
    expire = datetime.utcnow() + (expires_delta or timedelta(minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES))
    to_encode.update({"exp": expire})
    return jwt.encode(to_encode, settings.SECRET_KEY, algorithm=settings.ALGORITHM)


def decode_access_token(token: str) -> dict:
    """Decode dan verifikasi JWT access token. Raise JWTError jika invalid."""
    return jwt.decode(token, settings.SECRET_KEY, algorithms=[settings.ALGORITHM])


def generate_refresh_token() -> str:
    """Generate random refresh token (plain text)."""
    return secrets.token_urlsafe(64)


def hash_refresh_token(token: str) -> str:
    """Hash refresh token untuk disimpan di database."""
    return hashlib.sha256(token.encode()).hexdigest()
