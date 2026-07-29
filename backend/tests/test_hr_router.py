# Integration tests for hr/router.py - the dashboard's REST API.
#
# 401-without-session cases follow test_auth_gate.py's convention (real
# app, no override, proves the dependency is actually wired). 403/happy-
# path cases use FastAPI's dependency_overrides to stand in a CurrentUser
# without a real session cookie/JWT - only get_current_user is overridden,
# never require_admin itself, so require_admin's real role check still
# runs against whatever the override resolves to.
#
# Phase 8: admin write endpoints now also call hr/audit.py's record() -
# faked to a no-op here (same convention as the DB-backed stores' tests)
# unless a test is specifically asserting on what got audited.
import pytest
from fastapi.testclient import TestClient

import auth.dependencies as deps_module
from api import app
from auth.dependencies import CurrentUser, get_current_user, require_admin
from auth.directory import DirectoryEntry
from hr import router as hr_router_module
from mcp_server import tools as mcp_tools
from mcp_server import zoho_people_client as zp
from mcp_server.identity import IdentityError


def _employee_user() -> CurrentUser:
    return CurrentUser(zuid="z1", email="ada@zensark.com", name="Ada", role="employee", auth_method="zoho_oauth")


def _admin_user() -> CurrentUser:
    return CurrentUser(zuid="z2", email="admin@zensark.com", name="Admin", role="admin", auth_method="zoho_oauth")


def _manager_user() -> CurrentUser:
    return CurrentUser(zuid="z3", email="grace@zensark.com", name="Grace", role="employee", auth_method="zoho_oauth")


def _report_entry() -> DirectoryEntry:
    return DirectoryEntry(
        erecno="123", email="ada@zensark.com", employee_id="EMP001", first_name="Ada", last_name="Lovelace",
        department="Engineering", designation="Analyst", employment_status="Active",
        date_of_joining="01-Jan-2020", location="Remote", manager_name="Grace Hopper", manager_email="grace@zensark.com",
    )


def _unrelated_entry() -> DirectoryEntry:
    return DirectoryEntry(
        erecno="456", email="bob@zensark.com", employee_id="EMP002", first_name="Bob", last_name="Jones",
        department="Sales", designation="Rep", employment_status="Active",
        date_of_joining="01-Jan-2021", location="Remote", manager_name="Someone Else", manager_email="other@zensark.com",
    )


EMPLOYEE_GET_ENDPOINTS = [
    "/hr/leave/balance",
    "/hr/leave/requests",
    "/hr/holidays",
    "/hr/directory",
    "/hr/attendance",
    "/hr/notifications",
    "/hr/profile",
]

ADMIN_GET_ENDPOINTS = [
    "/hr/admin/leave-requests",
    "/hr/admin/leave-calendar",
    "/hr/admin/analytics",
    "/hr/admin/leave-policy",
    "/hr/admin/audit-log",
    "/hr/admin/zoho-connection-health",
]


@pytest.fixture(autouse=True)
def _clear_overrides():
    yield
    app.dependency_overrides.clear()


@pytest.fixture(autouse=True)
def _mock_audit(monkeypatch):
    """Every admin write endpoint audit-logs (Phase 8) - faked to a no-op
    by default so tests that aren't specifically about auditing don't need
    a real database. Tests that DO care override this again themselves."""
    async def fake_record(actor_email, action, target=None, detail=None):
        return None

    monkeypatch.setattr(hr_router_module.audit, "record", fake_record)


def test_employee_endpoints_require_authentication():
    with TestClient(app) as client:
        for path in EMPLOYEE_GET_ENDPOINTS:
            resp = client.get(path)
            assert resp.status_code == 401, f"GET {path} should 401 without a session"


def test_admin_endpoints_require_authentication():
    with TestClient(app) as client:
        for path in ADMIN_GET_ENDPOINTS:
            resp = client.get(path)
            assert resp.status_code == 401, f"GET {path} should 401 without a session"


