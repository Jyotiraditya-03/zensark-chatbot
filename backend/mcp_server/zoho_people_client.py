# ============================================================
# mcp_server/zoho_people_client.py - Thin Zoho People API wrapper
#
# Two different behaviors matter here, confirmed empirically against a
# real org (not just from docs):
#
#   1. The leave *report* endpoint (bookedAndBalance) does NOT self-scope
#      for Admin-role callers — an unfiltered call returned all 5 org
#      employees' data, not just the caller's. So get_leave_balance()
#      explicitly resolves the caller's own erecno (via the same
#      self-scoped email search as point 2 below) and passes it through
#      the documented `employee` JSONArray filter param. That explicit
#      filter is what keeps this "only your own data," per ADD §5 — never
#      the endpoint's default behavior.
#
#   2. The Forms/getRecords API does NOT self-scope by default — an
#      unfiltered call returns records for the whole org. Every call
#      through this client MUST pass an explicit search filter tied to
#      the authenticated employee's own verified email (from Zoho
#      Accounts' /oauth/user/info in Phase 2), never a caller-supplied
#      value. This is the one place in this file where getting the
#      filter wrong is a real cross-employee data leak, not just a bug.
# ============================================================

import sys
from datetime import date
from pathlib import Path
from typing import Any, Dict, List, Optional

import httpx
from rich.console import Console

sys.path.append(str(Path(__file__).parent.parent))
from config import ZOHO_PEOPLE_BASE_URL

console = Console()


class ZohoPeopleError(Exception):
    pass


def _headers(access_token: str) -> dict:
    return {"Authorization": f"Zoho-oauthtoken {access_token}"}


# -- Shared connection pool -----------------------------------------
# One client reused across every call in this module instead of opening a
# fresh TCP+TLS connection per request - all calls go to the same host
# (ZOHO_PEOPLE_BASE_URL), so this is a straightforward latency win. Closed
# from api.py's lifespan shutdown handler.
_http_client: Optional[httpx.AsyncClient] = None


def _get_http_client() -> httpx.AsyncClient:
    global _http_client
    if _http_client is None:
        _http_client = httpx.AsyncClient(timeout=10.0)
    return _http_client


async def aclose_http_client() -> None:
    global _http_client
    if _http_client is not None:
        await _http_client.aclose()
        _http_client = None


_MONTH_ABBR = [
    "Jan", "Feb", "Mar", "Apr", "May", "Jun",
    "Jul", "Aug", "Sep", "Oct", "Nov", "Dec",
]


def _zoho_date(d: date) -> str:
    """Zoho People wants dd-MMM-yyyy (e.g. 23-Jul-2026), not ISO 8601.

    Built explicitly rather than via strftime('%b') — that's locale-
    dependent and would silently produce non-English month abbreviations
    on a non-English-locale host.
    """
    return f"{d.day:02d}-{_MONTH_ABBR[d.month - 1]}-{d.year}"


async def get_leave_balance(access_token: str, own_email: str) -> Dict[str, Any]:
    """
    Leave booked/balance for the calling employee's own identity only.

    The bookedAndBalance report does NOT self-scope for Admin-role callers
    (confirmed empirically — an unfiltered call returned all 5 org
    employees). Zoho's docs confirm the report supports an explicit
    `employee` param (JSONArray of erecno(s)) for exactly this filtering,
    so the caller's own erecno is resolved first (via the same self-scoped
    email search used by get_employee_profile/get_reporting_manager) and
    passed explicitly — never trusting the report to self-scope on its own.
    """
    import json as _json

    own_record_data = await search_own_form_record(access_token, "employee", own_email)
    own_record = _extract_single_record(own_record_data)
    own_erecno = own_record["_erecno"]

    today = date.today()
    params = {
        "from": _zoho_date(date(today.year, 1, 1)),
        "to": _zoho_date(today),
        "unit": "Day",
        "employee": _json.dumps([own_erecno]),
    }
    resp = await _get_http_client().get(
        f"{ZOHO_PEOPLE_BASE_URL}/people/api/v2/leavetracker/reports/bookedAndBalance",
        headers=_headers(access_token),
        params=params,
    )
    console.print(f"[cyan][mcp debug] GET {resp.request.url}[/cyan]")
    console.print(f"[cyan][mcp debug] status={resp.status_code} body={resp.text[:500]}[/cyan]")
    if resp.status_code != 200:
        raise ZohoPeopleError(f"Leave balance fetch failed: HTTP {resp.status_code} {resp.text}")

    data = resp.json()
    leavetypes = data.get("leavetypes", {})
    report = data.get("report", {})

    if len(report) > 1:
        # Should never happen for a self-scoped call — surfacing loudly
        # rather than silently returning the first entry, since this would
        # mean the self-scoping assumption in this function's docstring is
        # wrong and needs a real employee-identifier filter added.
        raise ZohoPeopleError(
            f"Expected exactly one employee's data (self-scoped), got {len(report)}. "
            "The leave-balance endpoint may not self-scope the way get_attendance does — "
            "do not trust this response as employee-scoped until this is investigated."
        )

    balances: List[Dict[str, Any]] = []
    for erecno, entry in report.items():
        for leavetype_id, leavetype_meta in leavetypes.items():
            if leavetype_id in entry:
                balances.append({
                    "leave_type": leavetype_meta.get("name", leavetype_id),
                    "balance": entry[leavetype_id].get("balance"),
                    "booked": entry[leavetype_id].get("booked"),
                })

    return {"balances": balances, "raw": data}


