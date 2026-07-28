# Integration tests against the real FastAPI app for the Phase 6 internal
# (chatbot-only) login endpoints - claim, login, and the feature flag that
# gates both. Directory/account state is monkeypatched so these don't need
# a real Zoho connection.
from fastapi.testclient import TestClient

import auth.router as auth_router_module
from api import app
from auth.directory import DirectoryEntry


def _entry() -> DirectoryEntry:
    return DirectoryEntry(
        erecno="123", email="ada@zensark.com", employee_id="EMP001", first_name="Ada", last_name="Lovelace",
        department="Engineering", designation="Analyst", employment_status="Active",
        date_of_joining="01-Jan-2020", location="Remote", manager_name=None, manager_email=None,
    )


def test_internal_login_routes_404_when_flag_disabled(monkeypatch):
    monkeypatch.setattr(auth_router_module, "ENABLE_INTERNAL_LOGIN", False)
    with TestClient(app) as client:
        resp = client.post("/auth/internal/login", json={"email": "a@b.com", "password": "whatever123"})
    assert resp.status_code == 404


def test_auth_config_reflects_the_flag(monkeypatch):
    monkeypatch.setattr(auth_router_module, "ENABLE_INTERNAL_LOGIN", True)
    with TestClient(app) as client:
        resp = client.get("/auth/config")
    assert resp.status_code == 200
    assert resp.json() == {"internal_login_enabled": True}


def test_claim_rejects_email_not_in_directory(monkeypatch):
    monkeypatch.setattr(auth_router_module, "ENABLE_INTERNAL_LOGIN", True)
    monkeypatch.setattr(auth_router_module.employee_directory, "lookup", lambda email: None)
    with TestClient(app) as client:
        resp = client.post(
            "/auth/internal/claim", json={"email": "notreal@zensark.com", "password": "correct-horse-battery"}
        )
    assert resp.status_code == 404


def test_claim_then_login_succeeds_and_sets_session_cookie(monkeypatch):
    monkeypatch.setattr(auth_router_module, "ENABLE_INTERNAL_LOGIN", True)
    monkeypatch.setattr(auth_router_module.employee_directory, "lookup", lambda email: _entry())
    monkeypatch.setattr(auth_router_module, "resolve_role", lambda email: "employee")

    with TestClient(app) as client:
        claim_resp = client.post(
            "/auth/internal/claim", json={"email": "ada@zensark.com", "password": "correct-horse-battery"}
        )
        assert claim_resp.status_code == 200
        assert claim_resp.json()["role"] == "employee"
        assert "zsk_session" in claim_resp.cookies

        me_resp = client.get("/auth/me")
        assert me_resp.status_code == 200
        assert me_resp.json()["email"] == "ada@zensark.com"


def test_claiming_twice_fails(monkeypatch):
    monkeypatch.setattr(auth_router_module, "ENABLE_INTERNAL_LOGIN", True)
    monkeypatch.setattr(auth_router_module.employee_directory, "lookup", lambda email: _entry())
    monkeypatch.setattr(auth_router_module, "resolve_role", lambda email: "employee")

    with TestClient(app) as client:
        first = client.post(
            "/auth/internal/claim", json={"email": "ada2@zensark.com", "password": "correct-horse-battery"}
        )
        assert first.status_code == 200
        second = client.post(
            "/auth/internal/claim", json={"email": "ada2@zensark.com", "password": "another-password-1"}
        )
    assert second.status_code == 400


def test_login_with_wrong_password_fails(monkeypatch):
    monkeypatch.setattr(auth_router_module, "ENABLE_INTERNAL_LOGIN", True)
    monkeypatch.setattr(auth_router_module.employee_directory, "lookup", lambda email: _entry())
    monkeypatch.setattr(auth_router_module, "resolve_role", lambda email: "employee")

    with TestClient(app) as client:
        client.post("/auth/internal/claim", json={"email": "ada3@zensark.com", "password": "correct-horse-battery"})
        resp = client.post("/auth/internal/login", json={"email": "ada3@zensark.com", "password": "wrong-password"})
    assert resp.status_code == 401


def test_sync_directory_requires_admin(monkeypatch):
    monkeypatch.setattr(auth_router_module, "ENABLE_INTERNAL_LOGIN", True)
    with TestClient(app) as client:
        resp = client.post("/auth/internal/sync-directory")
    assert resp.status_code == 401
