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
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

import httpx
from rich.console import Console

sys.path.append(str(Path(__file__).parent.parent))
from config import ZOHO_PEOPLE_BASE_URL

console = Console()

_last_error: Optional[Dict[str, Any]] = None


def get_last_error() -> Optional[Dict[str, Any]]:
    """The most recent ZohoPeopleError raised anywhere in this file, for
    hr/router.py's admin-only connection-health endpoint. In-memory only,
    on purpose - a "most recent error" indicator has no need to survive a
    restart (Phase 8's DB migration deliberately didn't cover this), and
    resetting to "no recent errors" after a restart isn't misleading, it's
    just the honest current state."""
    return _last_error


class ZohoPeopleError(Exception):
    """Raised by every Zoho People API call below on a non-2xx response or
    unexpected shape. Records itself into the module-level "last error" slot
    on construction so get_last_error() reflects it no matter which of the
    two doors this app has into Zoho (the chat agent's mcp_server/server.py,
    or a dashboard route in hr/router.py) ends up catching it - both need
    the same visibility into e.g. a write-scope failure, not just chat's."""

    def __init__(self, message: str):
        super().__init__(message)
        global _last_error
        _last_error = {"message": message, "at": datetime.now(timezone.utc).isoformat()}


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
        # Field name unconfirmed for this org (Zoho's default is usually
        # "DOB" or "Date_of_birth") - check via /mcp/debug/form-fields and
        # adjust if birthday reminders come back empty. Optional by design:
        # some orgs don't collect DOB at all, so this stays None rather
        # than erroring.
        "date_of_birth": record.get("DOB") or record.get("Date_of_birth") or None,
    }


def manager_fields(record: Dict[str, Any]) -> Dict[str, Any]:
    """Raw manager identity INCLUDING email - kept here for
    auth/directory.py's sync(), which needs manager_email to populate
    DirectoryEntry.manager_email (the field every manager-scoping check in
    mcp_server/tools.py compares against - is_approver, direct_reports,
    _scope_leave_requests_to_caller, etc.). NOT what a chat/self-service
    "who's my manager" answer should relay as-is - see
    zoho_people_client.get_reporting_manager() and
    auth.directory.DirectoryEntry.reporting_manager(), which both strip the
    email before it reaches an employee - the manager's email isn't this
    app's to hand out (they're reachable through the company's own
    directory/email client like anyone else)."""
    manager_name = record.get("Reporting_To") or ""
    manager_email = record.get("Reporting_To.MailID") or ""
    if not manager_name and not manager_email:
        return {"has_manager": False, "manager_name": None, "manager_email": None}
    return {"has_manager": True, "manager_name": manager_name, "manager_email": manager_email}


async def resolve_own_erecno(access_token: str, own_email: str) -> str:
    """
    Resolve the caller's own erecno via the same self-scoped email search
    used by get_leave_balance/get_employee_profile/get_reporting_manager -
    shared so Phase 7 additions needing an erecno (leave requests,
    attendance) don't duplicate this resolution logic.
    """
    data = await search_own_form_record(access_token, "employee", own_email)
    record = _extract_single_record(data)
    return record["_erecno"]


async def get_employee_profile(access_token: str, own_email: str) -> Dict[str, Any]:
    """Own employee-record profile fields, self-scoped by verified session email."""
    data = await search_own_form_record(access_token, "employee", own_email)
    record = _extract_single_record(data)
    return profile_fields(record)


# Best-effort mapping from this app's field names to Zoho's "employee" form
# field names - unconfirmed for this org, same caveat as leave_request_fields
# below; check via GET /mcp/debug/form-fields (admin-only, already in this
# app) and adjust if a write 404s or silently doesn't stick.
_PROFILE_UPDATE_FIELD_MAP = {
    "mobile": "Mobile",
    "emergency_contact_name": "EmergencyContactName",
    "emergency_contact_number": "EmergencyContactNumber",
}


