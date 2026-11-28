"""Perbaikan keamanan. Kode S.. sama dengan yang dipakai di ../../AUDIT.md.

S1: data memang boleh dibaca tanpa login (keputusan pemilik aplikasi); daftarnya diuji di
test_auth_and_access.py.
"""
import io
import subprocess
import sys
import time
import zipfile
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from openpyxl import Workbook
from PIL import Image

from app.core.config import settings
from app.core.database import engine
from app.main import app
from conftest import BACKEND_DIR
from helpers import V1, execute, query, run_together, scalar

XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def log_in(client, username="admin", password="admin123") -> dict:
    response = client.post(f"{V1}/auth/login/json", json={"username": username, "password": password})
    assert response.status_code == 200, response.text
    return response.json()


def me(client, session: dict) -> int:
    return client.get(f"{V1}/auth/me", headers={"Authorization": f"Bearer {session['access_token']}"}).status_code


def refresh(client, session: dict):
    return client.post(f"{V1}/auth/refresh", json={"refresh_token": session["refresh_token"]})


# ── Halaman publik: baca bebas, ubah tetap khusus admin ──

def test_visitor_can_read_pages_and_documents(api, client):
    api.borrower(nip="198001012000121001")
    unit = api.component()
    borrow = api.borrow(unit, unit["item_ids"][:1])
    for url in ("/borrowers", "/officers", "/borrow/transactions", f"/inventory/components/{unit['id']}/items"):
        assert client.get(V1 + url).status_code == 200, url
    document = client.get(f"{V1}/borrow/transactions/{borrow['id']}/document")
    assert document.status_code == 200 and document.content.startswith(b"%PDF")


def test_visitor_cannot_change_anything(api, client):
    unit = api.component()
    borrower = api.borrower()
    for method, url in (("PUT", f"/inventory/components/{unit['id']}"), ("DELETE", f"/inventory/components/{unit['id']}"),
                        ("PUT", f"/borrowers/{borrower['id']}"), ("POST", "/officers")):
        assert client.request(method, V1 + url, json={}).status_code == 401, (method, url)
    assert api.shown_component(unit["id"])["total_quantity"] == 3


def test_old_session_is_only_a_visitor_on_public_pages(api, client):
    user = api.user(username="korban", password="lama-123456")
    headers = {"Authorization": f"Bearer {log_in(client, 'korban', 'lama-123456')['access_token']}"}
    unit = api.component(quantity=2)
    api.delete(f"/inventory/items/{unit['item_ids'][0]}")
    url = f"{V1}/inventory/components/{unit['id']}/items"
    assert len(client.get(url, headers=headers).json()["data"]) == 2  # admin melihat barang Dihapuskan
    api.data(api.put(f"/users/{user['id']}", json={"password": "baru-123456"}))
    reply = client.get(url, headers=headers)
    assert reply.status_code == 200 and len(reply.json()["data"]) == 1


# ── S7: sesi lama dicabut ──

def test_s7_password_change_ends_every_session(api, client):
    user = api.user(username="korban", password="lama-123456")
    first, second = log_in(client, "korban", "lama-123456"), log_in(client, "korban", "lama-123456")
    api.data(api.put(f"/users/{user['id']}", json={"password": "baru-123456"}))

    for session in (first, second):
        assert me(client, session) == 401
        assert refresh(client, session).status_code == 401
    assert me(client, log_in(client, "korban", "baru-123456")) == 200
    assert me(client, {"access_token": api.headers["Authorization"][7:]}) == 200  # admin lain tidak terpengaruh


def test_s7_other_edits_keep_the_session(api, client):
    user = api.user(username="tetap", password="rahasia123")
    session = log_in(client, "tetap", "rahasia123")
    api.data(api.put(f"/users/{user['id']}", json={"full_name": "Nama Baru"}))
    assert me(client, session) == 200 and refresh(client, session).status_code == 200


