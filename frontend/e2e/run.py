"""Uji tampilan di browser dengan satu perintah.

    python run.py            semua pengujian
    python run.py FE-08      hanya yang namanya mengandung "FE-08"

Yang dilakukan: mengosongkan database uji, menjalankan backend dan frontend sementara,
mengisi data yang melebihi batas dropdown, lalu menjalankan ui.test.mjs.

PERINGATAN: seluruh isi database uji DIHAPUS. Alamatnya sama dengan pengujian backend
(backend/tests/test.env atau TEST_DATABASE_URL), dan namanya wajib berakhiran
_dummy atau _test. File .env, log, dan folder uploads aplikasi tidak dipakai.
"""
import os
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

E2E_DIR = Path(__file__).resolve().parent
FRONTEND_DIR = E2E_DIR.parent
BACKEND_DIR = FRONTEND_DIR.parent / "backend"
BACKEND_PORT, FRONTEND_PORT = 8011, 8091
API_URL = f"http://127.0.0.1:{BACKEND_PORT}"
BASE_URL = f"http://localhost:{FRONTEND_PORT}"
SAFE_SUFFIXES = ("_dummy", "_test")


def database_url() -> str:
    url = os.environ.get("TEST_DATABASE_URL", "")
    env_file = BACKEND_DIR / "tests" / "test.env"
    if not url and env_file.exists():
        for line in env_file.read_text(encoding="utf-8").splitlines():
            if line.strip().startswith("TEST_DATABASE_URL="):
                url = line.split("=", 1)[1].strip()
    if not url:
        sys.exit("TEST_DATABASE_URL belum diisi (lihat TESTING.md).")
    name = url.rsplit("/", 1)[-1].split("?")[0]
    if not url.startswith("mysql") or not name.endswith(SAFE_SUFFIXES):
        sys.exit(f"DITOLAK: '{name}' bukan database MySQL berakhiran {SAFE_SUFFIXES}.")
    return url


def prepare_app(work_dir: Path) -> None:
    """Atur environment aplikasi. Harus dipanggil sebelum `app` diimpor."""
    os.environ.update(
        DATABASE_URL=database_url(),
        SECRET_KEY="kunci-rahasia-khusus-uji-browser-0123456789abcdef",
        ACCESS_TOKEN_EXPIRE_MINUTES="60",
        UPLOAD_DIR=str(work_dir / "uploads"),
        BASE_URL=API_URL,
        PREFIX_DEPLOY_PATH="",
        SQL_ECHO="false",
        SMTP_ENABLED="false",
        SMTP_PASSWORD="",
    )
    sys.path[:0] = [str(BACKEND_DIR), str(BACKEND_DIR / "tests")]
    os.chdir(BACKEND_DIR)

    from app.core import logging_config

    logging_config.LOG_DIR = work_dir / "logs"
    logging_config.LOG_FILE = logging_config.LOG_DIR / "ui.log"


def serve_backend(work_dir: Path) -> None:
    prepare_app(work_dir)
    import uvicorn

    from app.main import app

    uvicorn.run(app, host="127.0.0.1", port=BACKEND_PORT, log_level="warning")


def reset_database() -> None:
    from sqlalchemy import inspect

    import seed
    from app.core.database import engine

    assert engine.url.database.endswith(SAFE_SUFFIXES)
    subprocess.run([sys.executable, "-m", "alembic", "upgrade", "head"], cwd=BACKEND_DIR,
                   check=True, capture_output=True)
    with engine.begin() as connection:
        connection.exec_driver_sql("SET FOREIGN_KEY_CHECKS=0")
        for table in inspect(connection).get_table_names():
            if table != "alembic_version":
                connection.exec_driver_sql(f"TRUNCATE TABLE `{table}`")
        connection.exec_driver_sql("SET FOREIGN_KEY_CHECKS=1")
    seed.main()