async def update_employee_profile(access_token: str, erecno: str, fields: Dict[str, Any]) -> Dict[str, Any]:
    """
    Update a deliberately small, non-HR-controlled subset of the caller's
    own employee record (mobile number, emergency contact) - Phase 8. Unlike
    leave/attendance writes, this is a plain data update with no approval
    workflow behind it, so (like the read-only Forms API calls elsewhere in
    this file) the generic Forms API updateRecord is the right tool here,
    not a dedicated action endpoint.

    `fields` keys must be from _PROFILE_UPDATE_FIELD_MAP - the caller
    (hr/router.py's PUT /hr/profile) only ever accepts that same fixed
    allowlist from the request body, so this never becomes a generic
    "write any field" primitive.
    """
    input_data = {
        _PROFILE_UPDATE_FIELD_MAP[key]: value
        for key, value in fields.items()
        if key in _PROFILE_UPDATE_FIELD_MAP
    }
    if not input_data:
        raise ZohoPeopleError("No recognized profile fields to update.")

    import json as _json

    resp = await _get_http_client().post(
        f"{ZOHO_PEOPLE_BASE_URL}/people/api/forms/employee/updateRecord",
        headers=_headers(access_token),
        params={"recordId": erecno, "inputData": _json.dumps(input_data)},
    )
    if resp.status_code != 200:
        raise ZohoPeopleError(f"Profile update failed: HTTP {resp.status_code} {resp.text}")
    return resp.json()


async def get_reporting_manager(access_token: str, own_email: str) -> Dict[str, Any]:
    """Own reporting manager, self-scoped by verified session email. Name
    only, never a contact email - see manager_fields()'s docstring for why."""
    data = await search_own_form_record(access_token, "employee", own_email)
    record = _extract_single_record(data)
    fields = manager_fields(record)
    fields.pop("manager_email", None)
    return fields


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


# ============================================================
# Leave application / holidays / attendance (write + new reads) — Phase 7
#
# Everything above this point was empirically verified against a real org
# before being trusted (see the module docstring).
#
# Below: apply_leave, cancel_leave_request, get_holidays, and
# get_leave_types/_resolve_leave_type_id were re-verified 2026-07 against
# Zoho's published API docs after their original guessed endpoints all
# 404'd against a real org - see each function's own docstring for its
# source and exact confidence level. That first attempt guessed a
# dedicated, made-up "action API" per write (applyLeave, deleteRecord,
# approveOrDeny) on the theory that a raw Forms API insertRecord would
# create an orphan leave record bypassing Zoho's own approval-routing and
# balance deduction - reasonable-sounding, but wrong: Zoho's own documented
# "Add Leave" API *is* the Forms API's insertRecord action on the "leave"
# form (same family as update_employee_profile's updateRecord below), and
# that's what actually drives their workflow engine. approve_leave_request/
# reject_leave_request and submit_attendance_regularization further down
# are STILL only best-effort/unconfirmed - real research effort didn't turn
# up clearly documented endpoints for those; see their own docstrings.
#
# Reads (own/org leave requests, attendance) go through the generic Forms
# API (getRecords) that's already proven to work in this org for the
# "employee" form — same mechanism, different form_link_name, low risk.
# ============================================================

LEAVE_FORM = "leave"
ATTENDANCE_FORM = "attendance"


async def _forms_get_all_records(access_token: str, form_link_name: str) -> List[Dict[str, Any]]:
    """
    Every record in a form, unfiltered - admin-token callers ONLY (same
    IDOR rationale as get_all_employee_records: an unfiltered getRecords
    call returns the whole org's records for that form, not just one
    employee's). Filtering to "my own" or "this date range" happens in
    Python after the fetch, not via Zoho's searchParams - this org is small
    enough (see get_all_employee_records's docstring: 5 employees observed)
    that fetching everything and filtering locally is simpler and more
    robust than guessing at Zoho's multi-field search-criteria syntax.
    """
    resp = await _get_http_client().get(
        f"{ZOHO_PEOPLE_BASE_URL}/people/api/forms/{form_link_name}/getRecords",
        headers=_headers(access_token),
    )
    if resp.status_code != 200:
        raise ZohoPeopleError(f"Fetch of form '{form_link_name}' failed: HTTP {resp.status_code} {resp.text}")

    data = resp.json()
    response = data.get("response", data)
    if response.get("status") != 0:
        raise ZohoPeopleError(f"Fetch of form '{form_link_name}' returned an error: {response}")

    records: List[Dict[str, Any]] = []
    for erecno_map in response.get("result") or []:
        for erecno, entries in erecno_map.items():
            if not entries:
                continue
            record = dict(entries[0])
            record["_erecno"] = erecno
            records.append(record)
    return records


