"""P1 (relasi dimuat seperlunya) dan P2 (halaman dan total dihitung database)."""
import pytest

from helpers import captured_sql, selects

SMALL, LARGE = 3, 12
# Selisih kecil yang masih wajar antara data sedikit dan banyak
ALLOWED_GROWTH = 2


def _create_activity(api, count: int) -> None:
    """Buat `count` transaksi dari setiap jenis, masing-masing oleh data berbeda."""
    for _ in range(count):
        unit = api.component(quantity=6)
        ids = unit["item_ids"]
        officer = api.officer()
        borrow = api.borrowed(unit, ids[:2], issued_by=officer["id"])
        api.create_return(borrow, received_by=officer["id"])
        api.handover(ids[2:4], issued_by=officer["id"], upt_id=api.upt()["id"])
        api.maintenance(unit, ids[4:6], officer_id=officer["id"])
        api.data(api.post(f"/reminders/send-transaction/{borrow['id']}"))


LIST_URLS = [
    "/inventory/components?size=100",
    "/inventory/items?size=100",
    "/borrow/transactions?size=100",
    "/returns?size=100",
    "/handovers?size=100",
    "/maintenance?size=100",
    "/officers?size=100",
    "/borrowers?size=100",
    "/upts?size=100",
    "/users?size=100",
    "/activity-logs?size=100",
    "/reminders/logs?size=100",
    "/dashboard/summary",
]


def _query_counts(api) -> dict[str, int]:
    counts = {}
    for url in LIST_URLS:
        with captured_sql() as statements:
            response = api.get(url)
        assert response.status_code == 200, f"{url}: {response.text}"
        counts[url] = selects(statements)
    return counts


def test_p1_list_queries_do_not_grow_with_data(api):
    _create_activity(api, SMALL)
    before = _query_counts(api)
    _create_activity(api, LARGE - SMALL)
    after = _query_counts(api)

    growing = {url: (before[url], after[url]) for url in LIST_URLS if after[url] > before[url] + ALLOWED_GROWTH}
    assert not growing, f"jumlah query naik mengikuti jumlah data (N+1): {growing}"


def test_p1_simple_lookups_stay_cheap(api):
    _create_activity(api, SMALL)
    # /auth/me: satu query di antaranya untuk memeriksa siapa yang login
    for url, limit in (("/inventory/statuses", 1), ("/auth/me", 2)):
        with captured_sql() as statements:
            assert api.get(url).status_code == 200
        assert selects(statements) <= limit, f"{url}: {statements}"


def _write_operations(api, size: int) -> dict[str, int]:
    """Jumlah SELECT setiap operasi tulis untuk transaksi berisi `size` barang."""
    counts = {}

    def measure(name, call):
        with captured_sql() as statements:
            response = call()
        assert response.status_code < 300, f"{name}: {response.text}"
        counts[name] = selects(statements)
        return response.json().get("data")

    unit = api.component(quantity=size * 3)
    ids = unit["item_ids"]
    body = api.borrow_body(unit, ids[:size])
    borrow = measure("buat peminjaman", lambda: api.post("/borrow/transactions", json=body))
    api.data(api.upload_document("borrow", borrow["id"]))
    borrow = measure("setujui peminjaman", lambda: api.put(f"/borrow/transactions/{borrow['id']}/approve"))
    return_body = api.return_body(borrow)
    record = measure("buat pengembalian", lambda: api.post("/returns", json=return_body))
    api.data(api.upload_document("return", record["id"]))
    measure("verifikasi pengembalian", lambda: api.put(f"/returns/{record['id']}/verify"))

    handover_body = api.handover_body(ids[size:size * 2])
    handover = measure("buat pelimpahan", lambda: api.post("/handovers", json=handover_body))
    api.data(api.upload_document("handover", handover["id"]))
    measure("selesaikan pelimpahan", lambda: api.put(f"/handovers/{handover['id']}/complete"))

    maintenance_body = api.maintenance_body(unit, ids[size * 2:])
    maintenance = measure("buat pemeliharaan", lambda: api.post("/maintenance", json=maintenance_body))
    measure("selesaikan pemeliharaan", lambda: api.put(
        f"/maintenance/{maintenance['id']}", json={"status": "Completed", "end_date": body["borrow_date"]}))
    return counts


def test_p1_write_queries_do_not_grow_with_item_count(api):
    small = _write_operations(api, 2)
    large = _write_operations(api, 20)

    growing = {name: (small[name], large[name]) for name in small if large[name] > small[name] + ALLOWED_GROWTH}
    assert not growing, f"jumlah SELECT naik mengikuti jumlah barang (2 → 20 barang): {growing}"


@pytest.mark.parametrize("resource, create", [("officers", "officer"), ("borrowers", "borrower")])
def test_p2_pages_and_totals_come_from_the_database(api, resource, create):
    for _ in range(15):
        getattr(api, create)()

    with captured_sql() as statements:
        response = api.get(f"/{resource}?page=2&size=10")

    assert response.json()["meta"] == {"page": 2, "size": 10, "total": 15, "total_pages": 2}
    assert len(response.json()["data"]) == 5
    on_table = [s for s in statements if f"FROM {resource}" in s]
    assert any("count(" in s.lower() for s in on_table), "total harus dihitung dengan COUNT"
    rows_queries = [s for s in on_table if "count(" not in s.lower()]
    assert rows_queries and all(" LIMIT " in s for s in rows_queries), "baris harus dibatasi LIMIT"


@pytest.mark.parametrize("resource, create, field", [
    ("officers", "officer", "officer_name"),
    ("borrowers", "borrower", "borrower_name"),
])
def test_p2_pages_do_not_overlap(api, resource, create, field):
    for index in range(25):
        getattr(api, create)(**{field: f"Nama {index % 3}"})  # banyak nama kembar

    seen = []
    for page in (1, 2, 3):
        seen += [row["id"] for row in api.data(api.get(f"/{resource}?page={page}&size=10&search=Nama"))]
    assert len(seen) == len(set(seen)) == 25
