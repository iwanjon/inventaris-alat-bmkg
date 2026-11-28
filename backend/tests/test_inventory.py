"""Unit inventaris, barang per nomor seri, import Excel, dan upload foto."""
import io

import pytest
from openpyxl import Workbook, load_workbook
from PIL import Image

from helpers import scalar


def counts() -> tuple[int, int]:
    return scalar("SELECT COUNT(*) FROM inventory_components"), scalar("SELECT COUNT(*) FROM inventory_items")


def active_items(component_id: int) -> int:
    """Barang yang dihitung dalam total_quantity (bukan dihapuskan/dilimpahkan)."""
    return scalar(
        "SELECT COUNT(*) FROM inventory_items WHERE inventory_component_id = :c "
        "AND deleted_at IS NULL AND status_id <> 6", c=component_id)


def test_create_component_with_items(api):
    unit = api.component(quantity=4)
    assert unit["total_quantity"] == unit["available_quantity"] == 4
    assert unit["status"] == "Available" and len(unit["item_ids"]) == 4


def test_missing_serial_number_saves_nothing(api):
    before = counts()
    response = api.post("/inventory/components", json={
        "item_name": "U", "brand": "B", "model": "M", "procurement_year": 2024, "procurement_month": 1,
        "division": "Tsunami", "total_quantity": 3, "serial_numbers": ["a", "", "c"]})
    assert response.status_code == 400 and "ke-2" in response.json()["detail"]
    assert counts() == before


def test_increase_quantity_requires_serials_and_saves_nothing_on_error(api):
    unit = api.component(quantity=2)
    response = api.put(f"/inventory/components/{unit['id']}", json={"total_quantity": 4, "supplier": "X"})
    assert response.status_code == 400
    assert api.shown_component(unit["id"])["total_quantity"] == 2
    assert api.shown_component(unit["id"])["supplier"] is None

    response = api.put(f"/inventory/components/{unit['id']}",
                       json={"total_quantity": 4, "serial_numbers": ["", "", "N3", "N4"]})
    assert api.data(response)["total_quantity"] == 4 and active_items(unit["id"]) == 4


def test_lower_quantity_removes_unused_items(api):
    unit = api.component(quantity=4)
    api.data(api.put(f"/inventory/components/{unit['id']}", json={"total_quantity": 2}))
    assert scalar("SELECT COUNT(*) FROM inventory_items WHERE inventory_component_id = :c", c=unit["id"]) == 2


def test_lower_quantity_keeps_items_that_have_history(api):
    unit = api.component(quantity=3)
    last = unit["item_ids"][-1]
    api.verified_return(api.borrowed(unit, [last]))

    assert api.put(f"/inventory/components/{unit['id']}", json={"total_quantity": 2}).status_code == 200

    assert api.item_status(last) == "Deleted"
    assert active_items(unit["id"]) == 2
    assert api.data(api.get(f"/inventory/items/{last}/history"))


def test_cannot_lower_quantity_below_borrowed_items(api):
    unit = api.component(quantity=3)
    api.borrowed(unit, unit["item_ids"][:2])
    assert api.put(f"/inventory/components/{unit['id']}", json={"total_quantity": 1}).status_code == 400
    assert api.shown_component(unit["id"])["total_quantity"] == 3


def test_add_items(api):
    unit = api.component(quantity=1)
    url = f"/inventory/components/{unit['id']}/items"
    assert api.data(api.post(url, json={"serial_numbers": [" BARU "]}))["total_quantity"] == 2
    assert api.post(url, json={"serial_numbers": ["BARU"]}).status_code == 409
    assert api.post(url, json={"serial_numbers": ["x", "x"]}).status_code == 400
    assert api.post(url, json={"serial_numbers": ["y" * 101]}).status_code == 422


def test_delete_component_only_when_idle(api):
    unit = api.component(quantity=2)
    borrow = api.borrowed(unit, unit["item_ids"][:1])
    assert api.delete(f"/inventory/components/{unit['id']}").status_code == 409
    api.verified_return(borrow)
    assert api.delete(f"/inventory/components/{unit['id']}").status_code == 200
    assert api.data(api.get("/inventory/components")) == []


def test_item_status_can_be_toggled_and_deleted(api):
    unit = api.component(quantity=2)
    item = unit["item_ids"][0]
    assert api.data(api.put(f"/inventory/items/{item}", json={"status_id": 4}))["status"] == "Broken"
    assert api.put(f"/inventory/items/{item}", json={"status_id": 2}).status_code == 400
    assert api.delete(f"/inventory/items/{item}").status_code == 200
    assert api.shown_component(unit["id"])["total_quantity"] == 1
    assert scalar("SELECT user_id FROM item_status_history ORDER BY id DESC LIMIT 1") is not None


