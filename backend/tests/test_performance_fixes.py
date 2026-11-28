"""Perbaikan kinerja. Kode PERF-.. sama dengan yang dipakai di ../../AUDIT.md.

Yang diuji adalah jumlah perintah database dan perilakunya, bukan lamanya waktu,
sehingga hasilnya sama di komputer cepat maupun lambat.
"""
import asyncio
import io
import weakref
from datetime import datetime, timedelta
from pathlib import Path

import aiosmtplib
import pytest
from PIL import Image

from app.core import database, scheduler
from app.core.config import settings
from app.services.cleanup_service import run_cleanup
from helpers import captured_sql, day, execute, scalar
from make_thumbnails import make_missing_thumbnails

# Selisih kecil yang masih wajar antara data sedikit dan banyak
ALLOWED_GROWTH = 2


def _statements(call) -> int:
    with captured_sql() as statements:
        response = call()
    assert response.status_code < 300, response.text
    return len(statements)


# ── PERF-01: request bersamaan mengantre, tidak gagal ──

def test_perf01_waiting_requests_hold_no_connection(monkeypatch):
    monkeypatch.setattr(database, "REQUEST_SLOTS", 2)
    monkeypatch.setattr(database, "_queues", weakref.WeakKeyDictionary())

    async def scenario() -> int:
        active = peak = 0

        async def request():
            nonlocal active, peak
            provider = database.get_db()
            await anext(provider)
            active += 1
            peak = max(peak, active)
            await asyncio.sleep(0.02)
            active -= 1
            await provider.aclose()

        await asyncio.wait_for(asyncio.gather(*(request() for _ in range(10))), timeout=10)
        return peak

    assert asyncio.run(scenario()) == 2


def test_perf01_slots_leave_connections_spare():
    assert 0 < database.REQUEST_SLOTS < settings.DB_POOL_SIZE + settings.DB_MAX_OVERFLOW


# ── PERF-02: pengingat ──

def _overdue(api, count: int) -> None:
    unit = api.component(quantity=count)
    for item in unit["item_ids"]:
        api.borrowed(unit, [item], borrow_date=day(-9), expected_return_date=day(-2))


def test_perf02_reminder_reads_do_not_grow_with_borrows(api, mailbox):
    def reads() -> int:
        with captured_sql() as statements:
            api.data(api.post("/reminders/trigger-check?force=true"))
        return sum(1 for s in statements if s.upper().startswith("SELECT"))

    _overdue(api, 2)
    few = reads()
    _overdue(api, 8)
    assert reads() <= few + ALLOWED_GROWTH


def test_perf02_emails_are_sent_a_few_at_a_time(api, monkeypatch):
    _overdue(api, 7)
    running = peak = 0

    async def slow_send(message, **options):
        nonlocal running, peak
        running += 1
        peak = max(peak, running)
        await asyncio.sleep(0.05)
        running -= 1

    monkeypatch.setattr(aiosmtplib, "send", slow_send)
    monkeypatch.setattr(settings, "REMINDER_CONCURRENCY", 3)
    assert api.data(api.post("/reminders/trigger-check"))["emails_sent"] == 7
    assert peak == 3
    assert scalar("SELECT COUNT(*) FROM email_notification_logs WHERE status = 'success'") == 7


# ── PERF-05, 06, 08: perintah database tidak naik mengikuti jumlah barang ──

def _inventory_costs(api, size: int) -> dict[str, int]:
    serials = [f"A-{size}-{i}" for i in range(size)]
    unit = api.component(quantity=size, serial_numbers=serials)
    body = {
        "item_name": f"Kabel {size}", "brand": "M", "model": "T", "procurement_year": 2024, "procurement_month": 1,
        "division": "Gempa Bumi", "total_quantity": size, "has_serial_number": False,
    }
    costs = {"buat unit": _statements(lambda: api.post("/inventory/components", json=body))}
    more = [f"B-{size}-{i}" for i in range(size)]
    costs["tambah barang"] = _statements(
        lambda: api.post(f"/inventory/components/{unit['id']}/items", json={"serial_numbers": more}))
    costs["kurangi jumlah"] = _statements(
        lambda: api.put(f"/inventory/components/{unit['id']}", json={"total_quantity": size}))
    costs["hapus unit"] = _statements(lambda: api.delete(f"/inventory/components/{unit['id']}"))
    return costs


def test_perf05_perf06_inventory_changes_are_batched(api):
    small = _inventory_costs(api, 2)
    large = _inventory_costs(api, 30)
    growing = {name: (small[name], large[name]) for name in small
               if name != "hapus unit" and large[name] > small[name] + ALLOWED_GROWTH}
    assert not growing, f"perintah database naik mengikuti jumlah barang (2 → 30): {growing}"


def test_perf08_borrowing_many_items_is_batched(api):
    def cost(size: int) -> int:
        unit = api.component(quantity=size)
        body = api.borrow_body(unit, unit["item_ids"])
        return _statements(lambda: api.post("/borrow/transactions", json=body))

    small, large = cost(2), cost(30)
    assert large <= small + ALLOWED_GROWTH, (small, large)


def test_perf06_changes_answer_without_the_item_list(api):
    unit = api.component(quantity=4)
    added = api.data(api.post(f"/inventory/components/{unit['id']}/items", json={"serial_numbers": ["BARU-1"]}))
    changed = api.data(api.put(f"/inventory/components/{unit['id']}", json={"notes": "diubah"}))
    for answer in (added, changed):
        assert answer["items"] == [] and answer["total_quantity"] == 5 and answer["available_quantity"] == 5
    assert len(api.items(unit["id"])) == 5


