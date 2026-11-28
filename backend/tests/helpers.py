"""Fungsi bantu pengujian: memanggil API dan menyiapkan data."""
import itertools
import threading
from contextlib import contextmanager
from datetime import date, timedelta

from sqlalchemy import event, text

from app.core.database import engine

V1 = "/api/v1"
PDF = ("dokumen.pdf", b"%PDF-1.4 uji")
ADMIN_EMAIL = "admin@example.test"

_sequence = itertools.count(1)


def day(offset: int = 0) -> str:
    """Tanggal relatif terhadap hari ini, format YYYY-MM-DD."""
    return (date.today() + timedelta(days=offset)).isoformat()


def query(statement: str, **parameters) -> list:
    """Baca langsung dari database."""
    with engine.connect() as connection:
        return connection.execute(text(statement), parameters).fetchall()


def scalar(statement: str, **parameters):
    rows = query(statement, **parameters)
    return rows[0][0] if rows else None


def execute(statement: str, **parameters) -> None:
    """Ubah data langsung di database (untuk menyiapkan keadaan khusus)."""
    with engine.begin() as connection:
        connection.execute(text(statement), parameters)


@contextmanager
def captured_sql():
    """Kumpulkan seluruh query SQL yang dijalankan aplikasi di dalam blok."""
    statements: list[str] = []

    def record(conn, cursor, statement, parameters, context, executemany):
        statements.append(" ".join(statement.split()))

    event.listen(engine, "before_cursor_execute", record)
    try:
        yield statements
    finally:
        event.remove(engine, "before_cursor_execute", record)


def selects(statements: list[str]) -> int:
    return sum(1 for s in statements if s.upper().startswith("SELECT"))


def run_together(count: int, task):
    """Jalankan `task(index)` sebanyak `count` kali benar-benar bersamaan."""
    barrier = threading.Barrier(count)
    results = [None] * count

    def worker(index):
        barrier.wait()
        results[index] = task(index)

    threads = [threading.Thread(target=worker, args=(i,)) for i in range(count)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=120)
    return results


