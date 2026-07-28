from dataclasses import dataclass
from typing import Optional

from auth.dependencies import CurrentUser
from auth.directory import DirectoryEntry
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
