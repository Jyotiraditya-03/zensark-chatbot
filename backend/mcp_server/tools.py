# ============================================================
# mcp_server/tools.py - Tool registry
#
# Same shape a real MCP tool definition would have (name, description,
# JSON-schema-style input_schema, async handler) so this can be wrapped
# with the real MCP SDK later without touching the handlers themselves —
# see ADD §13 for why v1 stays SDK-free but protocol-shaped.
#
# Every handler takes only an access_token and the CALLER'S OWN session
# (never a client-supplied employee identifier) — that's the whole
# IDOR-prevention mechanism (ADD §5): identity is whatever the session
# belongs to, not something a caller can pass in. Since Phase 6, "identity"
# can mean two different things depending on user.auth_method - handlers
# branch on that, but still only ever resolve *this* session's own data
# (or, for admin-only tools, an org-wide report - never another specific
# employee's record picked by the caller).
# ============================================================

import contextvars
import sys
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path
from typing import Any, Awaitable, Callable, Dict, List

sys.path.append(str(Path(__file__).parent.parent))
from auth.dependencies import CurrentUser
from auth.directory import employee_directory
from hr import audit
from hr.leave_policy import compute_next_accrual, leave_policy_store

from . import zoho_people_client as zp

# Set by router/dispatcher.py immediately before calling a tool, read only by
# the two admin chat-action handlers below (_admin_approve_leave_via_chat /
# _admin_reject_leave_via_chat) - a ContextVar rather than a third handler
# parameter so the other ~13 read-only tools' signatures (and every existing
# call site: mcp_server/server.py, hr/router.py, every existing test) don't
# need to change for a capability only these two need.
current_question: contextvars.ContextVar[str] = contextvars.ContextVar("current_question", default="")


@dataclass
class ToolSpec:
    name: str
    description: str
    input_schema: Dict[str, Any]
    # (access_token, user) -> result.
    handler: Callable[[str, CurrentUser], Awaitable[Dict[str, Any]]]


class ToolError(Exception):
    pass


async def _resolve_own_erecno(access_token: str, user: CurrentUser) -> str:
    """Shared by every Phase 7 handler below that needs an erecno - internal-
    login sessions already have one cached (no Zoho call needed); Zoho-OAuth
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


async def _get_leave_balance(access_token: str, user: CurrentUser) -> Dict[str, Any]:
    if user.auth_method == "internal":
        entry = employee_directory.lookup(user.email)
        if entry is None:
            raise ToolError("Your account isn't in the synced employee directory yet.")
        result = await zp.get_leave_balance_by_erecno(access_token, entry.erecno)
    else:
        result = await zp.get_leave_balance(access_token, user.email)
    return {"balances": _attach_accrual_projection(result["balances"])}


async def _get_holiday_calendar(access_token: str, user: CurrentUser) -> Dict[str, Any]:
    holidays = await zp.get_holidays(access_token)
    return {"holidays": holidays}


async def _get_my_leave_requests(access_token: str, user: CurrentUser) -> Dict[str, Any]:
    erecno = await _resolve_own_erecno(access_token, user)
    requests = await zp.get_own_leave_requests(access_token, erecno)
    return {"requests": requests}


async def _get_my_attendance(access_token: str, user: CurrentUser) -> Dict[str, Any]:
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


async def _list_pending_leave_requests(access_token: str, user: CurrentUser) -> Dict[str, Any]:
    """Admin/HR only - required_role="admin" on the intent registry keeps
    this from ever being reachable by an employee-role session."""
    requests = await zp.get_org_pending_leave_requests(access_token)
    return {"requests": _attach_employee_names(requests)}


async def _get_org_leave_calendar(access_token: str, user: CurrentUser) -> Dict[str, Any]:
    """Admin/HR only - who's on approved leave in the next 14 days."""
    today = date.today()
    records = await zp.get_org_leave_calendar(access_token, today, today + timedelta(days=14))
    return {"who_is_out": _attach_employee_names(records)}


async def _get_hr_analytics_summary(access_token: str, user: CurrentUser) -> Dict[str, Any]:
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