def test_write_endpoints_require_authentication():
    with TestClient(app) as client:
        assert client.post("/hr/leave/apply", json={
            "leave_type": "Earned Leave", "from_date": "2026-08-01", "to_date": "2026-08-02",
        }).status_code == 401
        assert client.post("/hr/leave/r1/cancel").status_code == 401
        assert client.post("/hr/attendance/regularize", json={
            "date": "2026-07-27", "check_in": "09:00", "check_out": "18:00",
        }).status_code == 401
        assert client.post("/hr/admin/leave-requests/r1/approve").status_code == 401
        assert client.put("/hr/profile", json={"mobile": "555-0100"}).status_code == 401


def test_admin_endpoints_forbidden_for_employee_role():
    app.dependency_overrides[get_current_user] = _employee_user
    with TestClient(app) as client:
        for path in ADMIN_GET_ENDPOINTS:
            resp = client.get(path)
            assert resp.status_code == 403, f"GET {path} should 403 for a non-admin session"


def test_leave_balance_happy_path(monkeypatch):
    app.dependency_overrides[get_current_user] = _employee_user

    async def fake_get_access_token_for(user):
        return "access-token"

    async def fake_get_leave_balance(access_token, user):
        return {"balances": [{"leave_type": "Earned Leave", "balance": 5, "entitlement": None, "accrual": None}]}

    monkeypatch.setattr(hr_router_module, "get_access_token_for", fake_get_access_token_for)
    monkeypatch.setattr(mcp_tools, "_get_leave_balance", fake_get_leave_balance)

    with TestClient(app) as client:
        resp = client.get("/hr/leave/balance")

    assert resp.status_code == 200
    assert resp.json()["balances"][0]["leave_type"] == "Earned Leave"


def test_leave_balance_maps_identity_error_to_401(monkeypatch):
    app.dependency_overrides[get_current_user] = _employee_user

    async def fake_get_access_token_for(user):
        raise IdentityError("No stored Zoho credentials for this session")

    monkeypatch.setattr(hr_router_module, "get_access_token_for", fake_get_access_token_for)

    with TestClient(app) as client:
        resp = client.get("/hr/leave/balance")

    assert resp.status_code == 401


def test_cancel_leave_happy_path_when_the_record_is_the_callers_own(monkeypatch):
    app.dependency_overrides[get_current_user] = _employee_user
    cancelled = {}

    async def fake_get_access_token_for(user):
        return "access-token"

    async def fake_resolve_own_erecno(access_token, user):
        return "123"

    async def fake_get_own_leave_requests(access_token, erecno):
        return [{"record_id": "r1", "status": "Pending"}]

    async def fake_cancel_leave_request(access_token, record_id):
        cancelled["record_id"] = record_id
        return {"message": "Leave Cancelled"}

    monkeypatch.setattr(hr_router_module, "get_access_token_for", fake_get_access_token_for)
    monkeypatch.setattr(mcp_tools, "_resolve_own_erecno", fake_resolve_own_erecno)
    monkeypatch.setattr(zp, "get_own_leave_requests", fake_get_own_leave_requests)
    monkeypatch.setattr(zp, "cancel_leave_request", fake_cancel_leave_request)

    with TestClient(app) as client:
        resp = client.post("/hr/leave/r1/cancel")

    assert resp.status_code == 200
    assert resp.json()["status"] == "cancelled"
    assert cancelled["record_id"] == "r1"