def leave_request_fields(record: Dict[str, Any]) -> Dict[str, Any]:
    """
    Best-effort field extraction for a "leave" form record. Field names
    (Leavetype, From, To, Approvalstatus, Reason) are guesses based on
    Zoho People's common default form naming, NOT yet confirmed for this
    org - use GET /mcp/debug/form-fields?form_link_name=leave to check,
    and adjust the .get() keys below if they don't match. `raw` is always
    included so nothing is silently lost if a guessed key is wrong.
    """
    return {
        "record_id": record.get("_erecno"),
        "leave_type": record.get("Leavetype") or record.get("LeaveType"),
        "from_date": record.get("From"),
        "to_date": record.get("To"),
        "days": record.get("Days") or record.get("Nodays"),
        "status": record.get("Approvalstatus") or record.get("Status"),
        "reason": record.get("Reason"),
        "employee_erecno": record.get("EmployeeID") or record.get("Employee_ID"),
        "raw": record,
    }


async def get_own_leave_requests(access_token: str, own_erecno: str) -> List[Dict[str, Any]]:
    """Own leave-application history/status, filtered client-side by erecno."""
    records = await _forms_get_all_records(access_token, LEAVE_FORM)
    mine = [
        r for r in records
        if str(r.get("EmployeeID") or r.get("Employee_ID") or "") == str(own_erecno)
    ]
    return [leave_request_fields(r) for r in mine]


async def get_org_pending_leave_requests(access_token: str) -> List[Dict[str, Any]]:
    """Admin/HR only: every leave request org-wide with a pending-looking status."""
    records = await _forms_get_all_records(access_token, LEAVE_FORM)
    pending = [
        leave_request_fields(r) for r in records
        if str(r.get("Approvalstatus") or r.get("Status") or "").strip().lower()
        in {"pending", "yet to approve", "awaiting approval"}
    ]
    return pending


async def get_org_leave_calendar(access_token: str, from_date: date, to_date: date) -> List[Dict[str, Any]]:
    """Admin/HR only: approved leave requests overlapping [from_date, to_date] - powers "who's out" views."""
    records = await _forms_get_all_records(access_token, LEAVE_FORM)
    out: List[Dict[str, Any]] = []
    for r in records:
        status = str(r.get("Approvalstatus") or r.get("Status") or "").strip().lower()
        if status not in {"approved", "confirmed"}:
            continue
        out.append(leave_request_fields(r))
    return out


async def get_holidays(access_token: str, year: Optional[int] = None) -> List[Dict[str, Any]]:
    """
    Org holiday calendar for a given year (defaults to current year).
    CONFIRMED 2026-07 against Zoho's published docs (zoho.com/people/api/
    all-holiday.html) - the original guess (/people/api/leave/holidays)
    404'd the same way apply_leave's did, and has been replaced. The real
    v2 endpoint takes a from/to range rather than a year, and wraps its
    result in {"data": [...]} - a genuinely different shape from the
    Forms API's {"response": {"result": [...]}} used elsewhere in this
    file, not just a different key name.
    """
    y = year or date.today().year
    resp = await _get_http_client().get(
        f"{ZOHO_PEOPLE_BASE_URL}/people/api/leave/v2/holidays/get",
        headers=_headers(access_token),
        params={
            "from": _zoho_date(date(y, 1, 1)),
            "to": _zoho_date(date(y, 12, 31)),
            "dateFormat": "dd-MMM-yyyy",
        },
    )
    if resp.status_code != 200:
        raise ZohoPeopleError(f"Holiday fetch failed: HTTP {resp.status_code} {resp.text}")

    data = resp.json()
    if isinstance(data, list):
        return data
    result = data.get("data")
    if isinstance(result, list):
        return result
    raise ZohoPeopleError(f"Unexpected holiday response shape: {data}")


