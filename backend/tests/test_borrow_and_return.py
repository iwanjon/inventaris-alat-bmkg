"""Peminjaman, perpanjangan, dan pengembalian."""
import pytest

from helpers import day, scalar

BORROW = "/borrow/transactions"


def statuses(api, ids) -> set[str]:
    return {api.item_status(i) for i in ids}


# ── Alur utama ──

def test_borrow_and_return_flow(api):
    unit = api.component(quantity=3)
    ids = unit["item_ids"][:2]

    borrow = api.borrow(unit, ids)
    assert borrow["status"] == "Pending" and statuses(api, ids) == {"On Hold"}
    assert borrow["transaction_number"].startswith("PJ-")

    # Persetujuan butuh dokumen tertandatangan
    assert api.put(f"{BORROW}/{borrow['id']}/approve").status_code == 409
    api.data(api.upload_document("borrow", borrow["id"]))
    borrow = api.data(api.put(f"{BORROW}/{borrow['id']}/approve"))
    assert borrow["status"] == "Borrowed" and statuses(api, ids) == {"Borrowed"}

    record = api.create_return(borrow)
    assert record["status"] == "Pending" and statuses(api, ids) == {"Borrowed"}
    assert api.put(f"/returns/{record['id']}/verify").status_code == 409
    api.data(api.upload_document("return", record["id"]))
    record = api.data(api.put(f"/returns/{record['id']}/verify"))

    assert record["status"] == "Completed" and statuses(api, ids) == {"Available"}
    assert api.data(api.get(f"{BORROW}/{borrow['id']}"))["status"] == "Returned"


def test_reject_and_cancel_release_the_items(api):
    unit = api.component(quantity=2)
    first, second = unit["item_ids"]
    rejected = api.borrow(unit, [first])
    api.data(api.put(f"{BORROW}/{rejected['id']}/reject", json={"reason": "tidak lengkap"}))
    cancelled = api.borrowed(unit, [second])
    api.data(api.put(f"{BORROW}/{cancelled['id']}/cancel"))
    assert statuses(api, unit["item_ids"]) == {"Available"}


def test_approval_reason_is_logged(api):
    unit = api.component()
    borrow = api.borrow(unit, unit["item_ids"][:1])
    api.data(api.upload_document("borrow", borrow["id"]))
    api.data(api.put(f"{BORROW}/{borrow['id']}/approve", json={"reason": "disetujui kepala"}))
    assert "disetujui kepala" in scalar("SELECT activity FROM activity_logs ORDER BY id DESC LIMIT 1")


# ── Validasi ──

def test_unavailable_item_cannot_be_borrowed(api):
    unit = api.component()
    api.borrow(unit, unit["item_ids"][:1])
    response = api.post(BORROW, json=api.borrow_body(unit, unit["item_ids"][:1]))
    assert response.status_code == 409


def test_same_item_twice_is_rejected(api):
    unit = api.component()
    item = unit["item_ids"][0]
    response = api.post(BORROW, json=api.borrow_body(unit, [item, item]))
    assert response.status_code == 400 and "lebih dari sekali" in response.json()["detail"]
    assert api.item_status(item) == "Available"


@pytest.mark.parametrize("change, status", [
    ({"borrower_id": 999999}, 404),
    ({"issued_by": 999999}, 404),
    ({"expected_return_date": "2000-01-01"}, 422),
    ({"item_description": ""}, 422),
])
def test_invalid_borrow_requests(api, change, status):
    unit = api.component()
    body = {**api.borrow_body(unit, unit["item_ids"][:1]), **change}
    assert api.post(BORROW, json=body).status_code == status


def test_edit_pending_borrow_swaps_items(api):
    unit = api.component(quantity=3)
    first, second, third = unit["item_ids"]
    borrow = api.borrow(unit, [first])
    body = {"details": [{"inventory_component_id": unit["id"], "inventory_item_ids": [second, third]}]}
    api.data(api.put(f"{BORROW}/{borrow['id']}", json=body))
    assert api.item_status(first) == "Available" and statuses(api, [second, third]) == {"On Hold"}


def test_items_of_an_approved_borrow_cannot_be_edited(api):
    unit = api.component()
    borrow = api.borrowed(unit, unit["item_ids"][:1])
    assert api.put(f"{BORROW}/{borrow['id']}", json={"purpose": "lain"}).status_code == 400
    assert api.put(f"{BORROW}/{borrow['id']}", json={"expected_return_date": day(20)}).status_code == 200


