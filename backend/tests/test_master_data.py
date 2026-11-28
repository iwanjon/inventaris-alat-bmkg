"""Pengguna, petugas, peminjam, UPT, dan log aktivitas."""
import pytest

from helpers import day, query, scalar


def names(api, url: str, field: str) -> list[str]:
    return [row[field] for row in api.data(api.get(url))]


# ── Peminjam ──

def test_borrower_nip_and_email_must_be_unique(api):
    first = api.borrower(nip="123", email="a@example.test")
    second = api.borrower()

    duplicates = [
        api.post("/borrowers", json={"borrower_type": "Internal", "borrower_name": "X", "position": "p", "nip": "123"}),
        api.put(f"/borrowers/{second['id']}", json={"email": "a@example.test"}),
    ]
    assert [r.status_code for r in duplicates] == [409, 409]
    assert "sudah digunakan" in duplicates[0].json()["detail"]
    assert api.put(f"/borrowers/{first['id']}", json={"nip": "123"}).status_code == 200  # miliknya sendiri


def test_blank_nip_and_email_are_not_duplicates(api):
    first, second = api.borrower(nip="", email=""), api.borrower(nip="", email="")
    assert first["nip"] is None and second["nip"] is None


def test_deleted_borrower_nip_reports_a_clear_message(api):
    borrower = api.borrower(nip="777")
    api.data(api.delete("/borrowers/bulk", json={"ids": [borrower["id"]]}))
    response = api.post("/borrowers", json={"borrower_type": "Internal", "borrower_name": "Y", "position": "p", "nip": "777"})
    assert response.status_code == 409 and "sudah dihapus" in response.json()["detail"]


def test_borrower_with_active_borrow_cannot_be_deleted(api):
    borrower, unit = api.borrower(), api.component()
    api.borrow(unit, unit["item_ids"][:1], borrower_id=borrower["id"])
    assert api.delete("/borrowers/bulk", json={"ids": [borrower["id"]]}).status_code == 409


def test_borrower_search_respects_the_type_filter(api):
    api.borrower(borrower_name="Rina", borrower_type="Internal")
    api.borrower(borrower_name="Rini", borrower_type="External")
    assert names(api, "/borrowers?search=Rin&borrower_type=External", "borrower_name") == ["Rini"]
    assert sorted(names(api, "/borrowers?search=Rin", "borrower_name")) == ["Rina", "Rini"]


# ── Petugas ──

def test_officer_nip_rules(api):
    officer = api.officer(nip="1001")
    assert api.post("/officers", json={"officer_name": "A", "nip": "abc", "institution": "I"}).status_code == 400
    assert api.post("/officers", json={"officer_name": "A", "nip": officer["nip"], "institution": "I"}).status_code == 409


def test_officer_filters_can_be_combined(api):
    api.officer(officer_name="Zaki")
    amy = api.officer(officer_name="Amy")
    api.data(api.put(f"/officers/{amy['id']}", json={"is_active": False}))

    assert names(api, "/officers?is_active=true", "officer_name") == ["Zaki"]
    assert names(api, "/officers?is_active=false", "officer_name") == ["Amy"]
    assert names(api, "/officers?search=am&is_active=true", "officer_name") == []
    assert sorted(names(api, "/officers", "officer_name")) == ["Amy", "Zaki"]


def test_officer_in_an_active_transaction_cannot_be_deleted(api):
    officer, unit = api.officer(), api.component()
    api.borrow(unit, unit["item_ids"][:1], issued_by=officer["id"])
    assert api.delete(f"/officers/{officer['id']}").status_code == 409


# ── UPT ──

def test_upt_names_are_unique_even_after_deletion(api):
    api.upt(name="Stasiun A")
    assert api.post("/upts", json={"name": "stasiun a"}).status_code == 409

    other = api.upt(name="Stasiun B")
    assert api.delete(f"/upts/{other['id']}").status_code == 200
    response = api.post("/upts", json={"name": "Stasiun B"})
    assert response.status_code == 409 and "sudah dihapus" in response.json()["detail"]


