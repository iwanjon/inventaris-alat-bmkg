"""Login, token, dan siapa yang boleh mengakses apa."""
import re

import pytest

from app.main import app
from helpers import V1, execute


def test_login_json_and_form(client):
    credentials = {"username": "admin", "password": "admin123"}
    json_login = client.post(f"{V1}/auth/login/json", json=credentials)
    form_login = client.post(f"{V1}/auth/login", data=credentials)
    assert json_login.status_code == form_login.status_code == 200
    assert json_login.json()["user"]["role"] == "Admin"


@pytest.mark.parametrize("username, password", [("admin", "salah123"), ("tidakada", "admin123")])
def test_login_rejects_wrong_credentials(client, username, password):
    response = client.post(f"{V1}/auth/login/json", json={"username": username, "password": password})
    assert response.status_code == 401


def test_inactive_user_cannot_log_in(api, client):
    user = api.user()
    api.data(api.put(f"/users/{user['id']}", json={"is_active": False}))
    response = client.post(f"{V1}/auth/login/json", json={"username": user["username"], "password": "rahasia123"})
    assert response.status_code == 401


def test_very_long_browser_headers_do_not_break_login(client):
    response = client.post(
        f"{V1}/auth/login/json", json={"username": "admin", "password": "admin123"},
        headers={"User-Agent": "U" * 600, "X-Forwarded-For": "9" * 200},
    )
    assert response.status_code == 200


def test_refresh_token_can_be_used_only_once(client):
    login = client.post(f"{V1}/auth/login/json", json={"username": "admin", "password": "admin123"}).json()
    token = {"refresh_token": login["refresh_token"]}
    assert client.post(f"{V1}/auth/refresh", json=token).status_code == 200
    assert client.post(f"{V1}/auth/refresh", json=token).status_code == 401


def test_expired_refresh_token_is_rejected(client):
    login = client.post(f"{V1}/auth/login/json", json={"username": "admin", "password": "admin123"}).json()
    execute("UPDATE refresh_tokens SET expires_at = '2000-01-01'")
    assert client.post(f"{V1}/auth/refresh", json={"refresh_token": login["refresh_token"]}).status_code == 401


def test_me_and_verify_password(api):
    assert api.data(api.get("/auth/me"))["username"] == "admin"
    assert api.post("/auth/verify-password", json={"password": "admin123"}).status_code == 200
    assert api.post("/auth/verify-password", json={"password": "salah"}).status_code == 401


# Data yang memang boleh dibaca tanpa login (halaman publik, keputusan pemilik aplikasi)
PUBLIC_READS = (
    "/borrow/transactions",
    "/borrow/transactions/{borrow_id}/extensions",
    "/borrow/transactions/{transaction_id}",
    "/borrow/transactions/{transaction_id}/document",
    "/borrow/transactions/{transaction_id}/snapshot",
    "/borrowers",
    "/borrowers/{borrower_id}",
    "/dashboard/charts",
    "/dashboard/summary",
    "/handovers",
    "/handovers/{handover_id}",
    "/handovers/{handover_id}/document",
    "/handovers/{handover_id}/snapshot",
    "/inventory/components",
    "/inventory/components/{component_id}",
    "/inventory/components/{component_id}/items",
    "/inventory/items",
    "/inventory/items/{item_id}/history",
    "/inventory/statuses",
    "/maintenance",
    "/maintenance/{maintenance_id}",
    "/maintenance/{maintenance_id}/snapshot",
    "/officers",
    "/officers/{officer_id}",
    "/returns",
    "/returns/{return_id}",
    "/returns/{return_id}/document",
    "/returns/{return_id}/snapshot",
    "/upts",
    "/upts/{upt_id}",
)

# Hanya endpoint berikut yang boleh dipakai tanpa login. Dua unggahan dokumen masih
# terbuka (lihat S2 di AUDIT.md); jika ditutup, hapus dari daftar ini.
PUBLIC_ROUTES = {
    *(("GET", f"/api/v1{path}") for path in PUBLIC_READS),
    ("POST", "/api/v1/auth/login"),
    ("POST", "/api/v1/auth/login/json"),
    ("POST", "/api/v1/auth/refresh"),
    ("POST", "/api/v1/auth/logout"),
    ("GET", "/health"),
    ("POST", "/api/v1/borrow/transactions/{transaction_id}/document"),
    ("POST", "/api/v1/handovers/{handover_id}/document"),
}


def _routes() -> list[tuple[str, str]]:
    return [(method.upper(), path) for path, operations in app.openapi()["paths"].items() for method in operations]


@pytest.mark.parametrize("method, path", _routes(), ids=lambda value: value)
def test_anonymous_access_matches_the_agreed_list(client, method, path):
    """Mencegah endpoint tiba-tiba terbuka (atau tertutup) tanpa disadari."""
    url = re.sub(r"\{[^}]+\}", "999999", path)
    status = client.request(method, url).status_code
    if (method, path) in PUBLIC_ROUTES:
        assert status not in (401, 403), f"{method} {path} seharusnya publik, dapat {status}"
    else:
        assert status == 401, f"{method} {path} seharusnya butuh login, dapat {status}"


@pytest.mark.parametrize("minutes", [15, 60])
def test_expires_in_follows_the_configuration(client, monkeypatch, minutes):
    from app.core.config import settings

    monkeypatch.setattr(settings, "ACCESS_TOKEN_EXPIRE_MINUTES", minutes)
    body = client.post(f"{V1}/auth/login/json", json={"username": "admin", "password": "admin123"}).json()
    assert body["expires_in"] == minutes * 60

