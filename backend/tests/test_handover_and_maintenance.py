"""Pelimpahan ke UPT dan pemeliharaan."""
import pytest

from helpers import day, scalar


def statuses(api, ids) -> set[str]:
    return {api.item_status(i) for i in ids}


# ── Pelimpahan ──

def test_handover_flow_reduces_quantity(api):
    unit = api.component(quantity=3)
    ids = unit["item_ids"][:2]
    record = api.handover(ids, upt_id=api.upt()["id"])
    assert record["status"] == "Draft" and statuses(api, ids) == {"On Hold"}
    assert api.put(f"/handovers/{record['id']}/complete").status_code == 409  # belum ada dokumen

    api.data(api.upload_document("handover", record["id"]))
    record = api.data(api.put(f"/handovers/{record['id']}/complete"))

    assert record["status"] == "Transferred" and statuses(api, ids) == {"Transferred"}
    assert api.shown_component(unit["id"])["total_quantity"] == 1


@pytest.mark.parametrize("action", ["cancel", "delete"])
def test_cancel_or_delete_draft_releases_items(api, action):
    unit = api.component()
    ids = unit["item_ids"][:2]
    record = api.handover(ids)
    if action == "cancel":
        api.data(api.put(f"/handovers/{record['id']}/cancel"))
    else:
        assert api.delete(f"/handovers/{record['id']}").status_code == 200
    assert statuses(api, ids) == {"Available"}


def test_edit_draft_handover(api):
    unit = api.component(quantity=2)
    first, second = unit["item_ids"]
    record = api.handover([first])
    api.data(api.put(f"/handovers/{record['id']}", json={"items": [{"inventory_item_id": second}], "notes": "baru"}))
    assert api.item_status(first) == "Available" and api.item_status(second) == "On Hold"


def test_handover_validation(api):
    unit = api.component(quantity=2)
    item = unit["item_ids"][0]
    cases = [
        (api.handover_body([item, item]), 400),
        (api.handover_body([999999]), 404),
        (api.handover_body([item], upt_id=999999), 404),
        (api.handover_body([item], issued_by=999999), 404),
    ]
    for body, status in cases:
        assert api.post("/handovers", json=body).status_code == status, body
    assert api.item_status(item) == "Available"


def test_transferred_handover_cannot_change(api):
    unit = api.component()
    record = api.completed_handover(unit["item_ids"][:1])
    assert api.put(f"/handovers/{record['id']}/cancel").status_code == 409
    assert api.delete(f"/handovers/{record['id']}").status_code == 409


# ── Pemeliharaan ──

def test_maintenance_complete_makes_items_available(api):
    unit = api.component()
    ids = unit["item_ids"][:2]
    record = api.maintenance(unit, ids)
    assert statuses(api, ids) == {"Maintenance"}
    url = f"/maintenance/{record['id']}"
    assert api.put(url, json={"status": "Completed"}).status_code == 422  # tanggal selesai wajib
    api.data(api.put(url, json={"status": "Completed", "end_date": day()}))
    assert statuses(api, ids) == {"Available"}
    assert api.put(url, json={"description": "x"}).status_code == 409


def test_maintenance_cancel_restores_previous_status(api):
    unit = api.component()
    item = unit["item_ids"][0]
    api.data(api.put(f"/inventory/items/{item}", json={"status_id": 4}))  # Rusak
    record = api.maintenance(unit, [item])
    api.data(api.put(f"/maintenance/{record['id']}", json={"status": "Cancelled"}))
    assert api.item_status(item) == "Broken"


@pytest.mark.parametrize("status", ["Cancelled", "completed", "apa saja"])
def test_maintenance_rejects_invalid_status_on_create(api, status):
    unit = api.component()
    body = api.maintenance_body(unit, unit["item_ids"][:1], status=status, end_date=day())
    assert api.post("/maintenance", json=body).status_code == 422
    assert api.item_status(unit["item_ids"][0]) == "Available"


def test_maintenance_items_must_belong_to_the_unit(api):
    unit, other = api.component(), api.component()
    assert api.post("/maintenance", json=api.maintenance_body(unit, other["item_ids"][:1])).status_code == 400
    assert api.post("/maintenance", json=api.maintenance_body(unit, [999999])).status_code == 400
    mixed = api.maintenance_body(unit, [unit["item_ids"][0], 999999])
    assert api.post("/maintenance", json=mixed).status_code == 404
    assert scalar("SELECT COUNT(*) FROM maintenance") == 0


def test_borrowed_item_cannot_be_maintained(api):
    unit = api.component()
    api.borrowed(unit, unit["item_ids"][:1])
    assert api.post("/maintenance", json=api.maintenance_body(unit, unit["item_ids"][:1])).status_code == 400


# ── Status unit ──

@pytest.mark.parametrize("item_statuses, expected", [
    ((1, 2), "Available"), ((7, 2), "On Hold"), ((2, 3), "Borrowed"), ((3, 4), "Maintenance"), ((4, 4), "Broken"),
])
def test_unit_status_is_the_same_on_screen_and_in_database(api, db, item_statuses, expected):
    from app.services.inventory_service import InventoryService
    from helpers import execute

    unit = api.component(quantity=2)
    for item, status in zip(unit["item_ids"], item_statuses):
        execute("UPDATE inventory_items SET status_id = :s WHERE id = :i", s=status, i=item)
    InventoryService().recompute_component_status(db, unit["id"])

    assert api.stored_component_status(unit["id"]) == expected
    assert api.shown_component(unit["id"])["status"] == expected