def test_cancel_leave_forbidden_when_the_record_belongs_to_someone_else(monkeypatch):
    # Regression test for a real IDOR gap: this endpoint used to take
    # record_id as a raw path param and cancel it with no ownership check
    # at all - any signed-in employee could cancel any OTHER employee's
    # pending leave just by knowing/guessing its record_id, since the
    # shared admin Zoho connection can't tell whose request it actually is.
    app.dependency_overrides[get_current_user] = _employee_user

    def fail_if_called(*args, **kwargs):
        raise AssertionError("must never cancel a record that isn't the caller's own")

    async def fake_get_access_token_for(user):
        return "access-token"

    async def fake_resolve_own_erecno(access_token, user):
        return "123"

    async def fake_get_own_leave_requests(access_token, erecno):
        return [{"record_id": "r1", "status": "Pending"}]

    monkeypatch.setattr(hr_router_module, "get_access_token_for", fake_get_access_token_for)
    monkeypatch.setattr(mcp_tools, "_resolve_own_erecno", fake_resolve_own_erecno)
    monkeypatch.setattr(zp, "get_own_leave_requests", fake_get_own_leave_requests)
    monkeypatch.setattr(zp, "cancel_leave_request", fail_if_called)

    with TestClient(app) as client:
        resp = client.post("/hr/leave/someone-elses-record-id/cancel")

    assert resp.status_code == 403


def test_cancel_leave_is_audit_logged(monkeypatch):
    app.dependency_overrides[get_current_user] = _employee_user
    audited = {}

    async def fake_get_access_token_for(user):
        return "access-token"

    async def fake_resolve_own_erecno(access_token, user):
        return "123"

    async def fake_get_own_leave_requests(access_token, erecno):
        return [{"record_id": "r1", "status": "Pending"}]

    async def fake_cancel_leave_request(access_token, record_id):
        return {"message": "Leave Cancelled"}

    async def fake_record(actor_email, action, target=None, detail=None):
        audited.update(actor_email=actor_email, action=action, target=target)

    monkeypatch.setattr(hr_router_module, "get_access_token_for", fake_get_access_token_for)
    monkeypatch.setattr(mcp_tools, "_resolve_own_erecno", fake_resolve_own_erecno)
    monkeypatch.setattr(zp, "get_own_leave_requests", fake_get_own_leave_requests)
    monkeypatch.setattr(zp, "cancel_leave_request", fake_cancel_leave_request)
    monkeypatch.setattr(hr_router_module.audit, "record", fake_record)

    with TestClient(app) as client:
        client.post("/hr/leave/r1/cancel")

    assert audited["actor_email"] == "ada@zensark.com"
    assert audited["action"] == "cancel_leave"
    assert audited["target"] == "r1"


def test_apply_leave_rejects_to_date_before_from_date():
    app.dependency_overrides[get_current_user] = _employee_user
    with TestClient(app) as client:
        resp = client.post("/hr/leave/apply", json={
            "leave_type": "Earned Leave", "from_date": "2026-08-05", "to_date": "2026-08-01",
        })
    assert resp.status_code == 400


def test_apply_leave_happy_path(monkeypatch):
    app.dependency_overrides[get_current_user] = _employee_user
    captured = {}

    async def fake_get_access_token_for(user):
        return "access-token"

    async def fake_resolve_own_erecno(access_token, user):
        return "999"

    async def fake_apply_leave(access_token, erecno, leave_type, from_date, to_date, reason, day_type):
        captured.update(erecno=erecno, leave_type=leave_type, day_type=day_type)
        return {"status": 0}

    monkeypatch.setattr(hr_router_module, "get_access_token_for", fake_get_access_token_for)
    monkeypatch.setattr(mcp_tools, "_resolve_own_erecno", fake_resolve_own_erecno)
    monkeypatch.setattr(zp, "apply_leave", fake_apply_leave)

    with TestClient(app) as client:
        resp = client.post("/hr/leave/apply", json={
            "leave_type": "Earned Leave", "from_date": "2026-08-01", "to_date": "2026-08-02",
            "reason": "Family trip",
        })

    assert resp.status_code == 201
    assert resp.json()["status"] == "submitted"
    assert captured["erecno"] == "999"
    assert captured["leave_type"] == "Earned Leave"
    assert captured["day_type"] == "full"


