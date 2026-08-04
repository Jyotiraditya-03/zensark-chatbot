from dataclasses import dataclass
from datetime import date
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


def _other_directory_entry() -> DirectoryEntry:
    """A different employee, reporting to a different manager - used to
    prove a manager's scoping never leaks another team's requests."""
    return DirectoryEntry(
        erecno="456", email="bob@zensark.com", employee_id="EMP002", first_name="Bob", last_name="Jones",
        department="Sales", designation="Rep", employment_status="Active",
        date_of_joining="01-Jan-2021", location="Remote", manager_name="Someone Else", manager_email="other@zensark.com",
    )


def _manager_user() -> CurrentUser:
    return CurrentUser(zuid="z3", email="grace@zensark.com", name="Grace", role="employee", auth_method="zoho_oauth")


async def _async_return(value):
    """A one-line stand-in for an async fake that just needs to return a
    fixed value - `lambda *a: _async_return(x)` is awaitable since calling
    an async function produces a coroutine, without needing a full `async
    def fake_x(...): return x` block for every trivial mock."""
    return value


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
    # Admin caller specifically - this test is about the erecno->name
    # mapping wiring, not scoping (see the dedicated manager-scoping tests
    # below); an admin's own scoping is always a no-op, isolating that.
    async def fake_get_org_leave_summary(access_token):
        return {"by_erecno": {"123": [{"leave_type": "Casual", "balance": 5, "booked": 1}]}}

    monkeypatch.setattr(tools.zp, "get_org_leave_summary", fake_get_org_leave_summary)
    monkeypatch.setattr(tools.employee_directory, "all_entries", lambda: {"ada@zensark.com": _directory_entry()})

    admin = CurrentUser(zuid="z9", email="admin@zensark.com", name="Admin", role="admin", auth_method="zoho_oauth")
    result = await tools._get_org_leave_summary("token", admin)

    assert result["employees"][0]["name"] == "Ada Lovelace"


async def test_manager_only_sees_their_own_reports_leave_summary(monkeypatch):
    async def fake_get_org_leave_summary(access_token):
        return {"by_erecno": {
            "123": [{"leave_type": "Casual", "balance": 5, "booked": 1}],
            "456": [{"leave_type": "Sick Leave", "balance": 6, "booked": 0}],
        }}

    monkeypatch.setattr(tools.zp, "get_org_leave_summary", fake_get_org_leave_summary)
    monkeypatch.setattr(
        tools.employee_directory, "all_entries",
        lambda: {"ada@zensark.com": _directory_entry(), "bob@zensark.com": _other_directory_entry()},
    )

    result = await tools._get_org_leave_summary("token", _manager_user())

    assert [e["name"] for e in result["employees"]] == ["Ada Lovelace"]


async def test_admin_sees_every_employees_leave_summary(monkeypatch):
    async def fake_get_org_leave_summary(access_token):
        return {"by_erecno": {
            "123": [{"leave_type": "Casual", "balance": 5, "booked": 1}],
            "456": [{"leave_type": "Sick Leave", "balance": 6, "booked": 0}],
        }}

    monkeypatch.setattr(tools.zp, "get_org_leave_summary", fake_get_org_leave_summary)
    monkeypatch.setattr(
        tools.employee_directory, "all_entries",
        lambda: {"ada@zensark.com": _directory_entry(), "bob@zensark.com": _other_directory_entry()},
    )

    admin = CurrentUser(zuid="z9", email="admin@zensark.com", name="Admin", role="admin", auth_method="zoho_oauth")
    result = await tools._get_org_leave_summary("token", admin)

    assert {e["name"] for e in result["employees"]} == {"Ada Lovelace", "Bob Jones"}