async def list_forms(access_token: str) -> Dict[str, Any]:
    """
    Diagnostic only (admin-gated route) — enumerates this org's actual
    Zoho People forms and their link names, so get_employee_profile /
    get_reporting_manager can be built against real field names instead
    of guessed ones.
    """
    resp = await _get_http_client().get(
        f"{ZOHO_PEOPLE_BASE_URL}/people/api/forms",
        headers=_headers(access_token),
    )
    if resp.status_code != 200:
        raise ZohoPeopleError(f"List forms failed: HTTP {resp.status_code} {resp.text}")
    return resp.json()


async def list_form_fields(access_token: str, form_link_name: str) -> Dict[str, Any]:
    """Diagnostic only — field metadata for a form, no employee PII involved."""
    resp = await _get_http_client().get(
        f"{ZOHO_PEOPLE_BASE_URL}/people/api/forms/{form_link_name}/components",
        headers=_headers(access_token),
    )
    if resp.status_code != 200:
        raise ZohoPeopleError(f"List fields failed: HTTP {resp.status_code} {resp.text}")
    return resp.json()


async def search_own_form_record(
    access_token: str,
    form_link_name: str,
    own_email: str,
    email_field: str = "EmailID",
) -> Dict[str, Any]:
    """
    Fetch exactly one employee's record from a Forms-API view, filtered to
    `own_email`. `own_email` MUST be the authenticated employee's own
    verified email from the session — never a value supplied by the
    request/caller. See module docstring point 2 for why.
    """
    import json as _json

    search_params = _json.dumps({
        "searchField": email_field,
        "searchOperator": "Is",
        "searchText": own_email,
    })
    resp = await _get_http_client().get(
        f"{ZOHO_PEOPLE_BASE_URL}/people/api/forms/{form_link_name}/getRecords",
        headers=_headers(access_token),
        params={"searchParams": search_params},
    )
    if resp.status_code != 200:
        raise ZohoPeopleError(f"Record search failed: HTTP {resp.status_code} {resp.text}")
    return resp.json()


def _extract_single_record(data: Dict[str, Any]) -> Dict[str, Any]:
    """
    Unwrap the Forms getRecords response shape:
      {"response": {"result": [ {"<erecno>": [ {..fields..} ] } ], "status": 0}}

    Zoho returns HTTP 200 even on a logical error (e.g. bad field name), with
    "status": 1 and an "errors" block instead of "result" — so status must be
    checked here, not just the HTTP code (search_own_form_record only checks
    the HTTP code). Anything other than exactly one record back means the
    email-based search filter didn't do its job as a self-scoping filter, and
    the result must not be trusted as belonging to just the caller.
    """
    response = data.get("response", data)
    if response.get("status") != 0:
        raise ZohoPeopleError(f"Record search returned an error: {response}")

    result = response.get("result") or []
    if len(result) != 1:
        raise ZohoPeopleError(
            f"Expected exactly one employee record (self-scoped by email), got {len(result)}."
        )

    erecno_map = result[0]
    if len(erecno_map) != 1:
        raise ZohoPeopleError(f"Expected exactly one record ID in result, got {len(erecno_map)}.")

    (erecno, records), = erecno_map.items()
    if len(records) != 1:
        raise ZohoPeopleError(f"Expected exactly one record for erecno {erecno}, got {len(records)}.")

    record = dict(records[0])
    record["_erecno"] = erecno
    return record


def profile_fields(record: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "employee_id": record.get("EmployeeID") or None,
        "first_name": record.get("FirstName") or None,
        "last_name": record.get("LastName") or None,
        "email": record.get("EmailID") or None,
        "department": record.get("Department") or None,
        "designation": record.get("Designation") or None,
        "employment_status": record.get("Employeestatus") or None,
        "date_of_joining": record.get("Dateofjoining") or None,
        "location": record.get("LocationName") or None,
    }


def manager_fields(record: Dict[str, Any]) -> Dict[str, Any]:
    manager_name = record.get("Reporting_To") or ""
    manager_email = record.get("Reporting_To.MailID") or ""
    if not manager_name and not manager_email:
        return {"has_manager": False, "manager_name": None, "manager_email": None}
    return {"has_manager": True, "manager_name": manager_name, "manager_email": manager_email}


