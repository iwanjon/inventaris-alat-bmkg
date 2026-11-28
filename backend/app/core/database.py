import asyncio
import weakref

from sqlalchemy import create_engine
from sqlalchemy.ext.declarative import declarative_base
from sqlalchemy.orm import sessionmaker

from app.core.config import settings

# SQL echo is controlled separately from DEBUG so that keeping DEBUG=true during
# development does not flood stdout with every SQL statement (a real slowdown on
# list/detail endpoints that used to emit dozens of queries per request).
_engine_options = {"echo": settings.SQL_ECHO}
if settings.DATABASE_URL.startswith("mysql"):
    # READ COMMITTED: setelah menunggu row lock, query berikutnya melihat data terbaru
    # (pada REPEATABLE READ bawaan MySQL, yang terbaca masih data lama).
    _engine_options["isolation_level"] = "READ COMMITTED"
    # Koneksi yang diputus server (idle semalaman, restart MySQL) diganti otomatis
    _engine_options["pool_pre_ping"] = True
    _engine_options["pool_size"] = settings.DB_POOL_SIZE
    _engine_options["max_overflow"] = settings.DB_MAX_OVERFLOW

engine = create_engine(settings.DATABASE_URL, **_engine_options)

SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)

Base = declarative_base()


# Sebagian koneksi disisakan untuk jadwal email, kunci bernama, dan pemeriksaan server
_RESERVED_CONNECTIONS = 5
REQUEST_SLOTS = max(1, settings.DB_POOL_SIZE + settings.DB_MAX_OVERFLOW - _RESERVED_CONNECTIONS)
# Satu antrean per event loop (server hanya punya satu per proses)
_queues: "weakref.WeakKeyDictionary[asyncio.AbstractEventLoop, asyncio.Semaphore]" = weakref.WeakKeyDictionary()


def _request_queue() -> asyncio.Semaphore:
    loop = asyncio.get_running_loop()
    if loop not in _queues:
        _queues[loop] = asyncio.Semaphore(REQUEST_SLOTS)
    return _queues[loop]


async def get_db():
    """Session untuk satu request.

    Request menunggu giliran di sini TANPA memakai thread. Jika sebuah thread yang
    menunggu koneksi, thread lain yang akan melepas koneksi bisa tidak kebagian thread,
    sehingga semua request macet sampai waktu tunggu habis.
    """
    async with _request_queue():
        db = SessionLocal()
        try:
            yield db
        finally:
            db.close()
