from dataclasses import dataclass
from typing import Optional

from auth.dependencies import CurrentUser
from auth.directory import DirectoryEntry
from hr.leave_policy import LeavePolicyEntry
from mcp_server import tools
from mcp_server.tools import ToolError


def _zoho_oauth_user() -> CurrentUser:
    return CurrentUser(zuid="z1", email="ada@zensark.com", name="Ada", role="employee", auth_method="zoho_oauth")


def _internal_user() -> CurrentUser:
    return CurrentUser(zuid="123", email="ada@zensark.com", name="Ada", role="employee", auth_method="internal")


def _directory_entry() -> DirectoryEntry:
    return DirectoryEntry(
        erecno="123", email="ada@zensark.com", employee_id="EMP001", first_name="Ada", last_name="Lovelace",
        department="Engineering", designation="Analyst", employment_status="Active",
        date_of_joining="01-Jan-2020", location="Remote", manager_name="Grace", manager_email="grace@zensark.com",
    )


async def test_zoho_oauth_leave_balance_calls_search_based_client(monkeypatch):
    calls = {}

    async def fake_get_leave_balance(access_token, own_email):
        calls["own_email"] = own_email
        return {"balances": [{"leave_type": "Casual", "balance": 5, "booked": 1}]}

    monkeypatch.setattr(tools.zp, "get_leave_balance", fake_get_leave_balance)

    result = await tools._get_leave_balance("token", _zoho_oauth_user())

    assert calls["own_email"] == "ada@zensark.com"
    assert result["balances"][0]["leave_type"] == "Casual"


async def test_internal_login_leave_balance_uses_cached_erecno(monkeypatch):
    calls = {}

    async def fake_get_leave_balance_by_erecno(access_token, erecno):
        calls["erecno"] = erecno
        return {"balances": []}

    monkeypatch.setattr(tools.zp, "get_leave_balance_by_erecno", fake_get_leave_balance_by_erecno)
    monkeypatch.setattr(tools.employee_directory, "lookup", lambda email: _directory_entry())

    await tools._get_leave_balance("token", _internal_user())

    assert calls["erecno"] == "123"


async def test_internal_login_leave_balance_raises_if_not_in_directory(monkeypatch):
    monkeypatch.setattr(tools.employee_directory, "lookup", lambda email: None)
    try:
        await tools._get_leave_balance("token", _internal_user())
        assert False, "expected ToolError"
    except ToolError:
        pass


async def test_internal_login_profile_is_served_from_directory_without_a_zoho_call(monkeypatch):
    def fail_if_called(*args, **kwargs):
        raise AssertionError("must not call Zoho for an internal-login profile lookup")

    monkeypatch.setattr(tools.zp, "get_employee_profile", fail_if_called)
    monkeypatch.setattr(tools.employee_directory, "lookup", lambda email: _directory_entry())

    result = await tools._get_employee_profile("token", _internal_user())
    assert result["department"] == "Engineering"


async def test_org_leave_summary_maps_erecno_to_employee_name(monkeypatch):
    async def fake_get_org_leave_summary(access_token):
        return {"by_erecno": {"123": [{"leave_type": "Casual", "balance": 5, "booked": 1}]}}

    monkeypatch.setattr(tools.zp, "get_org_leave_summary", fake_get_org_leave_summary)
    monkeypatch.setattr(tools.employee_directory, "all_entries", lambda: {"ada@zensark.com": _directory_entry()})

    result = await tools._get_org_leave_summary("token", _zoho_oauth_user())

    assert result["employees"][0]["name"] == "Ada Lovelace"


async def test_team_roster_reads_directory_only(monkeypatch):
    monkeypatch.setattr(tools.employee_directory, "all_entries", lambda: {"ada@zensark.com": _directory_entry()})

    result = await tools._list_team_roster("token", _zoho_oauth_user())

    assert result["roster"][0]["email"] == "ada@zensark.com"
    assert result["roster"][0]["department"] == "Engineering"


# -- Phase 7 -----------------------------------------------------------