async def test_get_reporting_manager_internal_login_never_returns_a_contact_email(monkeypatch):
    def fail_if_called(*args, **kwargs):
        raise AssertionError("must not call Zoho for an internal-login manager lookup")

    monkeypatch.setattr(tools.zp, "get_reporting_manager", fail_if_called)
    monkeypatch.setattr(tools.employee_directory, "lookup", lambda email: _directory_entry())

    result = await tools._get_reporting_manager("token", _internal_user())

    assert result["has_manager"] is True
    assert result["manager_name"] == "Grace"
    assert "manager_email" not in result


async def test_team_roster_reads_directory_only(monkeypatch):
    monkeypatch.setattr(tools.employee_directory, "all_entries", lambda: {"ada@zensark.com": _directory_entry()})

    result = await tools._list_team_roster("token", _zoho_oauth_user())

    assert result["roster"][0]["name"] == "Ada Lovelace"
    assert result["roster"][0]["department"] == "Engineering"
    # Regression test: the chat-facing roster tool must never hand out
    # contact emails (see hr/router.py's separate /directory endpoint for
    # the dashboard's own intentional, browsable email listing).
    assert "email" not in result["roster"][0]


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
    # Admin caller specifically (not _zoho_oauth_user(), an "employee" role) -
    # this test is about the name-attachment wiring, not scoping (see the
    # dedicated admin-vs-manager scoping tests below); an admin's own
    # scoping is always a no-op so it isolates that behavior cleanly.
    async def fake_get_org_pending_leave_requests(access_token):
        return [{"employee_erecno": "123", "leave_type": "Sick Leave", "status": "Pending"}]

    monkeypatch.setattr(tools.zp, "get_org_pending_leave_requests", fake_get_org_pending_leave_requests)
    monkeypatch.setattr(tools.employee_directory, "all_entries", lambda: {"ada@zensark.com": _directory_entry()})

    admin = CurrentUser(zuid="z9", email="admin@zensark.com", name="Admin", role="admin", auth_method="zoho_oauth")
    result = await tools._list_pending_leave_requests("token", admin)

    assert result["requests"][0]["employee_name"] == "Ada Lovelace"


async def test_admin_sees_every_pending_request_regardless_of_manager(monkeypatch):
    async def fake_get_org_pending_leave_requests(access_token):
        return [
            {"record_id": "r1", "employee_erecno": "123", "leave_type": "Sick Leave", "status": "Pending"},
            {"record_id": "r2", "employee_erecno": "456", "leave_type": "Casual", "status": "Pending"},
        ]

    monkeypatch.setattr(tools.zp, "get_org_pending_leave_requests", fake_get_org_pending_leave_requests)
    monkeypatch.setattr(
        tools.employee_directory, "all_entries",
        lambda: {"ada@zensark.com": _directory_entry(), "bob@zensark.com": _other_directory_entry()},
    )

    admin = CurrentUser(zuid="z9", email="admin@zensark.com", name="Admin", role="admin", auth_method="zoho_oauth")
    result = await tools._list_pending_leave_requests("token", admin)

    assert {r["record_id"] for r in result["requests"]} == {"r1", "r2"}


async def test_manager_only_sees_their_own_reports_pending_requests(monkeypatch):
    async def fake_get_org_pending_leave_requests(access_token):
        return [
            {"record_id": "r1", "employee_erecno": "123", "leave_type": "Sick Leave", "status": "Pending"},
            {"record_id": "r2", "employee_erecno": "456", "leave_type": "Casual", "status": "Pending"},
        ]

    monkeypatch.setattr(tools.zp, "get_org_pending_leave_requests", fake_get_org_pending_leave_requests)
    monkeypatch.setattr(
        tools.employee_directory, "all_entries",
        lambda: {"ada@zensark.com": _directory_entry(), "bob@zensark.com": _other_directory_entry()},
    )

    result = await tools._list_pending_leave_requests("token", _manager_user())

    assert [r["record_id"] for r in result["requests"]] == ["r1"]