async def _get_employee_profile(access_token: str, user: CurrentUser) -> Dict[str, Any]:
    if user.auth_method == "internal":
        entry = employee_directory.lookup(user.email)
        if entry is None:
            raise ToolError("Your account isn't in the synced employee directory yet.")
        return entry.profile()
    return await zp.get_employee_profile(access_token, user.email)


async def _get_reporting_manager(access_token: str, user: CurrentUser) -> Dict[str, Any]:
    if user.auth_method == "internal":
        entry = employee_directory.lookup(user.email)
        if entry is None:
            raise ToolError("Your account isn't in the synced employee directory yet.")
        return entry.reporting_manager()
    return await zp.get_reporting_manager(access_token, user.email)


async def _get_org_leave_summary(access_token: str, user: CurrentUser) -> Dict[str, Any]:
    """Admin/HR only - required_role="admin" on the intent registry keeps
    this from ever being reachable by an employee-role session."""
    summary = await zp.get_org_leave_summary(access_token)
    directory = employee_directory.all_entries()
    by_erecno = {entry.erecno: entry for entry in directory.values()}

    rows = []
    for erecno, balances in summary["by_erecno"].items():
        entry = by_erecno.get(erecno)
        name = f"{entry.first_name or ''} {entry.last_name or ''}".strip() if entry else erecno
        rows.append({"name": name or erecno, "balances": balances})
    return {"employees": rows}


