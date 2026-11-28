"""Unit yang memakai nomor seri (wajib dan unik) dan unit tanpa nomor seri (cukup jumlah)."""
import io
import subprocess
import sys
from types import SimpleNamespace as Obj

import pytest
from openpyxl import load_workbook

from conftest import BACKEND_DIR
from helpers import execute, query, scalar

XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def body(**values) -> dict:
    return {"item_name": "Unit", "brand": "B", "model": "M", "procurement_year": 2024, "procurement_month": 1,
            "division": "Tsunami", "total_quantity": 2, **values}


def cable(api, quantity: int = 3) -> dict:
    """Unit tanpa nomor seri."""
    return api.component(quantity=quantity, has_serial_number=False, serial_numbers=[])


def serials(component_id: int) -> list:
    return [row[0] for row in query(
        "SELECT serial_number FROM inventory_items WHERE inventory_component_id = :c ORDER BY id", c=component_id)]


def saved() -> tuple[int, int]:
    return scalar("SELECT COUNT(*) FROM inventory_components"), scalar("SELECT COUNT(*) FROM inventory_items")


# ── Tambah unit ──

def test_serial_numbers_are_the_default(api):
    unit = api.component(quantity=1)
    assert unit["has_serial_number"] is True
    assert api.post("/inventory/components", json=body()).status_code == 400  # tidak diisi → ditolak


@pytest.mark.parametrize("numbers", [["A", ""], ["A", "  "], ["A", "-"], ["A", None], ["A"], ["A", "A"], ["A", " A "]])
def test_unit_with_serials_requires_a_unique_one_per_item(api, numbers):
    before = saved()
    response = api.post("/inventory/components", json=body(serial_numbers=numbers))
    assert response.status_code == 400, response.text
    assert saved() == before


@pytest.mark.parametrize("numbers", [[], ["-", "-", "-"], ["", None, "-"]])
def test_unit_without_serials_only_needs_a_quantity(api, numbers):
    unit = api.data(api.post("/inventory/components", json=body(
        total_quantity=3, has_serial_number=False, serial_numbers=numbers)))
    assert unit["has_serial_number"] is False and unit["available_quantity"] == 3
    assert serials(unit["id"]) == [None, None, None]


@pytest.mark.parametrize("extra", [{"serial_numbers": ["A"]}, {"total_quantity": 10_001}])
def test_unit_without_serials_rejects_numbers_and_huge_quantities(api, extra):
    before = saved()
    response = api.post("/inventory/components", json=body(has_serial_number=False, **extra))
    assert response.status_code == 400 and saved() == before


def test_list_tells_whether_an_item_uses_serials(api):
    cable(api, quantity=1)
    api.component(quantity=1)
    assert sorted(i["has_serial_number"] for i in api.data(api.get("/inventory/items"))) == [False, True]


# ── Tambah barang ──

def test_add_items_to_a_unit_without_serials_by_quantity(api):
    unit = cable(api, quantity=1)
    url = f"/inventory/components/{unit['id']}/items"
    assert api.data(api.post(url, json={"quantity": 4}))["total_quantity"] == 5
    assert serials(unit["id"]) == [None] * 5
    for bad in ({}, {"serial_numbers": ["A"]}, {"serial_numbers": ["A"], "quantity": 1}):
        assert api.post(url, json=bad).status_code == 400, bad
    for bad in ({"quantity": 0}, {"quantity": 10_001}):
        assert api.post(url, json=bad).status_code == 422, bad
    assert len(serials(unit["id"])) == 5


@pytest.mark.parametrize("bad", [{}, {"quantity": 3}, {"serial_numbers": ["-"]}, {"serial_numbers": [" "]}])
def test_add_items_to_a_unit_with_serials_needs_numbers(api, bad):
    unit = api.component(quantity=1)
    assert api.post(f"/inventory/components/{unit['id']}/items", json=bad).status_code == 400
    assert len(serials(unit["id"])) == 1


# ── Edit unit ──

def edit(api, unit, **values):
    return api.put(f"/inventory/components/{unit['id']}", json=values)


def test_change_quantity_of_a_unit_without_serials(api):
    unit = cable(api, quantity=2)
    assert api.data(edit(api, unit, total_quantity=5))["total_quantity"] == 5
    assert api.data(edit(api, unit, total_quantity=1, notes="x"))["total_quantity"] == 1
    assert serials(unit["id"]) == [None]


@pytest.mark.parametrize("new_value", ["", "-", "SAMA"])
def test_existing_serial_cannot_be_blanked_or_duplicated(api, new_value):
    unit = api.component(quantity=2, serial_numbers=["SAMA", "LAIN"])
    second = unit["item_ids"][1]
    response = edit(api, unit, supplier="X", items=[{"id": second, "serial_number": new_value}])
    assert response.status_code == 400, response.text
    assert serials(unit["id"]) == ["SAMA", "LAIN"] and api.shown_component(unit["id"])["supplier"] is None