async def test_authorize_leave_action_allows_admin_for_any_record(monkeypatch):
    def fail_if_called(*args, **kwargs):
        raise AssertionError("admin never needs the pending-list lookup")

    monkeypatch.setattr(tools.zp, "get_org_pending_leave_requests", fail_if_called)
    admin = CurrentUser(zuid="z9", email="admin@zensark.com", name="Admin", role="admin", auth_method="zoho_oauth")

    await tools._authorize_leave_action("token", "r-anything", admin)  # must not raise


async def test_authorize_leave_action_allows_manager_for_own_report(monkeypatch):
    async def fake_get_org_pending_leave_requests(access_token):
        return [{"record_id": "r1", "employee_erecno": "123", "leave_type": "Sick Leave", "status": "Pending"}]

    monkeypatch.setattr(tools.zp, "get_org_pending_leave_requests", fake_get_org_pending_leave_requests)
    monkeypatch.setattr(tools.employee_directory, "all_entries", lambda: {"ada@zensark.com": _directory_entry()})

    await tools._authorize_leave_action("token", "r1", _manager_user())  # must not raise


async def test_authorize_leave_action_denies_manager_for_someone_elses_report(monkeypatch):
    async def fake_get_org_pending_leave_requests(access_token):
        return [{"record_id": "r9", "employee_erecno": "456", "leave_type": "Casual", "status": "Pending"}]

    monkeypatch.setattr(tools.zp, "get_org_pending_leave_requests", fake_get_org_pending_leave_requests)
    monkeypatch.setattr(tools.employee_directory, "all_entries", lambda: {"bob@zensark.com": _other_directory_entry()})

    try:
        await tools._authorize_leave_action("token", "r9", _manager_user())
        assert False, "expected ToolError"
    except ToolError:
        pass


async def test_authorize_own_leave_cancellation_allows_the_callers_own_request(monkeypatch):
    async def fake_get_own_leave_requests(access_token, erecno):
        return [{"record_id": "r1", "status": "Pending"}]

    monkeypatch.setattr(tools.zp, "resolve_own_erecno", lambda access_token, own_email: _async_return("999"))
    monkeypatch.setattr(tools.zp, "get_own_leave_requests", fake_get_own_leave_requests)

    await tools._authorize_own_leave_cancellation("token", _zoho_oauth_user(), "r1")  # must not raise


async def test_authorize_own_leave_cancellation_denies_someone_elses_request(monkeypatch):
    # Regression test for a real IDOR gap: hr/router.py's dashboard
    # POST /leave/{record_id}/cancel used to take record_id as a raw path
    # param and pass it straight to Zoho with no ownership check at all -
    # any signed-in employee could cancel any OTHER employee's pending
    # leave request just by guessing/knowing its record_id, since the
    # shared admin Zoho connection can't distinguish whose request it is.
    async def fake_get_own_leave_requests(access_token, erecno):
        return [{"record_id": "r1", "status": "Pending"}]

    monkeypatch.setattr(tools.zp, "resolve_own_erecno", lambda access_token, own_email: _async_return("999"))
    monkeypatch.setattr(tools.zp, "get_own_leave_requests", fake_get_own_leave_requests)

    try:
        await tools._authorize_own_leave_cancellation("token", _zoho_oauth_user(), "someone-elses-record-id")
        assert False, "expected ToolError"
    except ToolError:
        pass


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


def test_match_pending_requests_by_name():
    pending = [_pending("r1", "Ada Lovelace")]
    matches = tools._match_pending_requests("Ada", "", pending)
    assert [m["record_id"] for m in matches] == ["r1"]


def test_match_pending_requests_narrows_by_leave_type_when_ambiguous():
    pending = [
        _pending("r1", "Ada Lovelace", leave_type="Earned Leave"),
        _pending("r2", "Ada Lovelace", leave_type="Sick Leave"),
    ]
    matches = tools._match_pending_requests("Ada", "Sick Leave", pending)
    assert [m["record_id"] for m in matches] == ["r2"]


def test_match_pending_requests_stays_ambiguous_when_still_unresolved():
    pending = [
        _pending("r1", "Ada Lovelace", leave_type="Earned Leave"),
        _pending("r2", "Ada Lovelace", leave_type="Sick Leave"),
    ]
    matches = tools._match_pending_requests("Ada", "", pending)
    assert len(matches) == 2