def test_s7_reactivation_does_not_revive_old_sessions(api, client):
    user = api.user(username="nonaktif", password="rahasia123")
    session = log_in(client, "nonaktif", "rahasia123")
    api.data(api.put(f"/users/{user['id']}", json={"is_active": False}))
    assert me(client, session) == 401
    api.data(api.put(f"/users/{user['id']}", json={"is_active": True}))
    assert refresh(client, session).status_code == 401


def test_s7_logout_cancels_only_that_session(client):
    first, second = log_in(client), log_in(client)
    body = {"refresh_token": first["refresh_token"]}
    assert client.post(f"{V1}/auth/logout", json=body).status_code == 200
    assert refresh(client, first).status_code == 401
    assert refresh(client, second).status_code == 200
    assert client.post(f"{V1}/auth/logout", json=body).status_code == 200  # dua kali tidak masalah
    assert client.post(f"{V1}/auth/logout", json={"refresh_token": "tidak-ada"}).status_code == 200


def test_s7_token_without_password_version_is_rejected_but_can_be_renewed(client):
    from app.core.security import create_access_token

    session = log_in(client)
    user_id = session["user"]["id"]
    old_style = {"access_token": create_access_token({"sub": str(user_id)})}
    assert me(client, old_style) == 401
    assert me(client, refresh(client, session).json()) == 200


# ── S8: selalu ada admin yang bisa masuk ──

def test_s8_cannot_deactivate_or_delete_own_account(api):
    mine = api.data(api.get("/auth/me"))["id"]
    api.user()
    assert api.put(f"/users/{mine}", json={"is_active": False}).status_code == 409
    assert api.delete(f"/users/{mine}").status_code == 409
    assert api.put(f"/users/{mine}", json={"full_name": "Boleh", "is_active": True}).status_code == 200


def test_s8_other_admins_can_still_be_removed(api):
    first, second = api.user(), api.user()
    assert api.put(f"/users/{first['id']}", json={"is_active": False}).status_code == 200
    assert api.delete(f"/users/{second['id']}").status_code == 200
    assert api.delete(f"/users/{first['id']}").status_code == 200


@pytest.mark.parametrize("attempt", range(3))
def test_s8_two_admins_cannot_deactivate_each_other(api, client, attempt):
    other = api.user(username="kedua", password="rahasia123")
    token = log_in(client, "kedua", "rahasia123")["access_token"]
    mine = api.data(api.get("/auth/me"))["id"]

    def deactivate(index: int):
        runner = TestClient(app, raise_server_exceptions=False)
        target, headers = (other["id"], api.headers) if index == 0 else (mine, {"Authorization": f"Bearer {token}"})
        return runner.put(f"{V1}/users/{target}", json={"is_active": False}, headers=headers).status_code

    results = run_together(2, deactivate)
    assert sorted(results)[0] == 200 and sorted(results)[1] in (401, 409), results
    assert scalar("SELECT COUNT(*) FROM users WHERE is_active = 1") == 1


# ── S11: refresh token sekali pakai, juga saat bersamaan ──

@pytest.mark.parametrize("attempt", range(3))
def test_s11_simultaneous_refresh_succeeds_only_once(client, attempt):
    session = log_in(client)
    results = run_together(6, lambda _: refresh(TestClient(app, raise_server_exceptions=False), session).status_code)
    assert sorted(results) == [200] + [401] * 5


# ── S5: isi file diperiksa ──

def picture(image_format: str, size=(30, 20), mode="RGB") -> bytes:
    buffer = io.BytesIO()
    Image.new(mode, size).save(buffer, image_format)
    return buffer.getvalue()


def upload(api, name: str, contents: bytes):
    return api.post("/uploads", files={"file": (name, contents)})


def uploaded_files() -> set:
    return {path for path in Path(settings.UPLOAD_DIR).rglob("*") if path.is_file()}