class Api:
    def __init__(self, client):
        self.client = client
        self.headers: dict[str, str] = {}

    # ── HTTP ──

    def login(self, username: str = "admin", password: str = "admin123") -> "Api":
        response = self.client.post(f"{V1}/auth/login/json", json={"username": username, "password": password})
        assert response.status_code == 200, response.text
        self.headers = {"Authorization": f"Bearer {response.json()['access_token']}"}
        return self

    def request(self, method: str, url: str, **kwargs):
        kwargs.setdefault("headers", self.headers)
        return self.client.request(method, V1 + url, **kwargs)

    def get(self, url: str, **kwargs):
        return self.request("GET", url, **kwargs)

    def post(self, url: str, **kwargs):
        return self.request("POST", url, **kwargs)

    def put(self, url: str, **kwargs):
        return self.request("PUT", url, **kwargs)

    def delete(self, url: str, **kwargs):
        return self.request("DELETE", url, **kwargs)

    def data(self, response):
        """Isi `data` dari respons sukses; gagal dengan pesan jelas jika error."""
        assert response.status_code < 300, f"{response.status_code}: {response.text}"
        return response.json()["data"]

    # ── Pembuat data ──

    def officer(self, **values) -> dict:
        n = next(_sequence)
        body = {"officer_name": f"Petugas {n}", "nip": str(100000 + n), "institution": "BMKG", **values}
        return self.data(self.post("/officers", json=body))

    def borrower(self, **values) -> dict:
        n = next(_sequence)
        body = {"borrower_type": "Internal", "borrower_name": f"Peminjam {n}", "position": "Staf", **values}
        return self.data(self.post("/borrowers", json=body))

    def upt(self, **values) -> dict:
        n = next(_sequence)
        return self.data(self.post("/upts", json={"name": f"UPT Uji {n}", **values}))

    def user(self, **values) -> dict:
        n = next(_sequence)
        body = {"username": f"admin{n}", "password": "rahasia123", "full_name": f"Admin {n}",
                "phone": "08123456789", "email": f"admin{n}@example.test", **values}
        return self.data(self.post("/users", json=body))

    def component(self, quantity: int = 3, **values) -> dict:
        """Unit baru beserta barangnya. Hasil memiliki kunci tambahan `item_ids`."""
        n = next(_sequence)
        body = {"item_name": f"Unit {n}", "brand": "Merek", "model": "Tipe", "procurement_year": 2024,
                "procurement_month": 3, "division": "Gempa Bumi", "total_quantity": quantity,
                "serial_numbers": [f"SN-{n}-{i}" for i in range(quantity)], **values}
        component = self.data(self.post("/inventory/components", json=body))
        component["item_ids"] = [item["id"] for item in self.items(component["id"])]
        return component

    def items(self, component_id: int, **params) -> list[dict]:
        return self.data(self.get(f"/inventory/components/{component_id}/items", params=params))

    # ── Peminjaman ──

    def borrow_body(self, component: dict, item_ids: list[int], borrower_id: int | None = None, **values) -> dict:
        return {
            "borrower_id": borrower_id or self.borrower()["id"],
            "borrow_date": day(), "expected_return_date": day(5),
            "item_description": "peralatan", "purpose": "kegiatan lapangan",
            "details": [{"inventory_component_id": component["id"], "inventory_item_ids": item_ids}],
            **values,
        }

    def borrow(self, component: dict, item_ids: list[int], **values) -> dict:
        """Peminjaman berstatus Menunggu."""
        return self.data(self.post("/borrow/transactions", json=self.borrow_body(component, item_ids, **values)))

    def upload_document(self, kind: str, record_id: int):
        prefix = {"borrow": "/borrow/transactions", "return": "/returns", "handover": "/handovers"}[kind]
        return self.post(f"{prefix}/{record_id}/document", files={"file": PDF})

    def borrowed(self, component: dict, item_ids: list[int], **values) -> dict:
        """Peminjaman yang sudah disetujui (status Dipinjam)."""
        transaction = self.borrow(component, item_ids, **values)
        self.data(self.upload_document("borrow", transaction["id"]))
        return self.data(self.put(f"/borrow/transactions/{transaction['id']}/approve"))

    # ── Pengembalian ──

    def return_body(self, borrow: dict, condition: str = "Good", notes: str | None = None, **values) -> dict:
        return {
            "borrow_id": borrow["id"], "return_date": day(),
            "details": [
                {
                    "inventory_component_id": detail["component"]["id"],
                    "items": [{"inventory_item_id": item["id"], "condition": condition, "notes": notes}
                              for item in detail["selected_items"]],
                }
                for detail in borrow["details"]
            ],
            **values,
        }

    def create_return(self, borrow: dict, **values) -> dict:
        return self.data(self.post("/returns", json=self.return_body(borrow, **values)))

    def verified_return(self, borrow: dict, **values) -> dict:
        record = self.create_return(borrow, **values)
        self.data(self.upload_document("return", record["id"]))
        return self.data(self.put(f"/returns/{record['id']}/verify"))

    # ── Pelimpahan & pemeliharaan ──

    def handover_body(self, item_ids: list[int], **values) -> dict:
        return {"upt_receiver": "Stasiun Uji", "handover_date": day(),
                "items": [{"inventory_item_id": i} for i in item_ids], **values}

    def handover(self, item_ids: list[int], **values) -> dict:
        return self.data(self.post("/handovers", json=self.handover_body(item_ids, **values)))

    def completed_handover(self, item_ids: list[int]) -> dict:
        record = self.handover(item_ids)
        self.data(self.upload_document("handover", record["id"]))
        return self.data(self.put(f"/handovers/{record['id']}/complete"))

    def maintenance_body(self, component: dict, item_ids: list[int], officer_id: int | None = None, **values) -> dict:
        return {"inventory_component_id": component["id"], "officer_id": officer_id or self.officer()["id"],
                "start_date": day(), "item_ids": item_ids, **values}

    def maintenance(self, component: dict, item_ids: list[int], **values) -> dict:
        return self.data(self.post("/maintenance", json=self.maintenance_body(component, item_ids, **values)))

    # ── Pembacaan keadaan ──

    def item_status(self, item_id: int) -> str:
        return scalar(
            "SELECT s.status_name FROM inventory_items i JOIN inventory_status s ON s.id = i.status_id "
            "WHERE i.id = :id", id=item_id)

    def stored_component_status(self, component_id: int) -> str:
        return scalar(
            "SELECT s.status_name FROM inventory_components c JOIN inventory_status s ON s.id = c.status_id "
            "WHERE c.id = :id", id=component_id)

    def shown_component(self, component_id: int) -> dict:
        return self.data(self.get(f"/inventory/components/{component_id}"))