def test_match_pending_requests_narrows_by_date_when_leave_type_does_not_resolve_it():
    # Same leave type, different dates - leave_type alone can't narrow this,
    # but a date hint (in a different format than Zoho's own dd-MMM-yyyy
    # storage, same as cancel's date-hint fix) still resolves it to one.
    pending = [
        _pending("r1", "Ada Lovelace", leave_type="Earned Leave", from_date="01-Aug-2026", to_date="03-Aug-2026"),
        _pending("r2", "Ada Lovelace", leave_type="Earned Leave", from_date="10-Aug-2026", to_date="10-Aug-2026"),
    ]
    matches = tools._match_pending_requests("Ada", "Earned Leave", pending, "2026-08-10")
    assert [m["record_id"] for m in matches] == ["r2"]


def test_match_pending_requests_no_match_returns_empty():
    pending = [_pending("r1", "Ada Lovelace")]
    assert tools._match_pending_requests("Someone Else", "", pending) == []


async def test_approve_leave_via_chat_approves_the_matched_request(monkeypatch):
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
    result = await tools._approve_leave_via_chat("token", admin, {"employee_name": "Ada"})

    assert result["resolution"] == "approved"
    assert approved["record_id"] == "r1"
    assert audited["actor_email"] == "admin@zensark.com"
    assert audited["action"] == "approve_leave"
    assert audited["target"] == "r1"


async def test_approve_leave_via_chat_requires_an_employee_name():
    admin = CurrentUser(zuid="z9", email="admin@zensark.com", name="Admin", role="admin", auth_method="zoho_oauth")
    try:
        await tools._approve_leave_via_chat("token", admin, {})
        assert False, "expected ToolError"
    except ToolError:
        pass


async def test_approve_leave_via_chat_none_pending(monkeypatch):
    async def fake_get_org_pending_leave_requests(access_token):
        return []

    def fail_if_called(*args, **kwargs):
        raise AssertionError("must not approve anything when nothing is pending")

    monkeypatch.setattr(tools.zp, "get_org_pending_leave_requests", fake_get_org_pending_leave_requests)
    monkeypatch.setattr(tools.zp, "approve_leave_request", fail_if_called)

    admin = CurrentUser(zuid="z9", email="admin@zensark.com", name="Admin", role="admin", auth_method="zoho_oauth")
    result = await tools._approve_leave_via_chat("token", admin, {"employee_name": "Ada"})

    assert result["resolution"] == "none_pending"


async def test_reject_leave_via_chat_never_acts_when_ambiguous(monkeypatch):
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
    result = await tools._reject_leave_via_chat("token", admin, {"employee_name": "Ada"})

    assert result["resolution"] == "ambiguous"
    assert len(result["matches"]) == 2


async def test_reject_leave_via_chat_rejects_the_matched_request(monkeypatch):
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
    result = await tools._reject_leave_via_chat("token", admin, {"employee_name": "Ada"})

    assert result["resolution"] == "rejected"
    assert rejected["record_id"] == "r1"


async def test_manager_can_approve_own_reports_request_via_chat(monkeypatch):
    approved = {}

    async def fake_get_org_pending_leave_requests(access_token):
        return [_pending("r1", "Ada Lovelace", employee_erecno="123")]

    async def fake_approve_leave_request(access_token, record_id):
        approved["record_id"] = record_id
        return {"status": 0}

    async def fake_record(actor_email, action, target=None, detail=None):
        return None

    monkeypatch.setattr(tools.zp, "get_org_pending_leave_requests", fake_get_org_pending_leave_requests)
    monkeypatch.setattr(tools.zp, "approve_leave_request", fake_approve_leave_request)
    monkeypatch.setattr(tools.employee_directory, "all_entries", lambda: {"ada@zensark.com": _directory_entry()})
    monkeypatch.setattr(tools.audit, "record", fake_record)

    result = await tools._approve_leave_via_chat("token", _manager_user(), {"employee_name": "Ada"})

    assert result["resolution"] == "approved"
    assert approved["record_id"] == "r1"


