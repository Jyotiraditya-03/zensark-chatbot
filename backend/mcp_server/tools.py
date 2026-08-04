# ============================================================
# mcp_server/tools.py - Tool registry
#
# Same shape a real MCP tool definition would have (name, description,
# JSON-schema-style input_schema, async handler) so this can be wrapped
# with the real MCP SDK later without touching the handlers themselves —
# see ADD §13 for why v1 stays SDK-free but protocol-shaped.
#
# Every handler takes an access_token, the CALLER'S OWN session, and the
# arguments the LLM agent extracted for this call (empty/ignored for the
# read-only tools) — the IDOR-prevention mechanism (ADD §5) is that WHO the
# handler acts on is always resolved from the session, never from `args`;
# the agent can only ever supply WHAT to do (dates, a leave type, an
# employee name to match against a list this session is already allowed to
# see), never WHOSE data to fetch or act on. Since Phase 6, "identity" can
# mean two different things depending on user.auth_method - handlers branch
# on that, but still only ever resolve *this* session's own data (or, for
# admin/approver-gated tools, an org-wide or own-team report).
#
# `required_role` on ToolSpec is enforced by mcp_server/server.py's
# call_tool BEFORE a handler ever runs - "admin" is a plain equality check
# against the session's role; "approver" is the one dynamic check (admin OR
# a manager with reports of their own - see auth.dependencies.is_approver).
# ============================================================

import re
import sys
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path
from typing import Any, Awaitable, Callable, Dict, List, Optional

from dateutil import parser as _dateutil_parser

# A year-first numeric date (2026-8-1, 2026/08/01) is unambiguous in field
# ORDER even when not zero-padded - matched and parsed positionally before
# ever reaching dateutil's dayfirst-based guessing below. Without this,
# "2026-8-1" (meant 1 Aug) silently misparses as 8 Jan: date.fromisoformat
# rejects it for lacking zero-padding, and dayfirst=True then applies
# day-before-month logic to the "8"/"1" pair too, not just to genuinely
# ambiguous (non-year-first) inputs - confirmed by reproducing it directly.
_LOOSE_ISO_DATE_RE = re.compile(r"^(\d{4})[-/](\d{1,2})[-/](\d{1,2})$")

sys.path.append(str(Path(__file__).parent.parent))
from auth.dependencies import CurrentUser
from auth.directory import employee_directory
from hr import audit
from hr.leave_policy import compute_next_accrual, leave_policy_store

from . import zoho_people_client as zp


def _parse_date_lenient(date_str: str) -> date:
    """Strict ISO first (the common, correctly-formatted case - the tool
    schemas ask the agent for exactly this). Then a year-first numeric
    fallback (see _LOOSE_ISO_DATE_RE) for the same shape without zero-
    padding. Only after both of those fails does this fall back to
    dateutil's fully general lenient parser, for anything else the model
    sends anyway despite instructions (ordinals like "2nd August 2026",
    spelled-out months, etc.) - defense in depth, since a prompt rule alone
    can't guarantee perfect formatting from every model response.
    dayfirst=True on that final fallback matches this codebase's existing
    dd-MMM-yyyy convention (zoho_people_client._zoho_date) for the same
    reason: an Indian org, day-before-month - but only once the input's
    genuinely ambiguous, never for a year-first numeric date, where the
    field order was never in question. Raises ValueError either way if
    truly unparseable (dateutil.parser.ParserError is itself a ValueError
    subclass), same contract as the plain date.fromisoformat call this
    replaces."""
    date_str = date_str.strip()
    try:
        return date.fromisoformat(date_str)
    except ValueError:
        pass

    loose_iso = _LOOSE_ISO_DATE_RE.match(date_str)
    if loose_iso:
        year, month, day = (int(part) for part in loose_iso.groups())
        try:
            return date(year, month, day)
        except ValueError:
            pass  # not a real calendar date either - fall through to the error below

    return _dateutil_parser.parse(date_str, dayfirst=True).date()