@pytest.mark.parametrize("field", ["item_name", "total_quantity", "procurement_month", "division", "bmn_status"])
def test_component_required_fields_cannot_be_null(api, field):
    unit = api.component(quantity=1)
    assert api.put(f"/inventory/components/{unit['id']}", json={field: None}).status_code == 422


def test_only_admin_sees_deleted_items(api, client):
    unit = api.component(quantity=2)
    api.delete(f"/inventory/items/{unit['item_ids'][0]}")
    for url in (f"/api/v1/inventory/components/{unit['id']}/items", "/api/v1/inventory/items"):
        visitor = client.get(url)
        assert visitor.status_code == 200 and len(visitor.json()["data"]) == 1, url
    assert len(api.items(unit["id"])) == 2
    assert len(api.data(api.get("/inventory/items"))) == 2


# ── Excel ──

XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def _upload(api, workbook: Workbook):
    buffer = io.BytesIO()
    workbook.save(buffer)
    return api.post("/inventory/components/import", files={"file": ("data.xlsx", buffer.getvalue(), XLSX)})


def _filled_template(api) -> Workbook:
    response = api.get("/inventory/components/template")
    assert response.status_code == 200
    workbook = load_workbook(io.BytesIO(response.content))
    sheet = workbook["Unit_1"]
    for row, value in enumerate(["Sensor", "Merek", "Tipe", "spek", 2023, 4, "PT", "Tsunami", 2], 1):
        sheet.cell(row, 2, value)
    sheet.cell(15, 2, "X-1")
    sheet.cell(16, 2, "X-2")
    return workbook


def test_downloaded_template_can_be_imported(api):
    result = _upload(api, _filled_template(api)).json()
    assert result["created"] == 1, result
    assert any(c["item_name"] == "Sensor" for c in api.data(api.get("/inventory/components")))


def test_import_reports_bad_sheets_and_keeps_good_ones(api):
    workbook = _filled_template(api)
    workbook["Unit_2"].cell(1, 2, "Rusak")  # data tidak lengkap
    result = _upload(api, workbook).json()
    assert result["created"] == 1
    assert any("Unit_2" in message for message in result["errors"])


def test_import_rejects_non_excel(api):
    response = api.post("/inventory/components/import", files={"file": ("a.txt", b"x")})
    assert response.status_code == 400


# ── Upload foto ──

def _image(image_format: str, size=(20, 20), mode="RGB") -> bytes:
    buffer = io.BytesIO()
    Image.new(mode, size).save(buffer, image_format)
    return buffer.getvalue()


def test_photo_upload_resizes_large_images(api):
    response = api.post("/uploads", files={"file": ("besar.jpg", _image("JPEG", (3000, 1500)))})
    saved = api.data(response)
    with Image.open(saved["absolute_path"]) as image:
        assert image.size == (1920, 960)


def test_photo_upload_rejects_other_extensions_and_anonymous(api, client):
    assert api.post("/uploads", files={"file": ("a.exe", b"MZ")}).status_code == 400
    assert client.post("/api/v1/uploads", files={"file": ("a.png", _image("PNG"))}).status_code == 401


# ── Status unit yang tersimpan ──

def test_adding_items_updates_stored_unit_status(api):
    unit = api.component(quantity=1)
    api.put(f"/inventory/items/{unit['item_ids'][0]}", json={"status_id": 4})
    assert api.stored_component_status(unit["id"]) == "Broken"
    api.data(api.post(f"/inventory/components/{unit['id']}/items", json={"serial_numbers": ["BARU"]}))
    assert api.stored_component_status(unit["id"]) == "Available"


def test_changing_quantity_updates_stored_unit_status(api):
    unit = api.component(quantity=2)
    first, second = unit["item_ids"]
    api.put(f"/inventory/items/{first}", json={"status_id": 4})
    api.put(f"/inventory/items/{second}", json={"status_id": 4})
    url = f"/inventory/components/{unit['id']}"
    api.data(api.put(url, json={"total_quantity": 3, "serial_numbers": ["", "", "BARU"]}))
    assert api.stored_component_status(unit["id"]) == "Available"

    api.data(api.put(url, json={"total_quantity": 2}))  # barang baru yang tersedia dibuang lagi
    assert api.stored_component_status(unit["id"]) == "Broken"
    assert api.shown_component(unit["id"])["status"] == "Broken"