def create_data() -> None:
    """Data yang cukup banyak untuk melewati batas dropdown (100 dan 200)."""
    import httpx

    from helpers import Api, execute

    api = Api(httpx.Client(base_url=API_URL, timeout=60)).login()
    for i in range(1, 106):
        api.officer(officer_name=f"Petugas {i:03d}", nip=str(500000 + i))
    borrowers = [api.borrower(borrower_name=f"Peminjam {i:03d}", nip=str(700000 + i)) for i in range(1, 111)]
    api.borrower(borrower_name="Rina Luar", borrower_type="External", nip="900001")
    api.borrower(borrower_name="Rina Dalam", borrower_type="Internal", nip="900002")

    units = [api.component(quantity=1, item_name=f"Alat {i:03d}") for i in range(1, 206)]
    for unit, borrower in zip(units[:105], borrowers):  # 105 peminjaman aktif
        api.borrowed(unit, unit["item_ids"], borrower_id=borrower["id"])

    item = units[-1]["item_ids"][0]  # satu barang dengan 60 riwayat status
    for i in range(60):
        execute(
            "INSERT INTO item_status_history (inventory_item_id, inventory_component_id, "
            "from_status_id, to_status_id, source, notes) VALUES (:i, :c, 1, 4, 'ADMIN_TOGGLE', :n)",
            i=item, c=units[-1]["id"], n=f"riwayat {i}",
        )

    empty = api.component(quantity=1, item_name="Zz Unit Kosong")  # jumlah menjadi 0
    api.completed_handover(empty["item_ids"])


def is_up(url: str) -> bool:
    try:
        urllib.request.urlopen(url, timeout=2)
        return True
    except OSError:
        return False


def wait_for(url: str, process: subprocess.Popen) -> None:
    for _ in range(120):
        if process.poll() is not None:
            sys.exit(f"Server {url} berhenti sebelum siap.")
        if is_up(url):
            return
        time.sleep(0.5)
    sys.exit(f"Server {url} tidak siap dalam 60 detik.")


def main() -> int:
    if not (E2E_DIR / "node_modules").exists():
        sys.exit("Jalankan `npm install` di frontend/e2e terlebih dahulu.")
    node = shutil.which("node") or sys.exit("Node.js tidak ditemukan.")
    for url in (f"{API_URL}/openapi.json", f"{BASE_URL}/login"):
        if is_up(url):  # jangan sampai menguji server lain, mis. yang memakai database asli
            sys.exit(f"Port sudah dipakai: {url}. Hentikan server itu terlebih dahulu.")

    print("Memeriksa nama yang tidak terdefinisi di frontend/src...")
    lint = [node, "e2e/node_modules/eslint/bin/eslint.js", "--config", "e2e/eslint.config.js", "src"]
    if subprocess.run(lint, cwd=FRONTEND_DIR).returncode:
        return 1
    if subprocess.run([node, "--test", "fetchAll.test.mjs"], cwd=E2E_DIR).returncode:
        return 1

    work_dir = Path(tempfile.mkdtemp(prefix="inventaris-ui-"))
    prepare_app(work_dir)
    print("Mengosongkan database uji...")
    reset_database()

    environment = {
        **os.environ,
        "VITE_BACKEND_URL": API_URL, "VITE_API_BASE_URL": "/api/v1", "VITE_APP_BASE_PATH": "/",
        "UI_BASE_URL": BASE_URL, "UI_API_URL": API_URL,
    }
    servers = []
    try:
        servers.append(subprocess.Popen([sys.executable, "-B", __file__, "--serve", str(work_dir)]))
        wait_for(f"{API_URL}/openapi.json", servers[-1])
        servers.append(subprocess.Popen(
            [node, "node_modules/vite/bin/vite.js", "--port", str(FRONTEND_PORT), "--strictPort"],
            cwd=FRONTEND_DIR, env=environment, stdout=subprocess.DEVNULL,
        ))
        wait_for(f"{BASE_URL}/login", servers[-1])
        print("Membuat data uji (beberapa menit)...")
        create_data()
        print("Menjalankan pengujian browser...")
        return subprocess.run([node, "ui.test.mjs", *sys.argv[1:]], cwd=E2E_DIR, env=environment).returncode
    finally:
        for server in servers:
            server.terminate()
            server.wait(timeout=20)


if __name__ == "__main__":
    if sys.argv[1:2] == ["--serve"]:
        serve_backend(Path(sys.argv[2]))
    else:
        sys.exit(main())