# Same reasoning as _LOOSE_ISO_DATE_RE above, applied to time-of-day: the
# regularize-attendance schema asks for strict 24-hour HH:MM, but a model
# sometimes sends the employee's own phrasing instead ("9am", "5:30 PM").
# Unlike dates, there's no dateutil fallback here - dateutil.parser.parse
# treats a bare "9" or "930" as a *date* (day-of-month), silently defaulting
# the time-of-day fields rather than raising, which would reproduce the
# exact silent-misparse failure mode _parse_date_lenient exists to avoid.
# Only two unambiguous shapes are accepted - already-strict HH[:MM[:SS]], or
# an explicit 12-hour value with an am/pm marker - anything else is rejected
# rather than guessed, same "ask, don't guess" rule as the rest of this file.
_STRICT_HHMM_RE = re.compile(r"^([01]?\d|2[0-3]):([0-5]\d)(?::[0-5]\d)?$")
_MERIDIEM_TIME_RE = re.compile(r"^(1[0-2]|0?[1-9])(?:[:.]([0-5]\d))?\s*([ap])\.?m\.?$", re.IGNORECASE)


def _parse_time_lenient(time_str: str) -> str:
    """Normalize a time-of-day string to strict 24-hour HH:MM. Raises
    ValueError for anything ambiguous (see module note above) - callers
    should turn that into a ToolError asking for a clearer example, not
    guess."""
    time_str = time_str.strip()

    strict = _STRICT_HHMM_RE.match(time_str)
    if strict:
        return f"{int(strict.group(1)):02d}:{strict.group(2)}"

    meridiem = _MERIDIEM_TIME_RE.match(time_str)
    if meridiem:
        hour = int(meridiem.group(1))
        minute = meridiem.group(2) or "00"
        is_pm = meridiem.group(3).lower() == "p"
        if is_pm and hour != 12:
            hour += 12
        elif not is_pm and hour == 12:
            hour = 0
        return f"{hour:02d}:{minute}"

    raise ValueError(f"Unrecognized time format: {time_str!r}")


@dataclass
class ToolSpec:
    name: str
    description: str
    input_schema: Dict[str, Any]
    # (access_token, user, args) -> result. `args` is the agent-extracted,
    # JSON-schema-validated-by-the-LLM call arguments (None/{} for tools
    # with an empty input_schema).
    handler: Callable[[str, CurrentUser, Optional[Dict[str, Any]]], Awaitable[Dict[str, Any]]]
    required_role: Optional[str] = None


class ToolError(Exception):
    pass


async def _resolve_own_erecno(access_token: str, user: CurrentUser) -> str:
    """Shared by every handler below that needs an erecno - internal-login
    sessions already have one cached (no Zoho call needed); Zoho-OAuth
    sessions resolve it live via the same self-scoped email search
    get_leave_balance/get_employee_profile already use."""
    if user.auth_method == "internal":
        entry = employee_directory.lookup(user.email)
        if entry is None:
            raise ToolError("Your account isn't in the synced employee directory yet.")
        return entry.erecno
    return await zp.resolve_own_erecno(access_token, user.email)


def _attach_accrual_projection(balances: list) -> list:
    """Joins Zoho's live balance/booked figures with the admin-configured
    accrual policy (hr/leave_policy.py) by leave-type name - this is what
    answers "how many sick leaves do I get" (entitlement) and "how long
    until my next EL" (accrual). A leave type with no configured policy
    still returns its live balance, just without the extra projection."""
    policies = leave_policy_store.get_all()
    for b in balances:
        policy = policies.get(str(b.get("leave_type", "")).strip().lower())
        if policy is not None:
            b["entitlement"] = policy.annual_entitlement
            b["accrual"] = compute_next_accrual(policy)
        else:
            b["entitlement"] = None
            b["accrual"] = None
    return balances