def test_admin_approve_leave_happy_path(monkeypatch):
    app.dependency_overrides[get_current_user] = _admin_user
    captured = {}

    async def fake_get_access_token_for(user):
        return "access-token"

    async def fake_approve_leave_request(access_token, record_id, comment=""):
        captured["record_id"] = record_id
        return {"status": 0}

    monkeypatch.setattr(hr_router_module, "get_access_token_for", fake_get_access_token_for)
    monkeypatch.setattr(zp, "approve_leave_request", fake_approve_leave_request)

    with TestClient(app) as client:
        resp = client.post("/hr/admin/leave-requests/r42/approve")

    assert resp.status_code == 200
    assert resp.json()["status"] == "approved"
    assert captured["record_id"] == "r42"


def test_admin_approve_leave_is_audit_logged(monkeypatch):
    app.dependency_overrides[get_current_user] = _admin_user
    audited = {}

    async def fake_get_access_token_for(user):
        return "access-token"

    async def fake_approve_leave_request(access_token, record_id, comment=""):
        return {"status": 0}

    async def fake_record(actor_email, action, target=None, detail=None):
        audited.update(actor_email=actor_email, action=action, target=target)

    monkeypatch.setattr(hr_router_module, "get_access_token_for", fake_get_access_token_for)
    monkeypatch.setattr(zp, "approve_leave_request", fake_approve_leave_request)
    monkeypatch.setattr(hr_router_module.audit, "record", fake_record)

    with TestClient(app) as client:
        client.post("/hr/admin/leave-requests/r42/approve")

    assert audited["actor_email"] == "admin@zensark.com"
    assert audited["action"] == "approve_leave"
    assert audited["target"] == "r42"


def test_manager_without_admin_role_can_list_and_approve_own_reports(monkeypatch):
    app.dependency_overrides[get_current_user] = _manager_user
    monkeypatch.setattr(deps_module.employee_directory, "is_manager", lambda email: email == "grace@zensark.com")
    monkeypatch.setattr(mcp_tools.employee_directory, "all_entries", lambda: {"ada@zensark.com": _report_entry()})

    async def fake_get_access_token_for(user):
        return "access-token"

    async def fake_get_org_pending_leave_requests(access_token):
        return [{
            "record_id": "r1", "employee_erecno": "123", "leave_type": "Sick Leave",
            "from_date": "2026-08-01", "to_date": "2026-08-02", "status": "Pending",
        }]

    async def fake_approve_leave_request(access_token, record_id, comment=""):
        return {"status": 0}

    monkeypatch.setattr(hr_router_module, "get_access_token_for", fake_get_access_token_for)
    monkeypatch.setattr(zp, "get_org_pending_leave_requests", fake_get_org_pending_leave_requests)
    monkeypatch.setattr(zp, "approve_leave_request", fake_approve_leave_request)

    with TestClient(app) as client:
        list_resp = client.get("/hr/admin/leave-requests")
        assert list_resp.status_code == 200
        assert list_resp.json()["requests"][0]["employee_name"] == "Ada Lovelace"

        approve_resp = client.post("/hr/admin/leave-requests/r1/approve")
        assert approve_resp.status_code == 200
        assert approve_resp.json()["status"] == "approved"


def test_manager_cannot_approve_a_request_outside_their_team(monkeypatch):
    app.dependency_overrides[get_current_user] = _manager_user
    monkeypatch.setattr(deps_module.employee_directory, "is_manager", lambda email: email == "grace@zensark.com")
    monkeypatch.setattr(mcp_tools.employee_directory, "all_entries", lambda: {"bob@zensark.com": _unrelated_entry()})

    async def fake_get_access_token_for(user):
        return "access-token"

    async def fake_get_org_pending_leave_requests(access_token):
        return [{
            "record_id": "r9", "employee_erecno": "456", "leave_type": "Casual",
            "from_date": "2026-08-01", "to_date": "2026-08-02", "status": "Pending",
        }]

    def fail_if_called(*args, **kwargs):
        raise AssertionError("must not approve a request outside the manager's own reports")

    monkeypatch.setattr(hr_router_module, "get_access_token_for", fake_get_access_token_for)
    monkeypatch.setattr(zp, "get_org_pending_leave_requests", fake_get_org_pending_leave_requests)
    monkeypatch.setattr(zp, "approve_leave_request", fail_if_called)

    with TestClient(app) as client:
        resp = client.post("/hr/admin/leave-requests/r9/approve")

    assert resp.status_code == 403