def test_bulk_delete_only_pending(api):
    unit = api.component()
    pending = api.borrow(unit, unit["item_ids"][:1])
    active = api.borrowed(unit, unit["item_ids"][1:2])
    assert api.delete(f"{BORROW}/bulk", json={"ids": [pending["id"], active["id"]]}).status_code == 409
    assert api.delete(f"{BORROW}/bulk", json={"ids": [pending["id"]]}).status_code == 200
    assert api.item_status(unit["item_ids"][0]) == "Available"


def test_list_filters_and_invalid_dates(api):
    unit = api.component()
    borrow = api.borrow(unit, unit["item_ids"][:1])
    found = api.data(api.get(f"{BORROW}?search={borrow['transaction_number']}&status=Pending&start_date={day(-1)}"))
    assert [row["id"] for row in found] == [borrow["id"]]
    for url in (BORROW, "/returns"):
        response = api.get(f"{url}?start_date=salah")
        assert response.status_code == 422 and "YYYY-MM-DD" in response.json()["detail"]


def test_finished_borrow_keeps_old_names(api):
    """Arsip: perubahan data master tidak mengubah tampilan transaksi selesai."""
    borrower = api.borrower(borrower_name="Nama Lama")
    unit = api.component()
    borrow = api.borrowed(unit, unit["item_ids"][:1], borrower_id=borrower["id"])
    api.verified_return(borrow)
    api.data(api.put(f"/borrowers/{borrower['id']}", json={"borrower_name": "Nama Baru"}))
    assert api.data(api.get(f"{BORROW}/{borrow['id']}"))["borrower"]["borrower_name"] == "Nama Lama"


# ── Perpanjangan ──

def test_extension_flow(api):
    unit = api.component()
    borrow = api.borrowed(unit, unit["item_ids"][:1])
    url = f"{BORROW}/{borrow['id']}/extensions"
    assert api.post(url, json={"requested_return_date": day(1), "reason": "x"}).status_code == 422
    extension = api.data(api.post(url, json={"requested_return_date": day(9), "reason": "masih dipakai"}))
    assert api.post(url, json={"requested_return_date": day(10), "reason": "lagi"}).status_code == 409
    api.data(api.put(f"{url}/{extension['id']}/approve"))
    assert api.data(api.get(f"{BORROW}/{borrow['id']}"))["expected_return_date"] == day(9)


# ── Pengembalian ──

def test_damaged_items_need_a_note_and_become_broken(api):
    unit = api.component()
    borrow = api.borrowed(unit, unit["item_ids"][:1])
    assert api.post("/returns", json=api.return_body(borrow, condition="Damaged")).status_code == 422
    api.verified_return(borrow, condition="Damaged", notes="layar retak")
    assert api.item_status(unit["item_ids"][0]) == "Broken"


def test_return_must_contain_exactly_the_borrowed_items(api):
    unit = api.component(quantity=2)
    borrow = api.borrowed(unit, unit["item_ids"])
    body = api.return_body(borrow)
    body["details"][0]["items"] = body["details"][0]["items"][:1]
    assert api.post("/returns", json=body).status_code == 409
    body = api.return_body(borrow)
    body["details"][0]["items"] += body["details"][0]["items"][:1]
    assert api.post("/returns", json=body).status_code == 400


def test_late_return_needs_a_reason(api):
    unit = api.component()
    borrow = api.borrowed(unit, unit["item_ids"][:1])
    assert api.post("/returns", json=api.return_body(borrow, return_date=day(30))).status_code == 422
    late = api.create_return(borrow, return_date=day(30), late_reason="hujan")
    assert late["is_late"] and late["days_late"] == 25


def test_only_one_active_return_and_a_new_one_after_rejection(api):
    unit = api.component()
    borrow = api.borrowed(unit, unit["item_ids"][:1])
    first = api.create_return(borrow)
    assert api.post("/returns", json=api.return_body(borrow)).status_code == 409
    api.data(api.put(f"/returns/{first['id']}/reject"))

    second = api.verified_return(borrow)

    assert second["status"] == "Completed"
    assert api.data(api.get(f"/returns/{first['id']}"))["status"] == "Cancelled"
    assert api.data(api.get(f"{BORROW}/{borrow['id']}"))["status"] == "Returned"


def test_pending_return_can_be_edited_and_deleted(api):
    unit = api.component()
    borrow = api.borrowed(unit, unit["item_ids"][:1])
    record = api.create_return(borrow)
    assert api.put(f"/returns/{record['id']}", json={"return_date": day(-30)}).status_code == 422
    assert api.delete(f"/returns/{record['id']}").status_code == 200
    assert api.item_status(unit["item_ids"][0]) == "Borrowed"