def test_two_serials_can_be_swapped(api):
    unit = api.component(quantity=2, serial_numbers=["A", "B"])
    first, second = unit["item_ids"]
    api.data(edit(api, unit, items=[{"id": first, "serial_number": "B"}, {"id": second, "serial_number": "A"}]))
    assert serials(unit["id"]) == ["B", "A"]


def test_new_serial_on_quantity_increase_must_be_unique(api):
    unit = api.component(quantity=1, serial_numbers=["A"])
    assert edit(api, unit, total_quantity=2, serial_numbers=["", "A"]).status_code == 400
    assert edit(api, unit, total_quantity=2, serial_numbers=["", "-"]).status_code == 400
    assert api.data(edit(api, unit, total_quantity=2, serial_numbers=["", "B"]))["total_quantity"] == 2


def test_old_blank_serial_does_not_block_other_edits(api):
    unit = api.component(quantity=2, serial_numbers=["A", "B"])
    execute("UPDATE inventory_items SET serial_number = NULL WHERE id = :i", i=unit["item_ids"][1])
    items = [{"id": unit["item_ids"][0], "serial_number": "A"}, {"id": unit["item_ids"][1], "serial_number": None}]
    assert edit(api, unit, notes="baru", items=items).status_code == 200


# ── Mengganti pilihan ──

def test_cannot_stop_using_serials_while_numbers_exist(api):
    unit = api.component(quantity=2)
    response = edit(api, unit, has_serial_number=False)
    assert response.status_code == 409 and "2 barang" in response.json()["detail"]
    assert api.shown_component(unit["id"])["has_serial_number"] is True


def test_stop_using_serials_when_all_are_blank(api):
    unit = api.component(quantity=2)
    execute("UPDATE inventory_items SET serial_number = '-' WHERE inventory_component_id = :c", c=unit["id"])
    assert api.data(edit(api, unit, has_serial_number=False))["has_serial_number"] is False
    assert serials(unit["id"]) == [None, None]


def test_start_using_serials_needs_every_item_filled(api):
    unit = cable(api, quantity=2)
    first, second = unit["item_ids"]
    for items in ([], [{"id": first, "serial_number": "A"}]):
        assert edit(api, unit, has_serial_number=True, items=items).status_code == 400
    both = [{"id": first, "serial_number": "A"}, {"id": second, "serial_number": "A"}]
    assert edit(api, unit, has_serial_number=True, items=both).status_code == 400
    assert serials(unit["id"]) == [None, None]

    both[1]["serial_number"] = "B"
    assert api.data(edit(api, unit, has_serial_number=True, items=both))["has_serial_number"] is True
    assert serials(unit["id"]) == ["A", "B"]


def test_transferred_items_do_not_block_the_choice(api):
    unit = cable(api, quantity=2)
    api.completed_handover(unit["item_ids"][:1])
    items = [{"id": unit["item_ids"][1], "serial_number": "A"}]
    assert edit(api, unit, has_serial_number=True, items=items).status_code == 200


def test_choice_cannot_be_null(api):
    assert edit(api, api.component(quantity=1), has_serial_number=None).status_code == 422


def test_single_item_edit_follows_the_unit_rule(api):
    with_serial = api.component(quantity=2, serial_numbers=["A", "B"])
    item = with_serial["item_ids"][0]
    for bad in ("", "-", "B"):
        assert api.put(f"/inventory/items/{item}", json={"serial_number": bad}).status_code == 400, bad
    assert api.data(api.put(f"/inventory/items/{item}", json={"serial_number": "C"}))["serial_number"] == "C"

    without = cable(api, quantity=1)["item_ids"][0]
    assert api.put(f"/inventory/items/{without}", json={"serial_number": "Z"}).status_code == 400
    assert api.put(f"/inventory/items/{without}", json={"status_id": 4}).status_code == 200


# ── Transaksi dan dokumen ──

def test_items_without_serials_can_be_borrowed_returned_and_printed(api):
    unit = cable(api, quantity=4)
    borrow = api.borrowed(unit, unit["item_ids"][:3])
    record = api.create_return(borrow)
    for url in (f"/borrow/transactions/{borrow['id']}", f"/returns/{record['id']}"):
        assert api.get(f"{url}/document").content.startswith(b"%PDF")


def test_damaged_item_without_serial_is_named_by_id(api):
    unit = cable(api, quantity=1)
    borrow = api.borrowed(unit, unit["item_ids"])
    response = api.post("/returns", json=api.return_body(borrow, condition="Damaged"))
    assert response.status_code == 422 and f"#{unit['item_ids'][0]}" in response.json()["detail"]


def test_documents_summarise_items_without_serials():
    from app.core.documents import _serial_rows

    assert _serial_rows([None, "-", ""]) == (["Tanpa SN (3 barang)"], None)
    assert _serial_rows([None]) == (["Tanpa SN"], None)
    assert _serial_rows(["A\nB", None]) == (["A", "B", "Tanpa SN"], None)
    assert _serial_rows([None, "X", None, None], ["Good", "Good", "Damaged", "Good"]) == (
        ["X", "Tanpa SN (2 barang)", "Tanpa SN"], ["Good", "Good", "Damaged"])
    assert _serial_rows([]) == (["-"], None)