async def test_leave_balance_attaches_accrual_projection_when_policy_configured(monkeypatch):
    async def fake_get_leave_balance(access_token, own_email):
        return {"balances": [{"leave_type": "Earned Leave", "balance": 10, "booked": 2}]}

    monkeypatch.setattr(tools.zp, "get_leave_balance", fake_get_leave_balance)
    fake_policy = LeavePolicyEntry(
        leave_type="earned leave", annual_entitlement=12.0, accrual_frequency="monthly", accrual_anchor_day=1,
    )
    monkeypatch.setattr(tools.leave_policy_store, "get_all", lambda: {"earned leave": fake_policy})

    result = await tools._get_leave_balance("token", _zoho_oauth_user())

    balance = result["balances"][0]
    assert balance["entitlement"] == 12.0
    assert balance["accrual"]["accrual_amount"] == 1.0


async def test_leave_balance_has_no_projection_when_no_policy_configured(monkeypatch):
    async def fake_get_leave_balance(access_token, own_email):
        return {"balances": [{"leave_type": "Casual Leave", "balance": 3, "booked": 0}]}

    monkeypatch.setattr(tools.zp, "get_leave_balance", fake_get_leave_balance)
    monkeypatch.setattr(tools.leave_policy_store, "get_all", lambda: {})

    result = await tools._get_leave_balance("token", _zoho_oauth_user())

    balance = result["balances"][0]
    assert balance["entitlement"] is None
    assert balance["accrual"] is None


async def test_get_holiday_calendar_returns_holidays(monkeypatch):
    async def fake_get_holidays(access_token, year=None):
        return [{"name": "New Year", "date": "01-Jan-2026"}]

    monkeypatch.setattr(tools.zp, "get_holidays", fake_get_holidays)

    result = await tools._get_holiday_calendar("token", _zoho_oauth_user())
    assert result["holidays"][0]["name"] == "New Year"


async def test_get_my_leave_requests_zoho_oauth_resolves_erecno_first(monkeypatch):
    calls = {}

    async def fake_resolve_own_erecno(access_token, own_email):
        calls["own_email"] = own_email
        return "999"

    async def fake_get_own_leave_requests(access_token, erecno):
        calls["erecno"] = erecno
        return [{"record_id": "r1", "status": "Pending"}]

    monkeypatch.setattr(tools.zp, "resolve_own_erecno", fake_resolve_own_erecno)
    monkeypatch.setattr(tools.zp, "get_own_leave_requests", fake_get_own_leave_requests)

    result = await tools._get_my_leave_requests("token", _zoho_oauth_user())

    assert calls["own_email"] == "ada@zensark.com"
    assert calls["erecno"] == "999"
    assert result["requests"][0]["status"] == "Pending"


async def test_get_my_leave_requests_internal_uses_cached_erecno_without_zoho_email_search(monkeypatch):
    def fail_if_called(*args, **kwargs):
        raise AssertionError("must not resolve erecno via Zoho for an internal-login session")

    monkeypatch.setattr(tools.zp, "resolve_own_erecno", fail_if_called)
    monkeypatch.setattr(tools.employee_directory, "lookup", lambda email: _directory_entry())

    async def fake_get_own_leave_requests(access_token, erecno):
        assert erecno == "123"
        return []

    monkeypatch.setattr(tools.zp, "get_own_leave_requests", fake_get_own_leave_requests)

    result = await tools._get_my_leave_requests("token", _internal_user())
    assert result["requests"] == []


async def test_get_my_attendance_uses_a_30_day_window(monkeypatch):
    captured = {}

    async def fake_resolve_own_erecno(access_token, own_email):
        return "999"

    async def fake_get_own_attendance(access_token, erecno, from_date, to_date):
        captured["erecno"] = erecno
        captured["window_days"] = (to_date - from_date).days
        return [{"date": "2026-07-27"}]

    monkeypatch.setattr(tools.zp, "resolve_own_erecno", fake_resolve_own_erecno)
    monkeypatch.setattr(tools.zp, "get_own_attendance", fake_get_own_attendance)

    result = await tools._get_my_attendance("token", _zoho_oauth_user())

    assert captured["erecno"] == "999"
    assert captured["window_days"] == 30
    assert result["attendance"][0]["date"] == "2026-07-27"