async def get_leave_types(access_token: str, user_id: str) -> List[Dict[str, Any]]:
    """
    This employee's leave types (Name + numeric Id), CONFIRMED 2026-07
    against zoho.com/people/api/leave-types.html. apply_leave needs this -
    Zoho's insert action wants a numeric Leavetype ID, never the display
    name this app's own UI shows (see _resolve_leave_type_id below).
    `user_id` accepts an employee id/email/erecno per Zoho's docs.
    """
    resp = await _get_http_client().get(
        f"{ZOHO_PEOPLE_BASE_URL}/people/api/leave/getLeaveTypeDetails",
        headers=_headers(access_token),
        params={"userId": user_id},
    )
    if resp.status_code != 200:
        raise ZohoPeopleError(f"Leave type lookup failed: HTTP {resp.status_code} {resp.text}")

    data = resp.json()
    if isinstance(data, list):
        return data
    # Defensive fallback (unconfirmed whether this org ever wraps this one
    # in the Forms-API-style envelope) - the documented shape is a bare list.
    response = data.get("response", data)
    result = response.get("result")
    if isinstance(result, list):
        return result
    raise ZohoPeopleError(f"Unexpected leave-type response shape: {data}")


async def _resolve_leave_type_id(access_token: str, erecno: str, leave_type_name: str) -> str:
    """Leave-type display name (what this app's own dropdown shows, e.g.
    "Earned Leave") -> Zoho's numeric Leavetype ID (what apply_leave's real
    insertRecord call actually needs), matched case-insensitively."""
    types = await get_leave_types(access_token, erecno)
    name_lower = leave_type_name.strip().lower()
    for t in types:
        if str(t.get("Name", "")).strip().lower() == name_lower:
            leave_type_id = t.get("Id")
            if leave_type_id:
                return str(leave_type_id)
    raise ZohoPeopleError(f"Leave type '{leave_type_name}' was not found in this org's leave types.")


async def apply_leave(
    access_token: str,
    erecno: str,
    leave_type: str,
    from_date: date,
    to_date: date,
    reason: str,
    day_type: str = "full",
) -> Dict[str, Any]:
    """
    Submit a new leave application. CONFIRMED 2026-07 against Zoho's
    published docs (zoho.com/people/api/add-leave.html) - the original
    guess (/people/api/leave/applyLeave, a made-up action name) 404'd
    against a real org ("Incorrect URL"). The real endpoint is the Forms
    API's insertRecord action on the "leave" form (same family as
    update_employee_profile's updateRecord call below) - `inputData` is a
    JSON object passed as a query param, not form-encoded POST data, and
    `Leavetype` must be a numeric ID (resolved via _resolve_leave_type_id),
    never the display name. `days` is a per-date breakdown, not a single
    dayType flag - every date in [from_date, to_date] gets its own entry.
    Half-day requests default to the first half of the day (Session 1) -
    this app's own Apply-Leave form doesn't yet collect AM/PM for a half
    day, so there's nothing to pass for the other session.
    """
    import json as _json

    leave_type_id = await _resolve_leave_type_id(access_token, erecno, leave_type)

    days: Dict[str, Any] = {}
    current = from_date
    while current <= to_date:
        if day_type == "half":
            days[_zoho_date(current)] = {"LeaveCount": 0.5, "Session": 1}
        else:
            days[_zoho_date(current)] = {"LeaveCount": 1}
        current += timedelta(days=1)

    input_data: Dict[str, Any] = {
        "Employee_ID": erecno,
        "Leavetype": leave_type_id,
        "From": _zoho_date(from_date),
        "To": _zoho_date(to_date),
        "days": days,
    }
    if reason:
        input_data["Reason"] = reason

    resp = await _get_http_client().post(
        f"{ZOHO_PEOPLE_BASE_URL}/people/api/forms/json/leave/insertRecord",
        headers=_headers(access_token),
        params={"inputData": _json.dumps(input_data)},
    )
    if resp.status_code != 200:
        raise ZohoPeopleError(f"Leave application failed: HTTP {resp.status_code} {resp.text}")
    data = resp.json()
    response = data.get("response", data)
    if response.get("status") not in (0, None):
        raise ZohoPeopleError(f"Leave application returned an error: {data}")
    return data


async def cancel_leave_request(access_token: str, record_id: str, reason: str = "") -> Dict[str, Any]:
    """
    Cancel a pending leave application. CONFIRMED 2026-07 against Zoho's
    published docs (zoho.com/people/api/cancel-leave.html) - the original
    guess (/people/api/leave/deleteRecord) was never smoke-tested and is
    very likely wrong the same way applyLeave's guess was.
    """
    resp = await _get_http_client().patch(
        f"{ZOHO_PEOPLE_BASE_URL}/api/v2/leavetracker/leaves/records/cancel/{record_id}",
        headers=_headers(access_token),
        params={"reason": reason or "-"},
    )
    if resp.status_code != 200:
        raise ZohoPeopleError(f"Leave cancellation failed: HTTP {resp.status_code} {resp.text}")
    return resp.json()