async def test_manager_naming_someone_outside_their_team_gets_no_match(monkeypatch):
    """Ada reports to Grace, Bob doesn't - scoping filters Bob out of the
    pending list before name-matching even runs. Ada being genuinely
    pending proves this resolves to "no_match" (there IS something Grace
    could act on, just not the one she named), not the misleading
    "none_pending" - and Bob's name must never appear in the candidates
    list either, or the "who's pending" hint would leak another team."""
    def fail_if_called(*args, **kwargs):
        raise AssertionError("must never approve a request outside the manager's own team")

    async def fake_get_org_pending_leave_requests(access_token):
        return [
            _pending("r1", "Ada Lovelace", employee_erecno="123"),
            _pending("r9", "Bob Jones", employee_erecno="456"),
        ]

    monkeypatch.setattr(tools.zp, "get_org_pending_leave_requests", fake_get_org_pending_leave_requests)
    monkeypatch.setattr(tools.zp, "approve_leave_request", fail_if_called)
    monkeypatch.setattr(
        tools.employee_directory, "all_entries",
        lambda: {"ada@zensark.com": _directory_entry(), "bob@zensark.com": _other_directory_entry()},
    )

    result = await tools._approve_leave_via_chat("token", _manager_user(), {"employee_name": "Bob"})

    assert result["resolution"] == "no_match"
    assert all(p["employee_name"] != "Bob Jones" for p in result["pending"])


async def test_apply_leave_via_chat_submits_and_audits(monkeypatch):
    applied = {}
    audited = {}

    async def fake_apply_leave(access_token, erecno, leave_type, from_date, to_date, reason, day_type):
        applied.update(erecno=erecno, leave_type=leave_type, from_date=from_date, to_date=to_date, day_type=day_type)
        return {"status": 0}

    async def fake_record(actor_email, action, target=None, detail=None):
        audited.update(actor_email=actor_email, action=action, detail=detail)

    monkeypatch.setattr(tools.zp, "resolve_own_erecno", lambda access_token, own_email: _async_return("999"))
    monkeypatch.setattr(tools.zp, "apply_leave", fake_apply_leave)
    monkeypatch.setattr(tools.audit, "record", fake_record)

    result = await tools._apply_leave_via_chat("token", _zoho_oauth_user(), {
        "leave_type": "Earned Leave", "from_date": "2026-08-01", "to_date": "2026-08-03", "reason": "Trip",
    })

    assert result["status"] == "submitted"
    assert applied["erecno"] == "999"
    assert applied["leave_type"] == "Earned Leave"
    assert audited["action"] == "apply_leave"


async def test_apply_leave_via_chat_rejects_missing_fields():
    try:
        await tools._apply_leave_via_chat("token", _zoho_oauth_user(), {"leave_type": "Earned Leave"})
        assert False, "expected ToolError"
    except ToolError:
        pass


async def test_apply_leave_via_chat_rejects_end_before_start(monkeypatch):
    monkeypatch.setattr(tools.zp, "resolve_own_erecno", lambda access_token, own_email: _async_return("999"))
    try:
        await tools._apply_leave_via_chat("token", _zoho_oauth_user(), {
            "leave_type": "Earned Leave", "from_date": "2026-08-05", "to_date": "2026-08-01",
        })
        assert False, "expected ToolError"
    except ToolError:
        pass


def test_parse_date_lenient_handles_strict_iso():
    assert tools._parse_date_lenient("2026-08-01") == date(2026, 8, 1)


def test_parse_date_lenient_handles_ordinal_natural_language():
    # The exact phrasing that broke a real chat session: "2nd august 2026".
    assert tools._parse_date_lenient("2nd august 2026") == date(2026, 8, 2)
    assert tools._parse_date_lenient("30 July 2026") == date(2026, 7, 30)


