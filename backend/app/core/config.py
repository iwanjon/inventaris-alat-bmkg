from pathlib import Path
from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    DATABASE_URL: str
    SECRET_KEY: str
    ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 60
    DEBUG: bool = True
    SQL_ECHO: bool = False
    # Koneksi database per proses server: tetap + tambahan saat sibuk
    DB_POOL_SIZE: int = 10
    DB_MAX_OVERFLOW: int = 20
    UPLOAD_DIR: str = str(Path(__file__).resolve().parent.parent.parent / "uploads")
    BASE_URL: str = "http://localhost:8000"
    PREFIX_DEPLOY_PATH:str = ""

    # Konfigurasi SMTP Email
    SMTP_ENABLED: bool = True
    SMTP_HOST: str = "smtp.gmail.com"
    SMTP_PORT: int = 587
    SMTP_USER: str = ""
    SMTP_PASSWORD: str = ""
    SMTP_FROM_EMAIL: str = ""
    SMTP_FROM_NAME: str = "Sistem Inventaris BMKG"
    SMTP_TLS: bool = True
    SMTP_SSL: bool = False

    # Jadwal Cron Penjadwal Peringatan (Jam & Menit)
    EMAIL_REMINDER_CRON_HOUR: int = 8
    EMAIL_REMINDER_CRON_MINUTE: int = 0
    # Jumlah email pengingat yang dikirim bersamaan
    REMINDER_CONCURRENCY: int = 3

    # Pembersihan harian. 0 = log disimpan selamanya
    ACTIVITY_LOG_RETENTION_DAYS: int = 0
    EMAIL_LOG_RETENTION_DAYS: int = 0

    class Config:
        env_file = ".env"
        env_file_encoding = "utf-8"


settings = Settings()