def test_perf05_items_with_history_are_still_kept(api):
    unit = api.component(quantity=4)
    used = unit["item_ids"][0]
    borrow = api.borrowed(unit, [used])
    api.verified_return(borrow)
    api.data(api.put(f"/inventory/components/{unit['id']}", json={"total_quantity": 1}))
    # Barang berhistori hanya ditandai terhapus; yang belum pernah dipakai benar-benar dihapus
    kept = scalar("SELECT COUNT(*) FROM inventory_items WHERE inventory_component_id = :c", c=unit["id"])
    active = scalar(
        "SELECT COUNT(*) FROM inventory_items WHERE inventory_component_id = :c AND deleted_at IS NULL", c=unit["id"])
    assert active == 1 and scalar("SELECT COUNT(*) FROM borrow_detail_items WHERE inventory_item_id = :i", i=used) == 1
    assert kept >= active


# ── PERF-10: gambar kecil ──

def _picture(image_format: str, size=(800, 400), mode="RGB") -> bytes:
    buffer = io.BytesIO()
    Image.new(mode, size).save(buffer, image_format)
    return buffer.getvalue()


def _upload_photo(api, name: str, contents: bytes) -> tuple[Path, Path]:
    saved = api.data(api.post("/uploads", files={"file": (name, contents)}))
    photo = Path(settings.UPLOAD_DIR) / saved["url"]
    return photo, photo.parent / "thumbs" / f"{photo.stem}.jpg"


@pytest.mark.parametrize("name, image_format, mode", [
    ("a.jpg", "JPEG", "RGB"), ("a.png", "PNG", "RGBA"), ("a.webp", "WEBP", "RGB"),
])
def test_perf10_uploaded_photo_gets_a_small_copy(api, name, image_format, mode):
    photo, thumb = _upload_photo(api, name, _picture(image_format, mode=mode))
    with Image.open(thumb) as small, Image.open(photo) as full:
        assert small.format == "JPEG" and small.size == (160, 80) and full.size == (800, 400)


def test_perf10_script_fills_in_missing_small_copies(api):
    _, thumb = _upload_photo(api, "lama.jpg", _picture("JPEG"))
    thumb.unlink()
    broken = thumb.parent.parent / "rusak.jpg"
    broken.write_bytes(b"bukan gambar")
    try:
        made, failed = make_missing_thumbnails()
        assert thumb.exists() and made >= 1 and failed >= 1
        assert make_missing_thumbnails()[0] == 0  # aman dijalankan ulang
    finally:
        broken.unlink()


# ── PERF-13: pembersihan ──

def _old_rows(api) -> None:
    api.user()  # menghasilkan log aktivitas
    long_ago = datetime.now() - timedelta(days=400)
    execute("UPDATE activity_logs SET created_at = :t", t=long_ago)
    execute("UPDATE refresh_tokens SET expires_at = :t", t=long_ago)
    api.login()  # satu token yang masih berlaku


def test_perf13_dead_tokens_are_removed_and_logs_kept_by_default(api, db):
    _old_rows(api)
    logs = scalar("SELECT COUNT(*) FROM activity_logs")
    removed = run_cleanup(db)
    assert removed["refresh_tokens"] >= 1 and removed["activity_logs"] == removed["email_logs"] == 0
    assert scalar("SELECT COUNT(*) FROM refresh_tokens") == 1
    assert scalar("SELECT COUNT(*) FROM activity_logs") == logs


def test_perf13_old_logs_are_removed_when_a_period_is_set(api, db, monkeypatch):
    _old_rows(api)
    recent = scalar("SELECT COUNT(*) FROM activity_logs WHERE created_at > :t", t=datetime.now() - timedelta(days=365))
    monkeypatch.setattr(settings, "ACTIVITY_LOG_RETENTION_DAYS", 365)
    assert run_cleanup(db)["activity_logs"] >= 1
    assert scalar("SELECT COUNT(*) FROM activity_logs") == recent


def test_perf13_cleanup_runs_even_without_email(monkeypatch):
    monkeypatch.setattr(settings, "SMTP_ENABLED", False)

    async def scenario():
        scheduler.start_scheduler()
        try:
            jobs = {job.id for job in scheduler.scheduler.get_jobs()}
            assert scheduler.scheduler.running and jobs == {scheduler.CLEANUP_JOB_ID}
            assert not scheduler.reminder_scheduler_running()
        finally:
            scheduler.stop_scheduler()
            await asyncio.sleep(0)  # penghentian diproses oleh event loop

    asyncio.run(scenario())


# ── PERF-14: kompresi ──

def test_perf14_large_api_answers_are_compressed(api, client):
    for _ in range(15):
        api.officer()
    headers = {**api.headers, "Accept-Encoding": "gzip"}
    large = client.get("/api/v1/officers?size=100", headers=headers)
    assert large.headers.get("content-encoding") == "gzip" and len(large.json()["data"]) == 15
    small = client.get("/api/v1/inventory/statuses?x=1", headers=headers)
    assert "content-encoding" not in small.headers or len(small.content) >= 1024


def test_perf14_uploaded_files_are_not_compressed_again(api, client):
    saved = api.data(api.post("/uploads", files={"file": ("a.png", _picture("PNG", mode="RGBA"))}))
    response = client.get(f"/uploads/{saved['url']}", headers={"Accept-Encoding": "gzip"})
    assert response.status_code == 200 and "content-encoding" not in response.headers