async def get_employee_profile(access_token: str, own_email: str) -> Dict[str, Any]:
    """Own employee-record profile fields, self-scoped by verified session email."""
    data = await search_own_form_record(access_token, "employee", own_email)
    record = _extract_single_record(data)
    return profile_fields(record)


async def get_reporting_manager(access_token: str, own_email: str) -> Dict[str, Any]:
    """Own reporting manager, self-scoped by verified session email."""
    data = await search_own_form_record(access_token, "employee", own_email)
    record = _extract_single_record(data)
    return manager_fields(record)


async def get_leave_balance_by_erecno(access_token: str, erecno: str) -> Dict[str, Any]:
    """
    Same as get_leave_balance, but for callers that already know the
    employee's erecno (internal-login sessions, resolved once at directory
    sync time) - skips the per-call email search.
    """
    import json as _json

    today = date.today()
    params = {
        "from": _zoho_date(date(today.year, 1, 1)),
        "to": _zoho_date(today),
        "unit": "Day",
        "employee": _json.dumps([erecno]),
    }
    resp = await _get_http_client().get(
        f"{ZOHO_PEOPLE_BASE_URL}/people/api/v2/leavetracker/reports/bookedAndBalance",
        headers=_headers(access_token),
        params=params,
    )
    if resp.status_code != 200:
        raise ZohoPeopleError(f"Leave balance fetch failed: HTTP {resp.status_code} {resp.text}")

    data = resp.json()
    leavetypes = data.get("leavetypes", {})
    report = data.get("report", {})

    entry = report.get(erecno, {})
    balances: List[Dict[str, Any]] = []
    for leavetype_id, leavetype_meta in leavetypes.items():
        if leavetype_id in entry:
            balances.append({
                "leave_type": leavetype_meta.get("name", leavetype_id),
                "balance": entry[leavetype_id].get("balance"),
                "booked": entry[leavetype_id].get("booked"),
            })

    return {"balances": balances, "raw": data}


async def get_all_employee_records(access_token: str) -> List[Dict[str, Any]]:
    """
    Every employee's record, unfiltered - admin-token callers ONLY.

    This is deliberately the one place in this file that calls getRecords
    without an email search filter - see the module docstring's point 2 on
    why that's normally a cross-employee data leak. It's safe here only
    because the caller (auth/directory.py) uses the org-wide admin
    connection, never a per-employee token, and the result is used purely
    to build the internal employee directory, not returned to any user
    directly.
    """
    resp = await _get_http_client().get(
        f"{ZOHO_PEOPLE_BASE_URL}/people/api/forms/employee/getRecords",
        headers=_headers(access_token),
    )
    if resp.status_code != 200:
        raise ZohoPeopleError(f"Directory fetch failed: HTTP {resp.status_code} {resp.text}")

    data = resp.json()
    response = data.get("response", data)
    if response.get("status") != 0:
        raise ZohoPeopleError(f"Directory fetch returned an error: {response}")

    records: List[Dict[str, Any]] = []
    for erecno_map in response.get("result") or []:
        for erecno, entries in erecno_map.items():
            if not entries:
                continue
            record = dict(entries[0])
            record["_erecno"] = erecno
            records.append(record)
    return records


async def get_org_leave_summary(access_token: str) -> Dict[str, Any]:
    """
    Every employee's leave booked/balance, unfiltered - admin-token
    callers ONLY (same rationale as get_all_employee_records). Powers the
    admin/HR "who's on leave" style questions.
    """
    today = date.today()
    params = {
        "from": _zoho_date(date(today.year, 1, 1)),
        "to": _zoho_date(today),
        "unit": "Day",
    }
    resp = await _get_http_client().get(
        f"{ZOHO_PEOPLE_BASE_URL}/people/api/v2/leavetracker/reports/bookedAndBalance",
        headers=_headers(access_token),
        params=params,
    )
    if resp.status_code != 200:
        raise ZohoPeopleError(f"Org leave summary fetch failed: HTTP {resp.status_code} {resp.text}")

    data = resp.json()
    leavetypes = data.get("leavetypes", {})
    report = data.get("report", {})

    by_erecno: Dict[str, List[Dict[str, Any]]] = {}
    for erecno, entry in report.items():
        balances = []
        for leavetype_id, leavetype_meta in leavetypes.items():
            if leavetype_id in entry:
                balances.append({
                    "leave_type": leavetype_meta.get("name", leavetype_id),
                    "balance": entry[leavetype_id].get("balance"),
                    "booked": entry[leavetype_id].get("booked"),
                })
        by_erecno[erecno] = balances

    return {"by_erecno": by_erecno}