@pytest.mark.parametrize("name, contents", [
    ("a.png", b"<html><script>alert(1)</script></html>"),
    ("a.jpg", b"%PDF-1.4"),
    ("a.jpg", b""),
    ("a.png", picture("GIF")),
    ("a.jpg", picture("JPEG", (400, 400))[:300]),
])
def test_s5_photo_must_really_be_an_image(api, name, contents):
    before = uploaded_files()
    response = upload(api, name, contents)
    assert response.status_code == 400 and "bukan gambar" in response.json()["detail"], response.text
    assert uploaded_files() == before


def test_s5_huge_resolution_is_rejected(api):
    response = upload(api, "raksasa.png", picture("PNG", (8000, 7000), "1"))
    assert response.status_code == 400 and "megapiksel" in response.json()["detail"]


@pytest.mark.parametrize("name, image_format", [("a.jpg", "JPEG"), ("a.png", "PNG"), ("a.webp", "WEBP"), ("salah.png", "JPEG")])
def test_s5_real_images_are_accepted(api, name, image_format):
    assert upload(api, name, picture(image_format)).status_code == 200


def test_s5_oversized_photo_is_rejected(api):
    response = upload(api, "besar.jpg", b"0" * (20 * 1024 * 1024 + 1))
    assert response.status_code == 400 and "terlalu besar" in response.json()["detail"]


def pending_borrow(api) -> str:
    unit = api.component()
    return f"/borrow/transactions/{api.borrow(unit, unit['item_ids'][:1])['id']}/document"


@pytest.mark.parametrize("name, contents", [
    ("a.pdf", b"bukan pdf sama sekali"), ("a.png", b"<html></html>"), ("a.jpg", picture("WEBP")), ("a.pdf", b""),
])
def test_s5_signed_document_must_be_pdf_or_image(api, client, name, contents):
    url = pending_borrow(api)
    before = uploaded_files()
    response = client.post(V1 + url, files={"file": (name, contents)})
    assert response.status_code == 400, response.text
    assert uploaded_files() == before


@pytest.mark.parametrize("name, contents, extension", [
    ("scan.pdf", b"%PDF-1.7 isi", ".pdf"), ("scan.png", picture("PNG"), ".png"),
    ("scan.jpeg", picture("JPEG"), ".jpg"), ("salah.pdf", picture("PNG"), ".png"),
])
def test_s5_signed_document_is_saved_with_its_real_type(api, name, contents, extension):
    saved = api.data(api.post(pending_borrow(api), files={"file": (name, contents)}))["signed_document"]
    assert saved.endswith(extension)


def import_file(api, contents: bytes):
    return api.post("/inventory/components/import", files={"file": ("data.xlsx", contents, XLSX)})


def zipped(name: str, contents: bytes) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr(name, contents)
    return buffer.getvalue()


@pytest.mark.parametrize("contents, message", [
    (b"0" * (5 * 1024 * 1024 + 1), "maksimal 5 MB"),
    (zipped("xl/besar.xml", b"0" * (60 * 1024 * 1024)), "terlalu besar"),
    (b"bukan excel", "tidak rusak"),
    (zipped("lain.txt", b"zip biasa"), "tidak rusak"),
])
def test_s5_and_s15_bad_excel_files_get_a_plain_message(api, contents, message):
    response = import_file(api, contents)
    detail = response.json()["detail"]
    assert response.status_code == 400 and message in detail, detail
    assert not any(word in detail for word in ("zip", "Error", "Traceback", "KeyError", "[Content_Types]"))


# ── S15: tidak ada teks teknis ──