async def test_list_pending_leave_requests_attaches_employee_names(monkeypatch):
    async def fake_get_org_pending_leave_requests(access_token):
        return [{"employee_erecno": "123", "leave_type": "Sick Leave", "status": "Pending"}]

    monkeypatch.setattr(tools.zp, "get_org_pending_leave_requests", fake_get_org_pending_leave_requests)
    monkeypatch.setattr(tools.employee_directory, "all_entries", lambda: {"ada@zensark.com": _directory_entry()})

    result = await tools._list_pending_leave_requests("token", _zoho_oauth_user())

    assert result["requests"][0]["employee_name"] == "Ada Lovelace"


async def test_get_org_leave_calendar_looks_14_days_ahead(monkeypatch):
    captured = {}

    async def fake_get_org_leave_calendar(access_token, from_date, to_date):
        captured["window_days"] = (to_date - from_date).days
        return [{"employee_erecno": "123"}]

    monkeypatch.setattr(tools.zp, "get_org_leave_calendar", fake_get_org_leave_calendar)
    monkeypatch.setattr(tools.employee_directory, "all_entries", lambda: {"ada@zensark.com": _directory_entry()})

    result = await tools._get_org_leave_calendar("token", _zoho_oauth_user())

    assert captured["window_days"] == 14
    assert result["who_is_out"][0]["employee_name"] == "Ada Lovelace"


def _pending(record_id, name, leave_type="Earned Leave", from_date="2026-08-01", to_date="2026-08-02", employee_erecno="123"):
    # employee_erecno defaults to "123" to match _directory_entry()'s erecno -
    # the handler-level tests below run this through _attach_employee_names,
    # which OVERWRITES employee_name by looking up employee_erecno against
    # employee_directory.all_entries(), so the two must agree for `name` to
    # survive. The direct _match_pending_requests unit tests above bypass
    # that lookup entirely (call the function directly), so employee_erecno
    # is irrelevant there.
    return {
        "record_id": record_id, "employee_erecno": employee_erecno, "employee_name": name,
        "leave_type": leave_type, "from_date": from_date, "to_date": to_date, "status": "Pending",
    }


def test_match_pending_requests_by_first_name():
    pending = [_pending("r1", "Ada Lovelace")]
    matches = tools._match_pending_requests("please approve ada's leave", pending)
    assert [m["record_id"] for m in matches] == ["r1"]


def test_match_pending_requests_narrows_by_leave_type_when_ambiguous():
    pending = [
        _pending("r1", "Ada Lovelace", leave_type="Earned Leave"),
        _pending("r2", "Ada Lovelace", leave_type="Sick Leave"),
    ]
    matches = tools._match_pending_requests("reject ada's sick leave request", pending)
    assert [m["record_id"] for m in matches] == ["r2"]


def test_match_pending_requests_stays_ambiguous_when_still_unresolved():
    pending = [
        _pending("r1", "Ada Lovelace", leave_type="Earned Leave"),
        _pending("r2", "Ada Lovelace", leave_type="Sick Leave"),
    ]
    matches = tools._match_pending_requests("approve ada's leave request", pending)
    assert len(matches) == 2


def test_match_pending_requests_no_match_returns_empty():
    pending = [_pending("r1", "Ada Lovelace")]
    assert tools._match_pending_requests("approve the leave request", pending) == []


async def test_admin_approve_leave_via_chat_approves_the_matched_request(monkeypatch):
    approved = {}
    audited = {}

    async def fake_get_org_pending_leave_requests(access_token):
        return [_pending("r1", "Ada Lovelace")]

    async def fake_approve_leave_request(access_token, record_id):
        approved["record_id"] = record_id
        return {"status": 0}

    async def fake_record(actor_email, action, target=None, detail=None):
        audited.update(actor_email=actor_email, action=action, target=target)

    monkeypatch.setattr(tools.zp, "get_org_pending_leave_requests", fake_get_org_pending_leave_requests)
    monkeypatch.setattr(tools.zp, "approve_leave_request", fake_approve_leave_request)
    monkeypatch.setattr(tools.employee_directory, "all_entries", lambda: {"ada@zensark.com": _directory_entry()})
    monkeypatch.setattr(tools.audit, "record", fake_record)

    admin = CurrentUser(zuid="z9", email="admin@zensark.com", name="Admin", role="admin", auth_method="zoho_oauth")
    token = tools.current_question.set("approve ada's leave request")
    try:
        result = await tools._admin_approve_leave_via_chat("token", admin)
    finally:
        tools.current_question.reset(token)

    assert result["resolution"] == "approved"
    assert approved["record_id"] == "r1"
    assert audited["actor_email"] == "admin@zensark.com"
    assert audited["action"] == "approve_leave"
    assert audited["target"] == "r1"