def test_parse_date_lenient_handles_unpadded_year_first_numeric():
    # Regression test: "2026-8-1" (meant 1 Aug) used to silently misparse as
    # 8 Jan - date.fromisoformat rejects the missing zero-padding, and the
    # dateutil dayfirst=True fallback then applied day-before-month logic to
    # a year-first date whose field order was never actually ambiguous.
    assert tools._parse_date_lenient("2026-8-1") == date(2026, 8, 1)
    assert tools._parse_date_lenient("2026/8/15") == date(2026, 8, 15)


def test_parse_date_lenient_raises_value_error_for_gibberish():
    try:
        tools._parse_date_lenient("not a date at all")
        assert False, "expected ValueError"
    except ValueError:
        pass


def test_parse_time_lenient_handles_strict_24_hour():
    assert tools._parse_time_lenient("09:00") == "09:00"
    assert tools._parse_time_lenient("18:00") == "18:00"
    assert tools._parse_time_lenient("9:00") == "09:00"
    assert tools._parse_time_lenient("00:00") == "00:00"
    assert tools._parse_time_lenient("23:59") == "23:59"


def test_parse_time_lenient_handles_meridiem_phrasing():
    # The phrasing an employee would actually type, even though the tool
    # schema asks the agent for strict HH:MM - same "the model doesn't
    # always comply" defense-in-depth as _parse_date_lenient.
    assert tools._parse_time_lenient("9am") == "09:00"
    assert tools._parse_time_lenient("9:00 AM") == "09:00"
    assert tools._parse_time_lenient("5:30pm") == "17:30"
    assert tools._parse_time_lenient("12am") == "00:00"
    assert tools._parse_time_lenient("12pm") == "12:00"
    assert tools._parse_time_lenient("9.30am") == "09:30"


def test_parse_time_lenient_rejects_ambiguous_bare_numbers():
    # A bare "9" or "930" has no am/pm marker or separator to disambiguate -
    # dateutil would silently treat it as a *date* (day-of-month) and default
    # the time fields instead of raising, reproducing the exact
    # silent-misparse failure mode this helper exists to avoid. Reject
    # rather than guess.
    for gibberish in ("9", "930", "24:00", "nine am", "", "9:60am"):
        try:
            tools._parse_time_lenient(gibberish)
            assert False, f"expected ValueError for {gibberish!r}"
        except ValueError:
            pass


async def test_apply_leave_via_chat_accepts_a_natural_language_date(monkeypatch):
    applied = {}

    async def fake_apply_leave(access_token, erecno, leave_type, from_date, to_date, reason, day_type):
        applied.update(from_date=from_date, to_date=to_date)
        return {"status": 0}

    monkeypatch.setattr(tools.zp, "resolve_own_erecno", lambda access_token, own_email: _async_return("999"))
    monkeypatch.setattr(tools.zp, "apply_leave", fake_apply_leave)
    monkeypatch.setattr(tools.audit, "record", lambda *a, **k: _async_return(None))

    result = await tools._apply_leave_via_chat("token", _zoho_oauth_user(), {
        "leave_type": "Sick Leave", "from_date": "30 july 2026", "to_date": "2nd august 2026", "reason": "flu",
    })

    assert result["status"] == "submitted"
    assert applied["from_date"] == date(2026, 7, 30)
    assert applied["to_date"] == date(2026, 8, 2)


async def test_apply_leave_via_chat_still_rejects_truly_unparseable_dates(monkeypatch):
    monkeypatch.setattr(tools.zp, "resolve_own_erecno", lambda access_token, own_email: _async_return("999"))
    try:
        await tools._apply_leave_via_chat("token", _zoho_oauth_user(), {
            "leave_type": "Earned Leave", "from_date": "sometime soon", "to_date": "sometime soon",
        })
        assert False, "expected ToolError"
    except ToolError:
        pass