def test_s15_unexpected_import_error_is_hidden(api, monkeypatch):
    from app.services.inventory_service import InventoryService

    def broken(*args, **kwargs):
        raise RuntimeError("SELECT rahasia FROM tabel_internal")

    monkeypatch.setattr(InventoryService, "create_component", broken)
    workbook = Workbook()
    sheet = workbook.active
    for row, (label, value) in enumerate([
        ("Nama Unit", "U"), ("Merek", "B"), ("Model", "M"), ("Tahun Pengadaan", 2024), ("Bulan Pengadaan", 1),
        ("Divisi", "Tsunami"), ("Jumlah Total", 1), ("Pakai SN", "Ya"), ("Nomor Seri", None), (1, "A"),
    ], 1):
        sheet.cell(row, 1, label)
        sheet.cell(row, 2, value)
    buffer = io.BytesIO()
    workbook.save(buffer)
    result = import_file(api, buffer.getvalue()).json()
    assert result["created"] == 0
    assert result["errors"] == ["Sheet 'Sheet': Gagal membuat unit karena kesalahan pada server"]


def test_s15_mail_error_hides_technical_details(api, mailbox):
    mailbox.error = "rahasia: server internal 10.1.2.3 menolak"
    response = api.post("/reminders/test-smtp", json={})
    assert response.status_code == 500 and "10.1.2.3" not in response.text
    assert "10.1.2.3" not in str(api.data(api.get("/reminders/logs")))


# ── S14: header keamanan ──

EXPECTED_HEADERS = {
    "x-content-type-options": "nosniff",
    "x-frame-options": "DENY",
    "referrer-policy": "strict-origin-when-cross-origin",
}


def test_s14_headers_on_api_uploads_and_errors(api, client):
    saved = api.data(upload(api, "a.png", picture("PNG")))["url"]
    responses = {
        "api": api.get("/borrowers"), "tanpa login": client.get(f"{V1}/borrowers"),
        "tidak ada": client.get("/tidak-ada"), "unggahan": client.get(f"/uploads/{saved}"),
        "docs": client.get("/docs"),
    }
    for label, response in responses.items():
        for name, value in EXPECTED_HEADERS.items():
            assert response.headers.get(name) == value, (label, name)
        assert "strict-transport-security" not in response.headers, label
    assert responses["api"].headers["content-security-policy"].startswith("default-src 'none'")
    assert "content-security-policy" not in responses["docs"].headers  # Swagger memuat skripnya sendiri


def test_s14_headers_on_server_errors_and_https(api, monkeypatch):
    from app.services.borrower_service import BorrowerService

    secure = TestClient(app, base_url="https://testserver", raise_server_exceptions=False)
    assert secure.get("/health").headers["strict-transport-security"] == "max-age=31536000"

    def broken(*args, **kwargs):
        raise RuntimeError("rusak")

    monkeypatch.setattr(BorrowerService, "get_borrowers", broken)
    response = api.get("/borrowers")
    assert response.status_code == 500
    assert response.headers["x-content-type-options"] == "nosniff"


# ── S21: penghapusan data harus dikonfirmasi ──

def clear_data(answer: str | None) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, "-B", "clear_data.py"], cwd=BACKEND_DIR, capture_output=True, text=True,
        input=answer if answer is not None else "", timeout=60,
    )


@pytest.mark.parametrize("answer", [None, "", "y\n", "ya\n", "inventaris_bmkg\n"])
def test_s21_clear_data_does_nothing_without_the_database_name(api, answer):
    api.component(quantity=2)
    upload(api, "a.png", picture("PNG"))
    files = uploaded_files()

    result = clear_data(answer)

    assert result.returncode == 1 and "Tidak ada data yang dihapus" in result.stdout, result.stderr
    assert scalar("SELECT COUNT(*) FROM inventory_items") == 2 and uploaded_files() == files


def test_s21_clear_data_runs_after_confirmation(api):
    api.component(quantity=2)
    api.user()
    upload(api, "a.png", picture("PNG"))
    name = engine.url.database

    result = clear_data(f"{name}\n")

    assert result.returncode == 0, result.stdout + result.stderr
    assert name in result.stdout and settings.UPLOAD_DIR in result.stdout
    assert scalar("SELECT COUNT(*) FROM inventory_items") == 0
    assert [row[0] for row in query("SELECT username FROM users")] == ["admin"]
    assert uploaded_files() == set()