def test_plain_employee_without_reports_still_forbidden_from_approvals(monkeypatch):
    app.dependency_overrides[get_current_user] = _employee_user
    monkeypatch.setattr(deps_module.employee_directory, "is_manager", lambda email: False)

    with TestClient(app) as client:
        resp = client.get("/hr/admin/leave-requests")

    assert resp.status_code == 403


def test_manager_still_forbidden_from_fully_admin_only_endpoints(monkeypatch):
    app.dependency_overrides[get_current_user] = _manager_user
    monkeypatch.setattr(deps_module.employee_directory, "is_manager", lambda email: email == "grace@zensark.com")

    with TestClient(app) as client:
        resp = client.get("/hr/admin/analytics")

    assert resp.status_code == 403


def test_leave_policy_crud_round_trips(monkeypatch):
    import hr.leave_policy as leave_policy_module
    from hr.leave_policy import LeavePolicyStore

    app.dependency_overrides[get_current_user] = _admin_user
    test_store = LeavePolicyStore()

    async def fake_execute(query, *args):
        return "OK"

    # upsert()/delete() write through hr.leave_policy's module-level `db`
    # import (Phase 8) regardless of which store instance calls them.
    monkeypatch.setattr(leave_policy_module.db, "execute", fake_execute)
    monkeypatch.setattr(hr_router_module, "leave_policy_store", test_store)

    with TestClient(app) as client:
        put_resp = client.put("/hr/admin/leave-policy", json={
            "leave_type": "Sick Leave", "annual_entitlement": 6.0,
            "accrual_frequency": "yearly", "accrual_anchor_day": 1,
        })
        assert put_resp.status_code == 200

        get_resp = client.get("/hr/admin/leave-policy")
        assert get_resp.status_code == 200
        policies = get_resp.json()["policies"]
        assert any(p["leave_type"] == "Sick Leave" for p in policies)

        delete_resp = client.delete("/hr/admin/leave-policy/Sick Leave")
        assert delete_resp.status_code == 200

        get_resp_after = client.get("/hr/admin/leave-policy")
        assert get_resp_after.json()["policies"] == []


def test_get_profile_happy_path(monkeypatch):
    app.dependency_overrides[get_current_user] = _employee_user

    async def fake_get_access_token_for(user):
        return "access-token"

    async def fake_get_employee_profile(access_token, user):
        return {"employee_id": "EMP001", "first_name": "Ada", "last_name": "Lovelace"}

    monkeypatch.setattr(hr_router_module, "get_access_token_for", fake_get_access_token_for)
    monkeypatch.setattr(mcp_tools, "_get_employee_profile", fake_get_employee_profile)

    with TestClient(app) as client:
        resp = client.get("/hr/profile")

    assert resp.status_code == 200
    assert resp.json()["employee_id"] == "EMP001"


def test_update_profile_rejects_empty_body(monkeypatch):
    app.dependency_overrides[get_current_user] = _employee_user

    async def fake_get_access_token_for(user):
        return "access-token"

    monkeypatch.setattr(hr_router_module, "get_access_token_for", fake_get_access_token_for)

    with TestClient(app) as client:
        resp = client.put("/hr/profile", json={})

    assert resp.status_code == 400