async def _get_leave_balance(access_token: str, user: CurrentUser, args: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    if user.auth_method == "internal":
        entry = employee_directory.lookup(user.email)
        if entry is None:
            raise ToolError("Your account isn't in the synced employee directory yet.")
        result = await zp.get_leave_balance_by_erecno(access_token, entry.erecno)
    else:
        result = await zp.get_leave_balance(access_token, user.email)
    return {"balances": _attach_accrual_projection(result["balances"])}


async def _get_holiday_calendar(access_token: str, user: CurrentUser, args: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    holidays = await zp.get_holidays(access_token)
    return {"holidays": holidays}


async def _get_my_leave_requests(access_token: str, user: CurrentUser, args: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    erecno = await _resolve_own_erecno(access_token, user)
    requests = await zp.get_own_leave_requests(access_token, erecno)
    return {"requests": requests}


async def _get_my_attendance(access_token: str, user: CurrentUser, args: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    erecno = await _resolve_own_erecno(access_token, user)
    today = date.today()
    records = await zp.get_own_attendance(access_token, erecno, today - timedelta(days=30), today)
    return {"attendance": records}


def _attach_employee_names(records: list) -> list:
    by_erecno = {e.erecno: e for e in employee_directory.all_entries().values()}
    for r in records:
        entry = by_erecno.get(str(r.get("employee_erecno")))
        r["employee_name"] = f"{entry.first_name or ''} {entry.last_name or ''}".strip() if entry else None
    return records


def _scope_leave_requests_to_caller(requests: List[Dict[str, Any]], user: CurrentUser) -> List[Dict[str, Any]]:
    """A global admin sees every org-wide request, unchanged. Anyone else
    only reaches this at all via required_role="approver" (admin OR a
    manager with at least one direct report - see auth.dependencies.
    is_approver), so narrow to just the requests belonging to their own
    direct reports, resolved via the synced directory's manager_email
    field - never another manager's reports, and never anyone the caller
    doesn't manage."""
    if user.role == "admin":
        return requests
    by_erecno = {e.erecno: e for e in employee_directory.all_entries().values()}
    caller_email = user.email.strip().lower()
    scoped = []
    for r in requests:
        entry = by_erecno.get(str(r.get("employee_erecno")))
        if entry is not None and (entry.manager_email or "").strip().lower() == caller_email:
            scoped.append(r)
    return scoped


async def _list_pending_leave_requests(access_token: str, user: CurrentUser, args: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """required_role="approver" - a global admin sees every org-wide pending
    request; a direct manager sees only their own reports' pending requests
    (via _scope_leave_requests_to_caller)."""
    requests = _attach_employee_names(await zp.get_org_pending_leave_requests(access_token))
    return {"requests": _scope_leave_requests_to_caller(requests, user)}


async def _authorize_leave_action(access_token: str, record_id: str, user: CurrentUser) -> None:
    """Raises ToolError unless `user` may act on this specific pending leave
    request - always true for a global admin, otherwise only if the
    request's employee's manager_email (synced directory) matches the
    caller. Re-checked server-side on every approve/reject call: the
    dashboard/chat UI only ever shows a manager their own reports' pending
    requests, but a forged record_id (hr/router.py's REST endpoints take it
    as a raw path param) must not be able to bypass that."""
    if user.role == "admin":
        return
    pending = _attach_employee_names(await zp.get_org_pending_leave_requests(access_token))
    scoped_ids = {str(r.get("record_id")) for r in _scope_leave_requests_to_caller(pending, user)}
    if str(record_id) not in scoped_ids:
        raise ToolError("That leave request isn't awaiting your approval.")


async def _authorize_own_leave_cancellation(access_token: str, user: CurrentUser, record_id: str) -> None:
    """Raises ToolError unless `record_id` belongs to the CALLER'S OWN
    leave requests. The chat tool (_cancel_leave_via_chat) never needs this
    check - it only ever resolves record_id from the caller's own
    already-fetched request list, never accepts one directly - but
    hr/router.py's dashboard POST /leave/{record_id}/cancel takes record_id
    as a raw path param from the client, exactly the forged-record_id risk
    _authorize_leave_action's docstring already calls out for approve/
    reject. Checks against every one of the caller's own requests, not just
    pending ones - ownership is the question here, not cancellability;
    Zoho's own API is the authority on whether a given status can still be
    cancelled."""
    erecno = await _resolve_own_erecno(access_token, user)
    own_requests = await zp.get_own_leave_requests(access_token, erecno)
    own_ids = {str(r.get("record_id")) for r in own_requests}
    if str(record_id) not in own_ids:
        raise ToolError("That leave request isn't yours to cancel.")


async def _get_org_leave_calendar(access_token: str, user: CurrentUser, args: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Admin/HR only - who's on approved leave in the next 14 days."""
    today = date.today()
    records = await zp.get_org_leave_calendar(access_token, today, today + timedelta(days=14))
    return {"who_is_out": _attach_employee_names(records)}


async def _get_hr_analytics_summary(access_token: str, user: CurrentUser, args: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Admin/HR only - lightweight org analytics: headcount by department + org-wide leave summary."""
    summary = await zp.get_org_leave_summary(access_token)
    directory = employee_directory.all_entries()
    by_department: Dict[str, int] = {}
    for entry in directory.values():
        dept = entry.department or "Unassigned"
        by_department[dept] = by_department.get(dept, 0) + 1
    return {
        "headcount_total": len(directory),
        "headcount_by_department": by_department,
        "leave_by_erecno": summary["by_erecno"],
    }


async def _get_employee_profile(access_token: str, user: CurrentUser, args: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    if user.auth_method == "internal":
        entry = employee_directory.lookup(user.email)
        if entry is None:
            raise ToolError("Your account isn't in the synced employee directory yet.")
        return entry.profile()
    return await zp.get_employee_profile(access_token, user.email)


async def _get_reporting_manager(access_token: str, user: CurrentUser, args: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    if user.auth_method == "internal":
        entry = employee_directory.lookup(user.email)
        if entry is None:
            raise ToolError("Your account isn't in the synced employee directory yet.")
        return entry.reporting_manager()
    return await zp.get_reporting_manager(access_token, user.email)


async def _get_org_leave_summary(access_token: str, user: CurrentUser, args: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """required_role="approver" - a global admin sees every org-wide
    employee's balances; a direct manager sees only their own reports'
    (filtered by the synced directory's manager_email, same pattern as
    _scope_leave_requests_to_caller). Previously this was admin-only and
    unfiltered even for admins asking about "my team" - a real HR chatbot
    must never let an org-wide dump get relabeled as someone's personal
    team, so scoping this properly (rather than just telling the model not
    to mislabel it) is the actual fix."""
    summary = await zp.get_org_leave_summary(access_token)
    directory = employee_directory.all_entries()
    by_erecno = {entry.erecno: entry for entry in directory.values()}

    caller_email = user.email.strip().lower()
    rows = []
    for erecno, balances in summary["by_erecno"].items():
        entry = by_erecno.get(erecno)
        if user.role != "admin":
            if entry is None or (entry.manager_email or "").strip().lower() != caller_email:
                continue
        name = f"{entry.first_name or ''} {entry.last_name or ''}".strip() if entry else erecno
        rows.append({"name": name or erecno, "balances": balances})
    return {"employees": rows}


async def _list_team_roster(access_token: str, user: CurrentUser, args: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Admin/HR only - full roster from the cached directory, no live Zoho
    call. No email addresses - this is the chat-facing roster tool (see
    hr/router.py's /directory for the separate, dashboard-only company
    directory page, which does show emails as an intentional, browsable HR
    feature). A colleague's contact email isn't something the chat agent
    should be able to relay in a reply; find them in the dashboard's
    Directory page or the company's own directory/email client instead."""
    entries = employee_directory.all_entries().values()
    roster = [
        {
            "name": f"{e.first_name or ''} {e.last_name or ''}".strip() or e.email,
            "department": e.department,
            "designation": e.designation,
        }
        for e in entries
    ]
    return {"roster": roster}


def _request_matches_date_hint(request: Dict[str, Any], hint_date: date) -> bool:
    """Shared by _match_pending_requests and _cancel_leave_via_chat - Zoho's
    own from_date/to_date are dd-MMM-yyyy, but a date hint may arrive in any
    format _parse_date_lenient accepts, so this always compares parsed
    dates, never raw strings (see _parse_date_lenient's module note on why a
    raw string compare silently never matches)."""
    for key in ("from_date", "to_date"):
        try:
            if _parse_date_lenient(str(request.get(key) or "")) == hint_date:
                return True
        except ValueError:
            continue
    return False


def _match_pending_requests(
    employee_name: str, leave_type_hint: str, pending: List[Dict[str, Any]], date_hint: str = "",
) -> List[Dict[str, Any]]:
    """Matches the agent's already-extracted employee_name (and optional
    leave_type/date hints) against the pending list. The LLM did the entity
    extraction from free text (real NLU); this only does the structured
    matching against data this session is authorized to see - and still
    never guesses: if more than one request matches and neither hint narrows
    it to exactly one, the caller gets "ambiguous" back instead of an action
    being taken."""
    name_lower = employee_name.strip().lower()
    name_tokens = [t for t in name_lower.split() if len(t) > 2] or [name_lower]
    by_name = [
        r for r in pending
        if any(tok in (r.get("employee_name") or "").strip().lower() for tok in name_tokens)
    ]
    if len(by_name) <= 1:
        return by_name
    if leave_type_hint:
        narrowed = [r for r in by_name if leave_type_hint.strip().lower() in (r.get("leave_type") or "").strip().lower()]
        if len(narrowed) == 1:
            return narrowed
    if date_hint:
        try:
            hint_date = _parse_date_lenient(date_hint)
        except ValueError:
            hint_date = None
        if hint_date is not None:
            narrowed = [r for r in by_name if _request_matches_date_hint(r, hint_date)]
            if len(narrowed) == 1:
                return narrowed
    return by_name


async def _approve_leave_via_chat(access_token: str, user: CurrentUser, args: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """required_role="approver" - a global admin can name anyone's pending
    request; a direct manager's name is only ever matched against their own
    reports' requests (_scope_leave_requests_to_caller, applied before
    matching), so naming someone who isn't their report always resolves to
    "no_match", never a cross-team action. Audit-logged (hr/audit.py) same
    as the dashboard's approve button."""
    args = args or {}
    employee_name = str(args.get("employee_name") or "").strip()
    leave_type_hint = str(args.get("leave_type") or "").strip()
    date_hint = str(args.get("date") or "").strip()
    if not employee_name:
        raise ToolError("Which employee's leave request would you like to approve?")

    pending = _scope_leave_requests_to_caller(
        _attach_employee_names(await zp.get_org_pending_leave_requests(access_token)), user
    )
    if not pending:
        return {"resolution": "none_pending"}
    matches = _match_pending_requests(employee_name, leave_type_hint, pending, date_hint)
    if len(matches) == 0:
        return {"resolution": "no_match", "pending": pending}
    if len(matches) > 1:
        return {"resolution": "ambiguous", "matches": matches}
    target = matches[0]
    await zp.approve_leave_request(access_token, target["record_id"])
    await audit.record(user.email, "approve_leave", target=target["record_id"], detail={"via": "chat", "employee_name": employee_name, "role": user.role})
    return {"resolution": "approved", "request": target}


async def _reject_leave_via_chat(access_token: str, user: CurrentUser, args: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Same resolution/scoping as approve, above."""
    args = args or {}
    employee_name = str(args.get("employee_name") or "").strip()
    leave_type_hint = str(args.get("leave_type") or "").strip()
    date_hint = str(args.get("date") or "").strip()
    if not employee_name:
        raise ToolError("Which employee's leave request would you like to reject?")

    pending = _scope_leave_requests_to_caller(
        _attach_employee_names(await zp.get_org_pending_leave_requests(access_token)), user
    )
    if not pending:
        return {"resolution": "none_pending"}
    matches = _match_pending_requests(employee_name, leave_type_hint, pending, date_hint)
    if len(matches) == 0:
        return {"resolution": "no_match", "pending": pending}
    if len(matches) > 1:
        return {"resolution": "ambiguous", "matches": matches}
    target = matches[0]
    comment = str(args.get("comment") or "Rejected via chat")
    await zp.reject_leave_request(access_token, target["record_id"], comment=comment)
    await audit.record(user.email, "reject_leave", target=target["record_id"], detail={"via": "chat", "employee_name": employee_name, "role": user.role})
    return {"resolution": "rejected", "request": target}


async def _apply_leave_via_chat(access_token: str, user: CurrentUser, args: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Employee self-service. The one multi-field write chat now performs
    directly - real LLM-driven NLU replaced the old "chat only takes zero
    arguments, multi-field writes are dashboard-only" rule (see
    chat_orchestrator.py's module docstring for why that rule existed and
    why a real agent changes the tradeoff). IDOR-prevention is still
    unconditional: `args` only ever supplies WHAT to apply for (dates,
    leave type, reason) - WHO it's for is always this session's own erecno,
    resolved server-side, never something the agent (or a caller forging a
    tool call) can point elsewhere."""
    args = args or {}
    leave_type = str(args.get("leave_type") or "").strip()
    from_date_str = str(args.get("from_date") or "").strip()
    to_date_str = str(args.get("to_date") or from_date_str).strip()
    day_type = str(args.get("day_type") or "full").strip().lower()
    reason = str(args.get("reason") or "").strip()

    if not leave_type or not from_date_str:
        raise ToolError("I need at least a leave type and date(s) to apply for leave.")
    try:
        from_date = _parse_date_lenient(from_date_str)
        to_date = _parse_date_lenient(to_date_str)
    except ValueError:
        raise ToolError(f"I couldn't understand the date(s) '{from_date_str}' / '{to_date_str}' - try a clearer format like 30 July 2026.")
    if to_date < from_date:
        raise ToolError("The end date can't be before the start date.")
    if day_type not in ("full", "half"):
        day_type = "full"

    erecno = await _resolve_own_erecno(access_token, user)
    await zp.apply_leave(access_token, erecno, leave_type, from_date, to_date, reason, day_type)
    await audit.record(user.email, "apply_leave", target=None, detail={
        "via": "chat", "leave_type": leave_type, "from_date": from_date_str, "to_date": to_date_str, "day_type": day_type,
    })
    return {
        "status": "submitted", "leave_type": leave_type,
        "from_date": from_date_str, "to_date": to_date_str, "day_type": day_type,
    }


async def _cancel_leave_via_chat(access_token: str, user: CurrentUser, args: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Employee self-service - cancels one of the CALLER'S OWN pending leave
    requests (never another employee's - there's no employee_name argument
    here at all, unlike approve/reject, since a plain employee has no
    business naming anyone but themselves)."""
    args = args or {}
    leave_type_hint = str(args.get("leave_type") or "").strip().lower()
    date_hint = str(args.get("date") or "").strip()

    erecno = await _resolve_own_erecno(access_token, user)
    own_requests = await zp.get_own_leave_requests(access_token, erecno)
    pending = [r for r in own_requests if str(r.get("status") or "").strip().lower() == "pending"]
    if not pending:
        return {"resolution": "none_pending"}

    candidates = pending
    if leave_type_hint:
        narrowed = [r for r in candidates if leave_type_hint in (r.get("leave_type") or "").strip().lower()]
        if narrowed:
            candidates = narrowed
    if date_hint:
        # Compare parsed dates, not raw strings (_request_matches_date_hint)
        # - Zoho's own from_date/to_date are dd-MMM-yyyy, but the model may
        # reasonably send an ISO hint (every other tool asks it to) - a raw
        # string compare would silently never match and this hint would
        # just do nothing.
        try:
            hint_date = _parse_date_lenient(date_hint)
        except ValueError:
            hint_date = None
        if hint_date is not None:
            narrowed = [r for r in candidates if _request_matches_date_hint(r, hint_date)]
            if narrowed:
                candidates = narrowed

    if len(candidates) == 0:
        return {"resolution": "no_match", "pending": pending}
    if len(candidates) > 1:
        return {"resolution": "ambiguous", "matches": candidates}

    target = candidates[0]
    await zp.cancel_leave_request(access_token, target["record_id"])
    await audit.record(user.email, "cancel_leave", target=target["record_id"], detail={"via": "chat"})
    return {"resolution": "cancelled", "request": target}


async def _regularize_attendance_via_chat(access_token: str, user: CurrentUser, args: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Employee self-service. Same IDOR-prevention note as apply_leave_via_chat."""
    args = args or {}
    date_str = str(args.get("date") or "").strip()
    check_in = str(args.get("check_in") or "").strip()
    check_out = str(args.get("check_out") or "").strip()
    reason = str(args.get("reason") or "").strip()

    if not date_str or not check_in or not check_out:
        raise ToolError("I need the date, check-in time, and check-out time to submit a regularization.")
    try:
        for_date = _parse_date_lenient(date_str)
    except ValueError:
        raise ToolError(f"I couldn't understand the date '{date_str}' - try a clearer format like 27 July 2026.")
    try:
        check_in_norm = _parse_time_lenient(check_in)
    except ValueError:
        raise ToolError(f"I couldn't understand the check-in time '{check_in}' - try a clearer format like 9:15 AM or 09:15.")
    try:
        check_out_norm = _parse_time_lenient(check_out)
    except ValueError:
        raise ToolError(f"I couldn't understand the check-out time '{check_out}' - try a clearer format like 6:00 PM or 18:00.")

    erecno = await _resolve_own_erecno(access_token, user)
    await zp.submit_attendance_regularization(access_token, erecno, for_date, check_in_norm, check_out_norm, reason)
    await audit.record(user.email, "regularize_attendance", target=None, detail={
        "via": "chat", "date": date_str, "check_in": check_in_norm, "check_out": check_out_norm,
    })
    return {"status": "submitted", "date": date_str, "check_in": check_in_norm, "check_out": check_out_norm}


_NO_ARGS_SCHEMA = {"type": "object", "properties": {}, "additionalProperties": False}


TOOLS: Dict[str, ToolSpec] = {
    "get_leave_balance": ToolSpec(
        name="get_leave_balance",
        description="Get the signed-in employee's own leave balances by leave type for the current year, including entitlement and when the next accrual lands.",
        input_schema=_NO_ARGS_SCHEMA,
        handler=_get_leave_balance,
    ),
    "get_employee_profile": ToolSpec(
        name="get_employee_profile",
        description="Get the signed-in employee's own profile (employee ID, name, department, designation, status, date of joining, location).",
        input_schema=_NO_ARGS_SCHEMA,
        handler=_get_employee_profile,
    ),
    "get_reporting_manager": ToolSpec(
        name="get_reporting_manager",
        description="Get the signed-in employee's own reporting manager (name and email), if one is set.",
        input_schema=_NO_ARGS_SCHEMA,
        handler=_get_reporting_manager,
    ),
    "get_holiday_calendar": ToolSpec(
        name="get_holiday_calendar",
        description="Get this year's company holiday calendar.",
        input_schema=_NO_ARGS_SCHEMA,
        handler=_get_holiday_calendar,
    ),
    "get_my_leave_requests": ToolSpec(
        name="get_my_leave_requests",
        description="Get the signed-in employee's own leave application history and status (pending/approved/rejected).",
        input_schema=_NO_ARGS_SCHEMA,
        handler=_get_my_leave_requests,
    ),
    "get_my_attendance": ToolSpec(
        name="get_my_attendance",
        description="Get the signed-in employee's own attendance history for the last 30 days.",
        input_schema=_NO_ARGS_SCHEMA,
        handler=_get_my_attendance,
    ),
    "apply_leave_via_chat": ToolSpec(
        name="apply_leave_via_chat",
        description=(
            "Submit a new leave application for the signed-in employee. Ask the user to confirm "
            "the leave type and exact dates first if anything is ambiguous - do not guess a date "
            "or leave type. The request is submitted as Pending; it still needs approval from the "
            "employee's manager or HR, same as applying from the dashboard."
        ),
        input_schema={
            "type": "object",
            "properties": {
                "leave_type": {"type": "string", "description": "Leave type name as the employee said it, e.g. 'Earned Leave', 'Sick Leave', 'Casual Leave'."},
                "from_date": {"type": "string", "description": "Start date. Prefer strict ISO YYYY-MM-DD (zero-padded, no ordinal suffixes like 'nd'/'rd') - convert any natural-language date the employee gave (e.g. '2nd August 2026', 'next Monday') into this format yourself before calling."},
                "to_date": {"type": "string", "description": "End date, same format as from_date (same value as from_date for one day)."},
                "day_type": {"type": "string", "enum": ["full", "half"], "description": "Full day or half day. Defaults to full."},
                "reason": {"type": "string", "description": "Optional reason given for the leave."},
            },
            "required": ["leave_type", "from_date", "to_date"],
            "additionalProperties": False,
        },
        handler=_apply_leave_via_chat,
    ),
    "cancel_leave_via_chat": ToolSpec(
        name="cancel_leave_via_chat",
        description="Cancel one of the signed-in employee's own PENDING leave requests. Only ever acts on their own requests, never another employee's.",
        input_schema={
            "type": "object",
            "properties": {
                "leave_type": {"type": "string", "description": "Leave type hint to narrow down which pending request, if the employee has more than one."},
                "date": {"type": "string", "description": "A date from the request, to help narrow it down. Prefer ISO YYYY-MM-DD."},
            },
            "additionalProperties": False,
        },
        handler=_cancel_leave_via_chat,
    ),
    "regularize_attendance_via_chat": ToolSpec(
        name="regularize_attendance_via_chat",
        description="Submit an attendance regularization request for the signed-in employee for a specific date, with the correct check-in/check-out time.",
        input_schema={
            "type": "object",
            "properties": {
                "date": {"type": "string", "description": "The date to regularize. Prefer strict ISO YYYY-MM-DD - convert any natural-language date given (e.g. '2nd August 2026') into this format yourself before calling."},
                "check_in": {"type": "string", "description": "Correct check-in time, HH:MM (24-hour)."},
                "check_out": {"type": "string", "description": "Correct check-out time, HH:MM (24-hour)."},
                "reason": {"type": "string", "description": "Optional reason for the regularization."},
            },
            "required": ["date", "check_in", "check_out"],
            "additionalProperties": False,
        },
        handler=_regularize_attendance_via_chat,
    ),
    "get_org_leave_summary": ToolSpec(
        name="get_org_leave_summary",
        description="Admin/HR: leave balances for every employee in the org. A direct manager instead sees only their own reports' balances.",
        input_schema=_NO_ARGS_SCHEMA,
        handler=_get_org_leave_summary,
        required_role="approver",
    ),
    "list_team_roster": ToolSpec(
        name="list_team_roster",
        description="Admin/HR only: the full employee roster (name, email, department, designation).",
        input_schema=_NO_ARGS_SCHEMA,
        handler=_list_team_roster,
        required_role="admin",
    ),
    "get_org_leave_calendar": ToolSpec(
        name="get_org_leave_calendar",
        description="Admin/HR only: which employees are on approved leave in the next 14 days.",
        input_schema=_NO_ARGS_SCHEMA,
        handler=_get_org_leave_calendar,
        required_role="admin",
    ),
    "get_hr_analytics_summary": ToolSpec(
        name="get_hr_analytics_summary",
        description="Admin/HR only: org headcount by department and org-wide leave summary.",
        input_schema=_NO_ARGS_SCHEMA,
        handler=_get_hr_analytics_summary,
        required_role="admin",
    ),
    "list_pending_leave_requests": ToolSpec(
        name="list_pending_leave_requests",
        description="Admin/HR: every leave request org-wide that's still awaiting approval. A direct manager instead sees only their own reports' pending requests.",
        input_schema=_NO_ARGS_SCHEMA,
        handler=_list_pending_leave_requests,
        required_role="approver",
    ),
    "approve_leave_via_chat": ToolSpec(
        name="approve_leave_via_chat",
        description="Admin/HR or a direct manager: approve a specific pending leave request by the employee's name. A manager can only act on their own reports' requests.",
        input_schema={
            "type": "object",
            "properties": {
                "employee_name": {"type": "string", "description": "The employee whose pending leave request to approve."},
                "leave_type": {"type": "string", "description": "Leave type, only needed if that employee has more than one pending request."},
                "date": {"type": "string", "description": "A date from the request (prefer ISO YYYY-MM-DD), only needed if the leave type still doesn't narrow it down to exactly one pending request."},
            },
            "required": ["employee_name"],
            "additionalProperties": False,
        },
        handler=_approve_leave_via_chat,
        required_role="approver",
    ),
    "reject_leave_via_chat": ToolSpec(
        name="reject_leave_via_chat",
        description="Admin/HR or a direct manager: reject a specific pending leave request by the employee's name. A manager can only act on their own reports' requests.",
        input_schema={
            "type": "object",
            "properties": {
                "employee_name": {"type": "string", "description": "The employee whose pending leave request to reject."},
                "leave_type": {"type": "string", "description": "Leave type, only needed if that employee has more than one pending request."},
                "date": {"type": "string", "description": "A date from the request (prefer ISO YYYY-MM-DD), only needed if the leave type still doesn't narrow it down to exactly one pending request."},
                "comment": {"type": "string", "description": "Optional comment explaining the rejection."},
            },
            "required": ["employee_name"],
            "additionalProperties": False,
        },
        handler=_reject_leave_via_chat,
        required_role="approver",
    ),
}