async def test_cancel_leave_via_chat_cancels_the_only_pending_request(monkeypatch):
    cancelled = {}

    async def fake_get_own_leave_requests(access_token, erecno):
        return [{"record_id": "r1", "leave_type": "Earned Leave", "from_date": "01-Aug-2026", "to_date": "03-Aug-2026", "status": "Pending"}]

    async def fake_cancel_leave_request(access_token, record_id):
        cancelled["record_id"] = record_id
        return {"message": "Leave Cancelled"}

    monkeypatch.setattr(tools.zp, "resolve_own_erecno", lambda access_token, own_email: _async_return("999"))
    monkeypatch.setattr(tools.zp, "get_own_leave_requests", fake_get_own_leave_requests)
    monkeypatch.setattr(tools.zp, "cancel_leave_request", fake_cancel_leave_request)
    monkeypatch.setattr(tools.audit, "record", lambda *a, **k: _async_return(None))

    result = await tools._cancel_leave_via_chat("token", _zoho_oauth_user(), {})

    assert result["resolution"] == "cancelled"
    assert cancelled["record_id"] == "r1"


async def test_cancel_leave_via_chat_narrows_by_date_hint_across_formats(monkeypatch):
    # Regression test: Zoho stores from_date/to_date as dd-MMM-yyyy
    # ("10-Aug-2026"), but the model may reasonably send the date hint as
    # ISO (every other tool schema asks it to). A raw string-equality
    # compare would never match across those two formats and silently fall
    # back to the full, unnarrowed candidate list.
    cancelled = {}

    async def fake_get_own_leave_requests(access_token, erecno):
        return [
            {"record_id": "r1", "leave_type": "Earned Leave", "from_date": "01-Aug-2026", "to_date": "03-Aug-2026", "status": "Pending"},
            {"record_id": "r2", "leave_type": "Sick Leave", "from_date": "10-Aug-2026", "to_date": "10-Aug-2026", "status": "Pending"},
        ]

    async def fake_cancel_leave_request(access_token, record_id):
        cancelled["record_id"] = record_id
        return {"message": "Leave Cancelled"}

    monkeypatch.setattr(tools.zp, "resolve_own_erecno", lambda access_token, own_email: _async_return("999"))
    monkeypatch.setattr(tools.zp, "get_own_leave_requests", fake_get_own_leave_requests)
    monkeypatch.setattr(tools.zp, "cancel_leave_request", fake_cancel_leave_request)
    monkeypatch.setattr(tools.audit, "record", lambda *a, **k: _async_return(None))

    result = await tools._cancel_leave_via_chat("token", _zoho_oauth_user(), {"date": "2026-08-10"})

    assert result["resolution"] == "cancelled"
    assert cancelled["record_id"] == "r2"


async def test_cancel_leave_via_chat_ambiguous_with_multiple_pending(monkeypatch):
    def fail_if_called(*args, **kwargs):
        raise AssertionError("must never cancel when the target is ambiguous")

    async def fake_get_own_leave_requests(access_token, erecno):
        return [
            {"record_id": "r1", "leave_type": "Earned Leave", "from_date": "01-Aug-2026", "to_date": "03-Aug-2026", "status": "Pending"},
            {"record_id": "r2", "leave_type": "Sick Leave", "from_date": "10-Aug-2026", "to_date": "10-Aug-2026", "status": "Pending"},
        ]

    monkeypatch.setattr(tools.zp, "resolve_own_erecno", lambda access_token, own_email: _async_return("999"))
    monkeypatch.setattr(tools.zp, "get_own_leave_requests", fake_get_own_leave_requests)
    monkeypatch.setattr(tools.zp, "cancel_leave_request", fail_if_called)

    result = await tools._cancel_leave_via_chat("token", _zoho_oauth_user(), {})

    assert result["resolution"] == "ambiguous"


