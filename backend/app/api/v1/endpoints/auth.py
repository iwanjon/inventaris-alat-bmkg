"""Auth endpoints — login, refresh token, current user info."""
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.security import OAuth2PasswordRequestForm
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.api.v1.responses import success
from app.core.database import get_db
from app.core.dependencies import get_current_user
from app.core.logging_config import get_logger
from app.core.security import verify_password
from app.models.user import User
from app.schemas.auth import LoginRequest, LoginResponse, RefreshRequest, UserInfo
from app.services.activity_log_service import ActivityLogService
from app.services.auth_service import AuthService

logger = get_logger()

router = APIRouter(prefix="/api/v1/auth", tags=["Authentication"])


class VerifyPasswordRequest(BaseModel):
    password: str


def _get_client_ip(request: Request) -> str | None:
    """Get client IP from X-Forwarded-For header or request.client."""
    forwarded = request.headers.get("X-Forwarded-For")
    if forwarded:
        return forwarded.split(",")[0].strip()
    if request.client:
        return request.client.host
    return None


def _login_and_record(request: Request, db: Session, username: str, password: str) -> LoginResponse:
    """Login, lalu catat ke log server dan log aktivitas. Raise 401 jika gagal."""
    result = AuthService().login(db, username, password)
    ip = _get_client_ip(request)
    logger.info("Login berhasil: %s (IP: %s)", result.user.username, ip)
    ActivityLogService().log(
        db, user_id=result.user.id,
        activity=f"{result.user.full_name} login ke sistem",
        ip_address=ip, user_agent=request.headers.get("User-Agent"),
    )
    return result


@router.post("/login", response_model=LoginResponse)
def login(
    request: Request,
    form_data: OAuth2PasswordRequestForm = Depends(),
    db: Session = Depends(get_db),
):
    """Login pengguna dengan form data (dipakai tombol Authorize di Swagger).

    **Swagger Authorize:** Isi username dan password di popup — akan otomatis login dan simpan token.

    **API Client yang mengirim JSON** (React/curl): gunakan `POST /api/v1/auth/login/json`.
    (FR-01, FR-02)
    """
    return _login_and_record(request, db, form_data.username, form_data.password)


@router.post("/refresh")
def refresh_token(data: RefreshRequest, db: Session = Depends(get_db)):
    """Refresh access token — validasi refresh token, rotate, return token baru."""
    try:
        return AuthService().refresh(db, data.refresh_token)
    except HTTPException:
        raise
    except Exception:
        raise HTTPException(status_code=401, detail="Refresh token tidak valid")


@router.post("/logout")
def logout(data: RefreshRequest, db: Session = Depends(get_db)):
    """Keluar: refresh token dicabut sehingga tidak bisa dipakai lagi.

    Tidak memerlukan access token, agar tetap bisa keluar saat token sudah kedaluwarsa.
    """
    AuthService().logout(db, data.refresh_token)
    return {"status": "success", "message": "Logout berhasil"}


@router.get("/me")
def get_me(current_user: User = Depends(get_current_user)):
    """Mendapatkan profil user yang sedang login."""
    user_info = UserInfo(
        id=current_user.id,
        username=current_user.username,
        full_name=current_user.full_name,
        role=current_user.role.role_name if current_user.role else "User",
    )
    return success("Data user ditemukan", user_info.model_dump())


@router.post("/verify-password")
def verify_current_password(
    data: VerifyPasswordRequest,
    current_user: User = Depends(get_current_user),
):
    """Verifikasi password user yang sedang login. Dipakai untuk konfirmasi aksi berbahaya (hapus)."""
    if not data.password:
        raise HTTPException(status_code=400, detail="Password wajib diisi")
    if not verify_password(data.password, current_user.password):
        raise HTTPException(status_code=401, detail="Password salah")
    return {"status": "success", "message": "Password valid"}


@router.post("/login/json", response_model=LoginResponse)
def login_json(req: Request, request: LoginRequest, db: Session = Depends(get_db)):
    """Alternatif login khusus JSON body — untuk API client yang tidak bisa kirim form data."""
    return _login_and_record(req, db, request.username, request.password)