async def test_admin_approve_leave_via_chat_none_pending(monkeypatch):
    async def fake_get_org_pending_leave_requests(access_token):
        return []

    def fail_if_called(*args, **kwargs):
        raise AssertionError("must not approve anything when nothing is pending")

    monkeypatch.setattr(tools.zp, "get_org_pending_leave_requests", fake_get_org_pending_leave_requests)
    monkeypatch.setattr(tools.zp, "approve_leave_request", fail_if_called)

    admin = CurrentUser(zuid="z9", email="admin@zensark.com", name="Admin", role="admin", auth_method="zoho_oauth")
    token = tools.current_question.set("approve ada's leave request")
    try:
        result = await tools._admin_approve_leave_via_chat("token", admin)
    finally:
        tools.current_question.reset(token)

    assert result["resolution"] == "none_pending"


async def test_admin_reject_leave_via_chat_never_acts_when_ambiguous(monkeypatch):
    def fail_if_called(*args, **kwargs):
        raise AssertionError("must never reject when the target request is ambiguous")

    async def fake_get_org_pending_leave_requests(access_token):
        return [
            _pending("r1", "Ada Lovelace", leave_type="Earned Leave"),
            _pending("r2", "Ada Lovelace", leave_type="Sick Leave"),
        ]

    monkeypatch.setattr(tools.zp, "get_org_pending_leave_requests", fake_get_org_pending_leave_requests)
    monkeypatch.setattr(tools.zp, "reject_leave_request", fail_if_called)
    monkeypatch.setattr(tools.employee_directory, "all_entries", lambda: {"ada@zensark.com": _directory_entry()})

    admin = CurrentUser(zuid="z9", email="admin@zensark.com", name="Admin", role="admin", auth_method="zoho_oauth")
    token = tools.current_question.set("reject ada's leave request")
    try:
        result = await tools._admin_reject_leave_via_chat("token", admin)
    finally:
        tools.current_question.reset(token)

    assert result["resolution"] == "ambiguous"
    assert len(result["matches"]) == 2


async def test_admin_reject_leave_via_chat_rejects_the_matched_request(monkeypatch):
    rejected = {}

    async def fake_get_org_pending_leave_requests(access_token):
        return [_pending("r1", "Ada Lovelace")]

    async def fake_reject_leave_request(access_token, record_id, comment=""):
        rejected.update(record_id=record_id, comment=comment)
        return {"status": 0}

    async def fake_record(actor_email, action, target=None, detail=None):
        return None

    monkeypatch.setattr(tools.zp, "get_org_pending_leave_requests", fake_get_org_pending_leave_requests)
    monkeypatch.setattr(tools.zp, "reject_leave_request", fake_reject_leave_request)
    monkeypatch.setattr(tools.employee_directory, "all_entries", lambda: {"ada@zensark.com": _directory_entry()})
    monkeypatch.setattr(tools.audit, "record", fake_record)

    admin = CurrentUser(zuid="z9", email="admin@zensark.com", name="Admin", role="admin", auth_method="zoho_oauth")
    token = tools.current_question.set("reject ada's leave request")
    try:
        result = await tools._admin_reject_leave_via_chat("token", admin)
    finally:
        tools.current_question.reset(token)

    assert result["resolution"] == "rejected"
    assert rejected["record_id"] == "r1"


async def test_get_hr_analytics_summary_counts_headcount_by_department(monkeypatch):
    async def fake_get_org_leave_summary(access_token):
        return {"by_erecno": {}}

    monkeypatch.setattr(tools.zp, "get_org_leave_summary", fake_get_org_leave_summary)
    monkeypatch.setattr(tools.employee_directory, "all_entries", lambda: {"ada@zensark.com": _directory_entry()})

    result = await tools._get_hr_analytics_summary("token", _zoho_oauth_user())

    assert result["headcount_total"] == 1
    assert result["headcount_by_department"]["Engineering"] == 1