def test_update_profile_only_forwards_provided_fields(monkeypatch):
    app.dependency_overrides[get_current_user] = _employee_user
    captured = {}

    async def fake_get_access_token_for(user):
        return "access-token"

    async def fake_resolve_own_erecno(access_token, user):
        return "999"

    async def fake_update_employee_profile(access_token, erecno, fields):
        captured["erecno"] = erecno
        captured["fields"] = fields
        return {"status": 0}

    monkeypatch.setattr(hr_router_module, "get_access_token_for", fake_get_access_token_for)
    monkeypatch.setattr(mcp_tools, "_resolve_own_erecno", fake_resolve_own_erecno)
    monkeypatch.setattr(zp, "update_employee_profile", fake_update_employee_profile)

    with TestClient(app) as client:
        resp = client.put("/hr/profile", json={"mobile": "555-0100"})

    assert resp.status_code == 200
    assert captured["erecno"] == "999"
    assert captured["fields"] == {"mobile": "555-0100"}


def test_get_audit_log_happy_path(monkeypatch):
    from hr.audit import AuditEntry

    app.dependency_overrides[get_current_user] = _admin_user

    async def fake_list_recent(limit=100):
        return [AuditEntry(id=1, actor_email="admin@zensark.com", action="approve_leave", target="r1", detail={}, created_at="2026-07-28T00:00:00")]

    monkeypatch.setattr(hr_router_module.audit, "list_recent", fake_list_recent)

    with TestClient(app) as client:
        resp = client.get("/hr/admin/audit-log")

    assert resp.status_code == 200
    entries = resp.json()["entries"]
    assert entries[0]["action"] == "approve_leave"
    assert entries[0]["actor_email"] == "admin@zensark.com"


def test_zoho_connection_health_reports_not_configured(monkeypatch):
    import auth.admin_connection as admin_connection_module

    app.dependency_overrides[get_current_user] = _admin_user
    monkeypatch.setattr(admin_connection_module, "ZOHO_ADMIN_REFRESH_TOKEN", "", raising=False)
    monkeypatch.setattr(hr_router_module, "ZOHO_ADMIN_REFRESH_TOKEN", "", raising=False)

    with TestClient(app) as client:
        resp = client.get("/hr/admin/zoho-connection-health")

    assert resp.status_code == 200
    body = resp.json()
    assert body["admin_connection_configured"] is False
    assert body["admin_connection_alive"] is False
    assert "not set" in body["admin_connection_error"]


def test_zoho_connection_health_reports_alive_connection(monkeypatch):
    app.dependency_overrides[get_current_user] = _admin_user
    monkeypatch.setattr(hr_router_module, "ZOHO_ADMIN_REFRESH_TOKEN", "fake-refresh-token", raising=False)

    async def fake_get_valid_access_token():
        return "fresh-access-token"

    monkeypatch.setattr(hr_router_module.admin_connection, "get_valid_access_token", fake_get_valid_access_token)

    with TestClient(app) as client:
        resp = client.get("/hr/admin/zoho-connection-health")

    assert resp.status_code == 200
    body = resp.json()
    assert body["admin_connection_configured"] is True
    assert body["admin_connection_alive"] is True
    assert body["admin_connection_error"] is None
    assert "ZOHOPEOPLE.leave.READ" in body["configured_scopes"]


def test_zoho_connection_health_reports_broken_connection_and_last_error(monkeypatch):
    from auth.admin_connection import AdminConnectionError

    app.dependency_overrides[get_current_user] = _admin_user
    monkeypatch.setattr(hr_router_module, "ZOHO_ADMIN_REFRESH_TOKEN", "fake-refresh-token", raising=False)

    async def fake_get_valid_access_token():
        raise AdminConnectionError("Could not refresh the admin Zoho connection: invalid_client")

    monkeypatch.setattr(hr_router_module.admin_connection, "get_valid_access_token", fake_get_valid_access_token)
    monkeypatch.setattr(zp, "get_last_error", lambda: {"message": "Zoho error 7218: Invalid OAuth Scope", "at": "2026-07-28T00:00:00+00:00"})

    with TestClient(app) as client:
        resp = client.get("/hr/admin/zoho-connection-health")

    assert resp.status_code == 200
    body = resp.json()
    assert body["admin_connection_configured"] is True
    assert body["admin_connection_alive"] is False
    assert "invalid_client" in body["admin_connection_error"]
    assert "7218" in body["last_zoho_api_error"]["message"]
