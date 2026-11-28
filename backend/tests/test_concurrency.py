"""Aksi bersamaan pada MySQL asli: tidak boleh ada barang terpakai ganda atau error 500."""
from collections import Counter

import pytest
from fastapi.testclient import TestClient

from app.main import app
from helpers import Api, day, run_together, scalar

PEOPLE = 8


def together(api, action, count: int = PEOPLE) -> Counter:
    """Jalankan `action(client, index)` bersamaan; kembalikan jumlah per status HTTP."""
    clients = []
    for _ in range(count):
        client = Api(TestClient(app, raise_server_exceptions=False))
        client.headers = api.headers
        clients.append(client)
    responses = run_together(count, lambda i: action(clients[i], i))
    result = Counter(r.status_code for r in responses)
    assert max(result) < 500, [r.text for r in responses if r.status_code >= 500]
    return result


def holders(item_id: int) -> int:
    """Banyaknya transaksi aktif yang sedang memegang satu barang."""
    return scalar(
        """SELECT
          (SELECT COUNT(*) FROM borrow_detail_items b JOIN borrow_details d ON d.id = b.borrow_detail_id
             JOIN borrow_transactions t ON t.id = d.borrow_id
             WHERE b.inventory_item_id = :i AND t.status IN ('Pending', 'Borrowed'))
        + (SELECT COUNT(*) FROM handover_items h JOIN handovers x ON x.id = h.handover_id
             WHERE h.inventory_item_id = :i AND x.status = 'Draft')
        + (SELECT COUNT(*) FROM maintenance_items mi JOIN maintenance m ON m.id = mi.maintenance_id
             WHERE mi.inventory_item_id = :i AND m.status = 'In Progress')""", i=item_id)


def test_first_transactions_of_the_day_get_unique_numbers(api):
    unit = api.component(quantity=PEOPLE)
    bodies = [api.borrow_body(unit, [item]) for item in unit["item_ids"]]
    result = together(api, lambda c, i: c.post("/borrow/transactions", json=bodies[i]))
    assert result == {201: PEOPLE}
    assert scalar("SELECT COUNT(DISTINCT transaction_number) FROM borrow_transactions") == PEOPLE


@pytest.mark.parametrize("attempt", range(3))
def test_one_item_can_only_be_borrowed_once(api, attempt):
    unit = api.component()
    item = unit["item_ids"][0]
    body = api.borrow_body(unit, [item])
    result = together(api, lambda c, i: c.post("/borrow/transactions", json=body))
    assert result[201] == 1 and holders(item) == 1, result


def test_borrow_handover_and_maintenance_compete_for_one_item(api):
    unit = api.component()
    item = unit["item_ids"][0]
    requests = [
        ("/borrow/transactions", api.borrow_body(unit, [item])),
        ("/handovers", api.handover_body([item])),
        ("/maintenance", api.maintenance_body(unit, [item])),
    ]
    result = together(api, lambda c, i: c.post(requests[i % 3][0], json=requests[i % 3][1]), 9)
    assert result[201] == 1 and holders(item) == 1, result


def test_approve_and_reject_cannot_both_happen(api):
    unit = api.component()
    item = unit["item_ids"][0]
    borrow = api.borrow(unit, [item])
    api.data(api.upload_document("borrow", borrow["id"]))
    result = together(api, lambda c, i: c.put(f"/borrow/transactions/{borrow['id']}/{'approve' if i % 2 else 'reject'}"))
    assert result[200] == 1
    status = scalar("SELECT status FROM borrow_transactions WHERE id = :i", i=borrow["id"])
    assert (status, api.item_status(item)) in (("Borrowed", "Borrowed"), ("Cancelled", "Available"))


def test_one_return_per_borrow_and_verified_once(api):
    unit = api.component(quantity=2)
    borrow = api.borrowed(unit, unit["item_ids"])
    body = api.return_body(borrow)
    assert together(api, lambda c, i: c.post("/returns", json=body))[201] == 1

    return_id = scalar("SELECT id FROM returns")
    api.data(api.upload_document("return", return_id))
    result = together(api, lambda c, i: c.put(f"/returns/{return_id}/verify"))

    assert result[200] == 1
    assert scalar("SELECT COUNT(*) FROM item_status_history WHERE return_id = :r", r=return_id) == 2


def test_handover_completes_once(api):
    unit = api.component(quantity=5)
    record = api.handover(unit["item_ids"][:3])
    api.data(api.upload_document("handover", record["id"]))
    result = together(api, lambda c, i: c.put(f"/handovers/{record['id']}/complete"))
    assert result[200] == 1 and api.shown_component(unit["id"])["total_quantity"] == 2


def test_only_one_extension_is_stored(api):
    unit = api.component()
    borrow = api.borrowed(unit, unit["item_ids"][:1])
    body = {"requested_return_date": day(9), "reason": "x"}
    result = together(api, lambda c, i: c.post(f"/borrow/transactions/{borrow['id']}/extensions", json=body))
    assert result[201] == 1 and scalar("SELECT COUNT(*) FROM borrow_extensions") == 1


def test_duplicate_master_data_is_rejected_cleanly(api):
    body = {"borrower_type": "Internal", "borrower_name": "Sama", "position": "p", "nip": "999"}
    result = together(api, lambda c, i: c.post("/borrowers", json=body))
    assert result == {201: 1, 409: PEOPLE - 1}
