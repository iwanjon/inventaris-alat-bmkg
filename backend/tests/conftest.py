"""Persiapan pengujian otomatis.

PENTING: pengujian MENGHAPUS SELURUH ISI database. Karena itu hanya mau berjalan
pada database yang namanya berakhiran `_dummy` atau `_test`, yang alamatnya
diberikan lewat TEST_DATABASE_URL (environment variable atau file tests/test.env).
File backend/.env milik aplikasi tidak dipakai untuk database maupun email.

Panduan lengkap: ../../TESTING.md
"""
import os
import subprocess
import sys
import tempfile
from pathlib import Path

import pytest
from sqlalchemy.engine import make_url

BACKEND_DIR = Path(__file__).resolve().parent.parent
TEST_ENV_FILE = Path(__file__).resolve().parent / "test.env"
SAFE_SUFFIXES = ("_dummy", "_test")


def _read_test_env() -> None:
    """Muat tests/test.env (format KEY=VALUE) tanpa menimpa environment yang ada."""
    if not TEST_ENV_FILE.exists():
        return
    for line in TEST_ENV_FILE.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            key, value = line.split("=", 1)
            os.environ.setdefault(key.strip(), value.strip())


def _require_safe_database() -> str:
    _read_test_env()
    url = os.environ.get("TEST_DATABASE_URL", "")
    if not url:
        pytest.exit(
            "TEST_DATABASE_URL belum diisi. Salin tests/test.env.example menjadi tests/test.env "
            "lalu sesuaikan (lihat TESTING.md).", returncode=2)
    parsed = make_url(url)
    if not parsed.drivername.startswith("mysql"):
        pytest.exit("Pengujian membutuhkan MySQL (mysql+mysqlconnector://...).", returncode=2)
    if not (parsed.database or "").endswith(SAFE_SUFFIXES):
        pytest.exit(
            f"DITOLAK: database '{parsed.database}' tidak berakhiran {SAFE_SUFFIXES}. "
            "Pengujian menghapus seluruh isi database.", returncode=2)
    return url


TEST_DATABASE_URL = _require_safe_database()
WORK_DIR = Path(tempfile.mkdtemp(prefix="inventaris-tests-"))

# Harus diisi SEBELUM aplikasi diimpor. Environment variable menang atas file .env.
os.environ.update(
    DATABASE_URL=TEST_DATABASE_URL,
    SECRET_KEY="kunci-rahasia-khusus-pengujian-0123456789abcdef",
    ACCESS_TOKEN_EXPIRE_MINUTES="60",
    UPLOAD_DIR=str(WORK_DIR / "uploads"),
    BASE_URL="http://test",
    PREFIX_DEPLOY_PATH="",
    SQL_ECHO="false",
    SMTP_ENABLED="true",
    SMTP_HOST="smtp.invalid",
    SMTP_PORT="587",
    SMTP_USER="pengirim@example.test",
    SMTP_PASSWORD="bukan-password-asli",
    SMTP_FROM_EMAIL="pengirim@example.test",
    EMAIL_REMINDER_CRON_HOUR="8",
    EMAIL_REMINDER_CRON_MINUTE="0",
)
sys.path.insert(0, str(BACKEND_DIR))

# Log pengujian tidak dicampur dengan log aplikasi
from app.core import logging_config  # noqa: E402

logging_config.LOG_DIR = WORK_DIR / "logs"
logging_config.LOG_FILE = logging_config.LOG_DIR / "test.log"

import aiosmtplib  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import inspect  # noqa: E402

import seed  # noqa: E402
from app.core.database import SessionLocal, engine  # noqa: E402
from app.main import app  # noqa: E402
from app.models.user import User  # noqa: E402
from helpers import ADMIN_EMAIL, Api  # noqa: E402


@pytest.fixture(scope="session", autouse=True)
def database_schema():
    """Bawa database uji ke versi migrasi terbaru (sekaligus menguji migrasi)."""
    result = subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "head"],
        cwd=BACKEND_DIR, capture_output=True, text=True,
    )
    assert result.returncode == 0, f"alembic upgrade gagal:\n{result.stderr}"


@pytest.fixture(autouse=True)
def clean_database(database_schema, capsys):
    """Setiap pengujian mulai dari database yang hanya berisi data master dan admin."""
    assert engine.url.database.endswith(SAFE_SUFFIXES)
    with engine.begin() as connection:
        connection.exec_driver_sql("SET FOREIGN_KEY_CHECKS=0")
        for table in inspect(connection).get_table_names():
            if table != "alembic_version":
                connection.exec_driver_sql(f"DELETE FROM `{table}`")
        connection.exec_driver_sql("SET FOREIGN_KEY_CHECKS=1")

    session = SessionLocal()
    try:
        seed.seed_roles(session)
        seed.seed_inventory_statuses(session)
        seed.seed_admin_user(session)
        # Seeder tidak mengisi email; tanpa email, pengingat tidak punya penerima
        session.query(User).filter(User.username == "admin").update({"email": ADMIN_EMAIL})
        session.commit()
    finally:
        session.close()
    capsys.readouterr()  # buang keluaran seeder


class Mailbox:
    """Pengganti server email: tidak ada email yang benar-benar terkirim."""

    def __init__(self):
        self.messages = []
        self.error: str | None = None
        self.delay = 0.0

    @property
    def recipients(self) -> list[str]:
        return [message["To"] for message in self.messages]


@pytest.fixture(autouse=True)
def mailbox(monkeypatch):
    box = Mailbox()

    async def fake_send(message, **options):
        import asyncio

        if box.delay:
            await asyncio.sleep(box.delay)
        if box.error:
            raise RuntimeError(box.error)
        box.messages.append(message)

    monkeypatch.setattr(aiosmtplib, "send", fake_send)
    return box


@pytest.fixture
def client():
    # Tanpa blok `with`, sehingga scheduler email tidak ikut dijalankan
    return TestClient(app, raise_server_exceptions=False)


@pytest.fixture
def api(client):
    """Client yang sudah login sebagai admin, dengan fungsi bantu pembuat data."""
    return Api(client).login()


@pytest.fixture
def db():
    session = SessionLocal()
    try:
        yield session
    finally:
        session.close()
