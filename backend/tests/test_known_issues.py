"""Bug yang BELUM diperbaiki. Penjelasan lengkap ada di ../../BACKLOG.md.

Setiap pengujian menyatakan perilaku yang BENAR, sehingga saat ini diharapkan gagal
(`xfail`). Setelah sebuah bug diperbaiki, pengujiannya akan "XPASS" dan dilaporkan
sebagai kegagalan: hapus penanda `@known_bug` agar menjadi pengujian biasa.

Kode (BUG-xx) sama dengan yang dipakai di BACKLOG.md.
"""
import pytest

from helpers import day, execute, scalar


def known_bug(code: str, summary: str, strict: bool = True):
    return pytest.mark.xfail(reason=f"{code}: {summary}", strict=strict, raises=AssertionError)


def rejected(response) -> None:
    assert response.status_code in (400, 404, 409, 422), f"diterima: {response.status_code} {response.text[:200]}"


# ── Status barang ──

@known_bug("BUG-01", "barang yang ditahan peminjaman bisa diubah manual menjadi Tersedia")
def test_reserved_item_cannot_be_made_available(api):
    unit = api.component()
    item = unit["item_ids"][0]
    api.borrow(unit, [item])
    rejected(api.put(f"/inventory/items/{item}", json={"status_id": 1}))


@known_bug("BUG-01", "barang yang sudah dilimpahkan bisa diaktifkan lagi")
def test_transferred_item_cannot_be_made_available(api):
    unit = api.component()
    item = unit["item_ids"][0]
    api.completed_handover([item])
    rejected(api.put(f"/inventory/items/{item}", json={"status_id": 1}))


@known_bug("BUG-01", "barang yang sudah dihapuskan bisa diaktifkan lagi")
def test_deleted_item_cannot_be_restored_by_status_change(api):
    unit = api.component()
    item = unit["item_ids"][0]
    api.delete(f"/inventory/items/{item}")
    rejected(api.put(f"/inventory/items/{item}", json={"status_id": 1}))


@known_bug("BUG-02", "peminjaman bisa dibatalkan walau ada pengembalian yang menunggu")
def test_borrow_with_pending_return_cannot_be_cancelled(api):
    unit = api.component()
    borrow = api.borrowed(unit, unit["item_ids"][:1])
    api.create_return(borrow)
    rejected(api.put(f"/borrow/transactions/{borrow['id']}/cancel"))


@known_bug("BUG-02", "pengembalian dari peminjaman yang dibatalkan masih bisa diverifikasi")
def test_return_of_cancelled_borrow_cannot_be_verified(api):
    unit = api.component()
    borrow = api.borrowed(unit, unit["item_ids"][:1])
    record = api.create_return(borrow)
    api.upload_document("return", record["id"])
    api.put(f"/borrow/transactions/{borrow['id']}/cancel")
    rejected(api.put(f"/returns/{record['id']}/verify"))


@known_bug("BUG-03", "barang dari unit yang sudah dihapus masih bisa dilimpahkan")
def test_items_of_deleted_unit_cannot_be_handed_over(api):
    unit = api.component()
    api.delete(f"/inventory/components/{unit['id']}")
    rejected(api.post("/handovers", json=api.handover_body(unit["item_ids"][:1])))


@known_bug("BUG-03", "barang dari unit yang sudah dihapus masih bisa dipelihara")
def test_items_of_deleted_unit_cannot_be_maintained(api):
    unit = api.component()
    api.delete(f"/inventory/components/{unit['id']}")
    rejected(api.post("/maintenance", json=api.maintenance_body(unit, unit["item_ids"][:1])))


@known_bug("BUG-04", "perpanjangan masih bisa disetujui setelah barang dikembalikan")
def test_extension_of_returned_borrow_cannot_be_approved(api):
    unit = api.component()
    borrow = api.borrowed(unit, unit["item_ids"][:1])
    url = f"/borrow/transactions/{borrow['id']}/extensions"
    extension = api.data(api.post(url, json={"requested_return_date": day(9), "reason": "x"}))
    api.verified_return(borrow)
    rejected(api.put(f"{url}/{extension['id']}/approve"))


# ── Status unit ──

@known_bug("BUG-05", "unit yang semua barangnya dilimpahkan: layar 'Available', database 'Broken'")
def test_fully_transferred_unit_has_one_status(api):
    unit = api.component(quantity=1)
    api.completed_handover(unit["item_ids"])
    execute("UPDATE inventory_components SET total_quantity = 0 WHERE id = :c", c=unit["id"])
    from app.core.database import SessionLocal
    from app.services.inventory_service import InventoryService

    session = SessionLocal()
    InventoryService().recompute_component_status(session, unit["id"])
    session.close()
    assert api.shown_component(unit["id"])["status"] == api.stored_component_status(unit["id"])


# ── Validasi ──

@known_bug("BUG-08", "tanggal selesai pemeliharaan boleh sebelum tanggal mulai")
def test_maintenance_cannot_end_before_it_starts(api):
    unit = api.component()
    body = api.maintenance_body(unit, unit["item_ids"][:1], status="Completed", end_date=day(-30))
    rejected(api.post("/maintenance", json=body))


@known_bug("BUG-09", "edit pengembalian bisa membuatnya terlambat tanpa alasan")
def test_editing_a_return_to_a_late_date_needs_a_reason(api):
    unit = api.component()
    borrow = api.borrowed(unit, unit["item_ids"][:1])
    record = api.create_return(borrow)
    rejected(api.put(f"/returns/{record['id']}", json={"return_date": day(60)}))


@known_bug("BUG-10", "petugas yang sudah dihapus masih bisa dipakai di transaksi baru")
def test_deleted_officer_cannot_be_used(api):
    officer, unit = api.officer(), api.component()
    api.delete(f"/officers/{officer['id']}")
    body = api.borrow_body(unit, unit["item_ids"][:1], issued_by=officer["id"])
    rejected(api.post("/borrow/transactions", json=body))


# ── Waktu, token, log, dan file ──

@known_bug("BUG-12", "waktu disimpan campur: sebagian UTC, sebagian waktu lokal", strict=False)
def test_timestamps_use_the_same_time_zone(api):
    # Lulus dengan sendirinya jika server database memakai UTC
    unit = api.component()
    borrow = api.borrowed(unit, unit["item_ids"][:1])
    api.verified_return(borrow)
    logged = scalar("SELECT MAX(created_at) FROM activity_logs")
    verified = scalar("SELECT verified_at FROM returns")
    assert abs((logged - verified).total_seconds()) < 300, f"log={logged} verifikasi={verified}"


@known_bug("BUG-15", "file dokumen tertinggal setelah peminjaman dihapus")
def test_deleting_a_borrow_removes_its_document(api):
    from pathlib import Path

    from app.core.config import settings

    unit = api.component()
    borrow = api.borrow(unit, unit["item_ids"][:1])
    path = Path(settings.UPLOAD_DIR) / api.data(api.upload_document("borrow", borrow["id"]))["signed_document"]
    assert path.exists()
    api.data(api.delete("/borrow/transactions/bulk", json={"ids": [borrow["id"]]}))
    assert not path.exists(), f"masih ada: {path.name}"