def test_handover_document_keeps_the_quantity(api):
    from app.core.documents import _handover_rows

    component = Obj(item_name="Kabel", brand="B", model="M")
    handover = Obj(items=[Obj(inventory_item=Obj(serial_number=None, component=component)) for _ in range(5)])
    ((cells, first, last),) = _handover_rows(handover)
    assert cells == ("1", "Kabel", "B", "M", "5", "Tanpa SN (5 barang)")


# ── Excel ──

def import_sheet(api, quantity: int, choice, numbers: list[str], old_template: bool = False) -> dict:
    workbook = load_workbook(io.BytesIO(api.get("/inventory/components/template").content))
    sheet = workbook["Unit_1"]
    for row, value in enumerate(["Impor", "Merek", "Tipe", "", 2023, 4, "", "Tsunami", quantity, choice], 1):
        sheet.cell(row, 2, value)
    if old_template:  # template lama tidak punya baris "Pakai SN"
        sheet.delete_rows(10)
    first = 14 if old_template else 15
    for offset, number in enumerate(numbers):
        sheet.cell(first + offset, 2, number)
    buffer = io.BytesIO()
    workbook.save(buffer)
    files = {"file": ("data.xlsx", buffer.getvalue(), XLSX)}
    return api.post("/inventory/components/import", files=files).json()


def test_new_template_defaults_to_using_serials(api):
    sheet = load_workbook(io.BytesIO(api.get("/inventory/components/template").content))["Unit_1"]
    assert (sheet["A10"].value, sheet["B10"].value) == ("Pakai SN (Ya/Tidak)", "Ya")
    assert "Nomor Seri" in sheet["B14"].value


@pytest.mark.parametrize("choice, numbers, old_template, expected", [
    ("Ya", ["A", "B"], False, ["A", "B"]),
    ("", ["A", "B"], False, ["A", "B"]),
    ("Tidak", [], False, [None, None]),
    ("tidak", ["-", "-"], False, [None, None]),
    (None, [], True, [None, None]),
    (None, ["-", "-"], True, [None, None]),
    (None, ["A", "B"], True, ["A", "B"]),
])
def test_import_accepts_valid_sheets(api, choice, numbers, old_template, expected):
    result = import_sheet(api, 2, choice, numbers, old_template)
    assert result["created"] == 1, result
    unit_id = scalar("SELECT id FROM inventory_components WHERE item_name = 'Impor'")
    assert serials(unit_id) == expected
    uses = scalar("SELECT has_serial_number FROM inventory_components WHERE id = :c", c=unit_id)
    assert bool(uses) is (expected[0] is not None)


@pytest.mark.parametrize("choice, numbers, old_template, message", [
    ("Ya", [], False, "wajib diisi"),
    ("", [], False, "wajib diisi"),
    ("Ya", ["-", "-"], False, "mencampur"),
    ("Ya", ["A", "-"], False, "mencampur"),
    (None, ["A", "-"], True, "mencampur"),
    ("Ya", ["A", "A"], False, "duplikat"),
    ("Tidak", ["A", "B"], False, "berisi nomor"),
    ("Mungkin", ["A", "B"], False, "Ya atau Tidak"),
])
def test_import_rejects_invalid_sheets(api, choice, numbers, old_template, message):
    result = import_sheet(api, 2, choice, numbers, old_template)
    assert result["created"] == 0 and message in result["errors"][0], result
    assert saved() == (0, 0)


# ── Migrasi data lama ──

def alembic(*arguments: str) -> None:
    result = subprocess.run([sys.executable, "-m", "alembic", *arguments], cwd=BACKEND_DIR,
                            capture_output=True, text=True)
    assert result.returncode == 0, result.stderr


def test_migration_converts_old_data(api):
    units = {
        "semua_strip": ["-", "-"], "kosong_dan_strip": ["", " - ", None], "bernomor": ["A", "B"],
        "campuran": ["C", "-"], "tanpa_barang": [],
    }
    alembic("downgrade", "bk1c2d3e4f5a")
    try:
        for name, numbers in units.items():
            execute("INSERT INTO inventory_components (status_id, item_name, total_quantity) VALUES (1, :n, :q)",
                    n=name, q=len(numbers))
            for number in numbers:
                execute("INSERT INTO inventory_items (inventory_component_id, serial_number, status_id) "
                        "SELECT id, :s, 1 FROM inventory_components WHERE item_name = :n", s=number, n=name)
    finally:
        alembic("upgrade", "head")

    result = {}
    for component_id, name, uses in query("SELECT id, item_name, has_serial_number FROM inventory_components"):
        result[name] = (bool(uses), serials(component_id))
    assert result == {
        "semua_strip": (False, [None, None]),
        "kosong_dan_strip": (False, [None, None, None]),
        "bernomor": (True, ["A", "B"]),
        "campuran": (True, ["C", None]),
        "tanpa_barang": (True, []),
    }