# ── Pengguna ──

def test_user_crud_and_status_filter(api):
    user = api.user()
    api.data(api.put(f"/users/{user['id']}", json={"is_active": False}))
    assert names(api, "/users?is_active=false", "username") == [user["username"]]
    assert user["username"] not in names(api, "/users?is_active=true", "username")


def test_user_without_history_is_removed_user_with_history_is_deactivated(api, client):
    unused = api.user()
    api.delete(f"/users/{unused['id']}")
    assert scalar("SELECT COUNT(*) FROM users WHERE id = :i", i=unused["id"]) == 0

    used = api.user()
    client.post("/api/v1/auth/login/json", json={"username": used["username"], "password": "rahasia123"})
    api.delete(f"/users/{used['id']}")
    assert scalar("SELECT is_active FROM users WHERE id = :i", i=used["id"]) == 0


def test_passwords_are_stored_hashed_and_never_returned(api):
    user = api.user(password="sangatrahasia")
    assert "password" not in user
    assert scalar("SELECT password FROM users WHERE id = :i", i=user["id"]).startswith("$2")


# ── Nilai null dan panjang teks ──

@pytest.mark.parametrize("resource, create, field", [
    ("officers", "officer", "officer_name"),
    ("officers", "officer", "nip"),
    ("officers", "officer", "is_active"),
    ("borrowers", "borrower", "borrower_name"),
    ("borrowers", "borrower", "borrower_type"),
    ("users", "user", "full_name"),
    ("users", "user", "password"),
    ("users", "user", "is_active"),
])
def test_required_fields_cannot_be_set_to_null(api, resource, create, field):
    record = getattr(api, create)()
    assert api.put(f"/{resource}/{record['id']}", json={field: None}).status_code == 422


# ── Log aktivitas ──

def _logs_after(last_id: int):
    return query("SELECT user_id, activity, reference_table, reference_id FROM activity_logs WHERE id > :i", i=last_id)


@pytest.mark.parametrize("table, create, url, body", [
    ("officers", "officer", "/officers/{id}", {"position": "Baru"}),
    ("borrowers", "borrower", "/borrowers/{id}", {"institution": "Baru"}),
    ("users", "user", "/users/{id}", {"full_name": "Nama Baru"}),
    ("upts", "upt", "/upts/{id}", {"address": "Baru"}),
])
def test_edits_are_logged_with_the_acting_admin(api, table, create, url, body):
    record = getattr(api, create)()
    last_id = scalar("SELECT COALESCE(MAX(id), 0) FROM activity_logs")
    assert api.put(url.format(id=record["id"]), json=body).status_code == 200

    rows = _logs_after(last_id)
    assert len(rows) == 1
    assert rows[0][1].startswith("Administrator ") and rows[0][2:] == (table, record["id"])


def test_failed_actions_are_not_logged(api):
    last_id = scalar("SELECT COALESCE(MAX(id), 0) FROM activity_logs")
    api.put("/officers/999999", json={"position": "x"})
    api.delete("/inventory/components/999999")
    assert _logs_after(last_id) == []


def test_log_list_filters_and_detail(api):
    entry = api.data(api.get(f"/activity-logs?search=login&start_date={day(-1)}&end_date={day(1)}"))[0]
    assert api.data(api.get(f"/activity-logs/{entry['id']}")) == entry
    assert entry["ip_address"]
    assert api.get("/activity-logs/999999").status_code == 404


def test_very_long_activity_text_is_shortened_not_rejected(api):
    ids = [api.borrower(borrower_name="N" * 100)["id"] for _ in range(5)]
    assert api.delete("/borrowers/bulk", json={"ids": ids}).status_code == 200
    assert scalar("SELECT MAX(CHAR_LENGTH(activity)) FROM activity_logs") <= 255