async def test_regularize_attendance_via_chat_submits_and_audits(monkeypatch):
    submitted = {}

    async def fake_submit_attendance_regularization(access_token, erecno, for_date, check_in, check_out, reason):
        submitted.update(erecno=erecno, for_date=for_date, check_in=check_in, check_out=check_out)
        return {"status": 0}

    monkeypatch.setattr(tools.zp, "resolve_own_erecno", lambda access_token, own_email: _async_return("999"))
    monkeypatch.setattr(tools.zp, "submit_attendance_regularization", fake_submit_attendance_regularization)
    monkeypatch.setattr(tools.audit, "record", lambda *a, **k: _async_return(None))

    result = await tools._regularize_attendance_via_chat("token", _zoho_oauth_user(), {
        "date": "2026-07-27", "check_in": "09:00", "check_out": "18:00", "reason": "Forgot to check in",
    })

    assert result["status"] == "submitted"
    assert submitted["erecno"] == "999"
    assert submitted["check_in"] == "09:00"


async def test_regularize_attendance_via_chat_rejects_missing_fields():
    try:
        await tools._regularize_attendance_via_chat("token", _zoho_oauth_user(), {"date": "2026-07-27"})
        assert False, "expected ToolError"
    except ToolError:
        pass


async def test_regularize_attendance_via_chat_normalizes_meridiem_times(monkeypatch):
    submitted = {}

    async def fake_submit_attendance_regularization(access_token, erecno, for_date, check_in, check_out, reason):
        submitted.update(check_in=check_in, check_out=check_out)
        return {"status": 0}

    monkeypatch.setattr(tools.zp, "resolve_own_erecno", lambda access_token, own_email: _async_return("999"))
    monkeypatch.setattr(tools.zp, "submit_attendance_regularization", fake_submit_attendance_regularization)
    monkeypatch.setattr(tools.audit, "record", lambda *a, **k: _async_return(None))

    result = await tools._regularize_attendance_via_chat("token", _zoho_oauth_user(), {
        "date": "2026-07-27", "check_in": "9am", "check_out": "6:30 PM", "reason": "Forgot to check in",
    })

    assert result["status"] == "submitted"
    assert submitted["check_in"] == "09:00"
    assert submitted["check_out"] == "18:30"


async def test_regularize_attendance_via_chat_rejects_unparseable_time(monkeypatch):
    monkeypatch.setattr(tools.zp, "resolve_own_erecno", lambda access_token, own_email: _async_return("999"))
    try:
        await tools._regularize_attendance_via_chat("token", _zoho_oauth_user(), {
            "date": "2026-07-27", "check_in": "whenever", "check_out": "18:00",
        })
        assert False, "expected ToolError"
    except ToolError:
        pass


def test_admin_only_and_approver_tools_are_role_gated():
    assert tools.TOOLS["list_team_roster"].required_role == "admin"
    assert tools.TOOLS["get_org_leave_calendar"].required_role == "admin"
    assert tools.TOOLS["get_hr_analytics_summary"].required_role == "admin"
    assert tools.TOOLS["get_org_leave_summary"].required_role == "approver"
    assert tools.TOOLS["list_pending_leave_requests"].required_role == "approver"
    assert tools.TOOLS["approve_leave_via_chat"].required_role == "approver"
    assert tools.TOOLS["reject_leave_via_chat"].required_role == "approver"
    assert tools.TOOLS["get_leave_balance"].required_role is None
    assert tools.TOOLS["apply_leave_via_chat"].required_role is None


async def test_get_hr_analytics_summary_counts_headcount_by_department(monkeypatch):
    async def fake_get_org_leave_summary(access_token):
        return {"by_erecno": {}}

    monkeypatch.setattr(tools.zp, "get_org_leave_summary", fake_get_org_leave_summary)
    monkeypatch.setattr(tools.employee_directory, "all_entries", lambda: {"ada@zensark.com": _directory_entry()})

    result = await tools._get_hr_analytics_summary("token", _zoho_oauth_user())

    assert result["headcount_total"] == 1
    assert result["headcount_by_department"]["Engineering"] == 1