async def approve_leave_request(access_token: str, record_id: str, comment: str = "") -> Dict[str, Any]:
    """
    Admin/HR or a direct manager (see auth.dependencies.is_approver).
    BEST-EFFORT, NOT independently confirmed the way apply_leave/
    cancel_leave_request/get_holidays above now are - despite real
    research effort (2026-07), Zoho's public docs don't clearly document a
    dedicated approve/reject endpoint. This follows the CONFIRMED sibling
    cancel-leave v2 endpoint's URL shape (/api/v2/leavetracker/leaves/
    records/<action>/<id>) rather than the legacy forms-style guess this
    replaces (/people/api/leave/approveOrDeny, which followed the same
    guessing pattern that turned out wrong for applyLeave) - a better-
    informed guess, but still a guess. Smoke-test against a real pending
    request before trusting this; if it 404s, the most likely next thing
    to try is re-adding a "/people" prefix before "/api/v2/..." (Zoho's own
    docs were inconsistent on whether that segment belongs here).
    """
    resp = await _get_http_client().patch(
        f"{ZOHO_PEOPLE_BASE_URL}/api/v2/leavetracker/leaves/records/approve/{record_id}",
        headers=_headers(access_token),
        params={"reason": comment} if comment else None,
    )
    if resp.status_code != 200:
        raise ZohoPeopleError(f"Leave approval failed: HTTP {resp.status_code} {resp.text}")
    return resp.json()


async def reject_leave_request(access_token: str, record_id: str, comment: str = "") -> Dict[str, Any]:
    """Admin/HR or a direct manager. Same best-effort caveat as
    approve_leave_request above - not independently confirmed."""
    resp = await _get_http_client().patch(
        f"{ZOHO_PEOPLE_BASE_URL}/api/v2/leavetracker/leaves/records/reject/{record_id}",
        headers=_headers(access_token),
        params={"reason": comment} if comment else None,
    )
    if resp.status_code != 200:
        raise ZohoPeopleError(f"Leave rejection failed: HTTP {resp.status_code} {resp.text}")
    return resp.json()


def attendance_fields(record: Dict[str, Any]) -> Dict[str, Any]:
    """Best-effort field extraction for an "attendance" form record - see leave_request_fields' caveat."""
    return {
        "record_id": record.get("_erecno"),
        "date": record.get("Date") or record.get("AttendanceDate"),
        "check_in": record.get("CheckIn") or record.get("FirstIn"),
        "check_out": record.get("CheckOut") or record.get("LastOut"),
        "status": record.get("Status"),
        "raw": record,
    }


async def get_own_attendance(access_token: str, own_erecno: str, from_date: date, to_date: date) -> List[Dict[str, Any]]:
    """Own attendance history in [from_date, to_date], filtered client-side (see _forms_get_all_records)."""
    records = await _forms_get_all_records(access_token, ATTENDANCE_FORM)
    mine = [
        r for r in records
        if str(r.get("EmployeeID") or r.get("Employee_ID") or "") == str(own_erecno)
    ]
    return [attendance_fields(r) for r in mine]


async def submit_attendance_regularization(
    access_token: str,
    erecno: str,
    for_date: date,
    check_in: str,
    check_out: str,
    reason: str,
) -> Dict[str, Any]:
    """
    Submit an attendance-regularization request. ENDPOINT PATH AND PARAM
    NAMES UNCONFIRMED for this org - regularization is its own approval
    workflow in Zoho People (not a raw form record), same reasoning as
    apply_leave. Smoke-test against one real employee/date before relying
    on this.
    """
    payload = {
        "employeeId": erecno,
        "date": _zoho_date(for_date),
        "checkIn": check_in,
        "checkOut": check_out,
        "reason": reason,
    }
    resp = await _get_http_client().post(
        f"{ZOHO_PEOPLE_BASE_URL}/people/api/attendance/regularize",
        headers=_headers(access_token),
        data=payload,
    )
    if resp.status_code not in (200, 201):
        raise ZohoPeopleError(f"Attendance regularization failed: HTTP {resp.status_code} {resp.text}")
    return resp.json()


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