def _match_pending_requests(question: str, pending: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Rule-based (no LLM call) resolution of which pending request(s) a
    chat message refers to - matches on an employee-name token appearing in
    the message, narrowed further by leave type or an explicit record id if
    more than one name-matched request remains. Never guesses past that: if
    the caller still can't narrow to exactly one, the handler asks for
    clarification instead of acting - same "never silently guess" rule this
    codebase already applies to compound/unknown chat questions."""
    q = question.lower()
    by_name = []
    for r in pending:
        name = (r.get("employee_name") or "").strip().lower()
        if not name:
            continue
        tokens = [t for t in name.split() if len(t) > 2]
        if any(tok in q for tok in tokens):
            by_name.append(r)
    if len(by_name) <= 1:
        return by_name

    narrowed = [
        r for r in by_name
        if (r.get("leave_type") or "").strip().lower() in q
        or (r.get("record_id") or "") in question
    ]
    return narrowed if len(narrowed) == 1 else by_name


async def _admin_approve_leave_via_chat(access_token: str, user: CurrentUser) -> Dict[str, Any]:
    """Admin/HR only - approves a specific pending leave request identified
    by employee name (and leave type, if needed to disambiguate) in the
    chat message. Audit-logged the same as the dashboard's approve button
    (hr/audit.py) - "via chat" plus the raw question, for accountability."""
    question = current_question.get()
    pending = _attach_employee_names(await zp.get_org_pending_leave_requests(access_token))
    if not pending:
        return {"resolution": "none_pending"}
    matches = _match_pending_requests(question, pending)
    if len(matches) == 0:
        return {"resolution": "no_match", "pending": pending}
    if len(matches) > 1:
        return {"resolution": "ambiguous", "matches": matches}
    target = matches[0]
    await zp.approve_leave_request(access_token, target["record_id"])
    await audit.record(user.email, "approve_leave", target=target["record_id"], detail={"via": "chat", "question": question})
    return {"resolution": "approved", "request": target}


async def _admin_reject_leave_via_chat(access_token: str, user: CurrentUser) -> Dict[str, Any]:
    """Admin/HR only - same resolution as approve, above. Chat-driven
    rejections use a fixed comment; the dashboard's reject dialog is still
    the way to attach a custom one."""
    question = current_question.get()
    pending = _attach_employee_names(await zp.get_org_pending_leave_requests(access_token))
    if not pending:
        return {"resolution": "none_pending"}
    matches = _match_pending_requests(question, pending)
    if len(matches) == 0:
        return {"resolution": "no_match", "pending": pending}
    if len(matches) > 1:
        return {"resolution": "ambiguous", "matches": matches}
    target = matches[0]
    await zp.reject_leave_request(access_token, target["record_id"], comment="Rejected via chat")
    await audit.record(user.email, "reject_leave", target=target["record_id"], detail={"via": "chat", "question": question})
    return {"resolution": "rejected", "request": target}


async def _list_team_roster(access_token: str, user: CurrentUser) -> Dict[str, Any]:
    """Admin/HR only - full roster from the cached directory, no live Zoho call."""
    entries = employee_directory.all_entries().values()
    roster = [
        {
            "name": f"{e.first_name or ''} {e.last_name or ''}".strip() or e.email,
            "email": e.email,
            "department": e.department,
            "designation": e.designation,
        }
        for e in entries
    ]
    return {"roster": roster}


TOOLS: Dict[str, ToolSpec] = {
    "get_leave_balance": ToolSpec(
        name="get_leave_balance",
        description="Get the signed-in employee's own leave balances by leave type for the current year.",
        input_schema={"type": "object", "properties": {}, "additionalProperties": False},
        handler=_get_leave_balance,
    ),
    "get_employee_profile": ToolSpec(
        name="get_employee_profile",
        description="Get the signed-in employee's own profile (employee ID, name, department, designation, status, date of joining, location).",
        input_schema={"type": "object", "properties": {}, "additionalProperties": False},
        handler=_get_employee_profile,
    ),
    "get_reporting_manager": ToolSpec(
        name="get_reporting_manager",
        description="Get the signed-in employee's own reporting manager (name and email), if one is set.",
        input_schema={"type": "object", "properties": {}, "additionalProperties": False},
        handler=_get_reporting_manager,
    ),
    "get_org_leave_summary": ToolSpec(
        name="get_org_leave_summary",
        description="Admin/HR only: leave balances for every employee in the org.",
        input_schema={"type": "object", "properties": {}, "additionalProperties": False},
        handler=_get_org_leave_summary,
    ),
    "list_team_roster": ToolSpec(
        name="list_team_roster",
        description="Admin/HR only: the full employee roster (name, email, department, designation).",
        input_schema={"type": "object", "properties": {}, "additionalProperties": False},
        handler=_list_team_roster,
    ),
    "get_holiday_calendar": ToolSpec(
        name="get_holiday_calendar",
        description="Get this year's company holiday calendar.",
        input_schema={"type": "object", "properties": {}, "additionalProperties": False},
        handler=_get_holiday_calendar,
    ),
    "get_my_leave_requests": ToolSpec(
        name="get_my_leave_requests",
        description="Get the signed-in employee's own leave application history and status (pending/approved/rejected).",
        input_schema={"type": "object", "properties": {}, "additionalProperties": False},
        handler=_get_my_leave_requests,
    ),
    "get_my_attendance": ToolSpec(
        name="get_my_attendance",
        description="Get the signed-in employee's own attendance history for the last 30 days.",
        input_schema={"type": "object", "properties": {}, "additionalProperties": False},
        handler=_get_my_attendance,
    ),
    "list_pending_leave_requests": ToolSpec(
        name="list_pending_leave_requests",
        description="Admin/HR only: every leave request org-wide that's still awaiting approval.",
        input_schema={"type": "object", "properties": {}, "additionalProperties": False},
        handler=_list_pending_leave_requests,
    ),
    "get_org_leave_calendar": ToolSpec(
        name="get_org_leave_calendar",
        description="Admin/HR only: which employees are on approved leave in the next 14 days.",
        input_schema={"type": "object", "properties": {}, "additionalProperties": False},
        handler=_get_org_leave_calendar,
    ),
    "get_hr_analytics_summary": ToolSpec(
        name="get_hr_analytics_summary",
        description="Admin/HR only: org headcount by department and org-wide leave summary.",
        input_schema={"type": "object", "properties": {}, "additionalProperties": False},
        handler=_get_hr_analytics_summary,
    ),
    "admin_approve_leave_via_chat": ToolSpec(
        name="admin_approve_leave_via_chat",
        description="Admin/HR only: approve a specific pending leave request identified by employee name in the message.",
        input_schema={"type": "object", "properties": {}, "additionalProperties": False},
        handler=_admin_approve_leave_via_chat,
    ),
    "admin_reject_leave_via_chat": ToolSpec(
        name="admin_reject_leave_via_chat",
        description="Admin/HR only: reject a specific pending leave request identified by employee name in the message.",
        input_schema={"type": "object", "properties": {}, "additionalProperties": False},
        handler=_admin_reject_leave_via_chat,
    ),
}
