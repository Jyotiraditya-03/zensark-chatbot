# ============================================================
# router/response_formatter.py - Structured results -> user-facing sentences
#
# Every string a user can see lives here (or in the small set of fixed
# messages in chat_orchestrator.py). None of them are built from raw
# exception text, and none of them mention Pinecone, MCP, Zoho, or vector
# search - the user only ever sees one assistant.
#
# MCP results are rendered by a fixed template, not a second LLM call -
# see the Phase 4 ADD's performance section: this is both a latency win
# and what guarantees the LLM never touches raw employee data at all.
# ============================================================

from typing import Any, Callable, Dict


def _format_leave_balance(result: Dict[str, Any]) -> str:
    balances = [b for b in result.get("balances", []) if b.get("balance") is not None]
    if not balances:
        return "I couldn't find any leave balance records for you."

    lines = []
    for b in balances:
        line = f"- {b['leave_type']}: {b['balance']} day(s) available"
        if b.get("entitlement") is not None:
            line += f" (of {b['entitlement']}/year)"
        accrual = b.get("accrual")
        if accrual:
            days_until = accrual["days_until"]
            when = "today" if days_until == 0 else f"in {days_until} day(s)"
            line += f" — next {accrual['accrual_amount']} day(s) accrue {when} ({accrual['next_accrual_date']})"
        lines.append(line)
    return "Here is your current leave balance:\n" + "\n".join(lines)


def _format_employee_profile(result: Dict[str, Any]) -> str:
    name = " ".join(p for p in [result.get("first_name"), result.get("last_name")] if p)
    fields = [
        ("Employee ID", result.get("employee_id")),
        ("Name", name or None),
        ("Department", result.get("department")),
        ("Designation", result.get("designation")),
        ("Status", result.get("employment_status")),
        ("Date of joining", result.get("date_of_joining")),
        ("Location", result.get("location")),
    ]
    lines = [f"- {label}: {value}" for label, value in fields if value]
    if not lines:
        return "I couldn't find your profile details."
    return "Here is your profile:\n" + "\n".join(lines)


def _format_reporting_manager(result: Dict[str, Any]) -> str:
    if not result.get("has_manager"):
        return "You don't currently have a reporting manager set in the system."
    name = result.get("manager_name") or "Unknown"
    email = result.get("manager_email")
    return f"Your reporting manager is {name} ({email})." if email else f"Your reporting manager is {name}."


def _format_org_leave_summary(result: Dict[str, Any]) -> str:
    employees = [e for e in result.get("employees", []) if e.get("balances")]
    if not employees:
        return "I couldn't find any leave records for the team."
    lines = []
    for emp in employees:
        parts = [f"{b['leave_type']}: {b['balance']}" for b in emp["balances"] if b.get("balance") is not None]
        if parts:
            lines.append(f"- {emp['name']} — " + ", ".join(parts))
    if not lines:
        return "I couldn't find any leave records for the team."
    return "Here is the team's current leave balance:\n" + "\n".join(lines)


def _format_team_roster(result: Dict[str, Any]) -> str:
    roster = result.get("roster", [])
    if not roster:
        return "I couldn't find any employees in the directory yet."
    lines = [
        f"- {r['name']} ({r['email']})" + (f" — {r['designation']}, {r['department']}" if r.get("designation") or r.get("department") else "")
        for r in roster
    ]
    return f"Here is the team ({len(roster)} employee(s)):\n" + "\n".join(lines)


def _format_holiday_calendar(result: Dict[str, Any]) -> str:
    holidays = result.get("holidays", [])
    if not holidays:
        return "I couldn't find any holidays listed for this year."
    lines = []
    for h in holidays:
        name = h.get("name") or h.get("Holidayname") or h.get("HolidayName") or "Holiday"
        when = h.get("date") or h.get("Holidaydate") or h.get("HolidayDate")
        lines.append(f"- {name}" + (f" — {when}" if when else ""))
    return "Here are this year's company holidays:\n" + "\n".join(lines)


def _format_my_leave_requests(result: Dict[str, Any]) -> str:
    requests = result.get("requests", [])
    if not requests:
        return "You don't have any leave requests on record."
    lines = [
        f"- {r.get('leave_type') or 'Leave'}: {r.get('from_date')} to {r.get('to_date')} — {r.get('status') or 'Unknown status'}"
        for r in requests
    ]
    return "Here is your leave request history:\n" + "\n".join(lines)


def _format_my_attendance(result: Dict[str, Any]) -> str:
    records = result.get("attendance", [])
    if not records:
        return "I couldn't find any attendance records for the last 30 days."
    lines = [
        f"- {r.get('date')}: in {r.get('check_in') or '—'}, out {r.get('check_out') or '—'}"
        for r in records
    ]
    return "Here is your attendance for the last 30 days:\n" + "\n".join(lines)


def _format_pending_leave_requests(result: Dict[str, Any]) -> str:
    requests = result.get("requests", [])
    if not requests:
        return "There are no leave requests awaiting approval right now."
    lines = [
        f"- {r.get('employee_name') or 'Unknown employee'}: {r.get('leave_type') or 'Leave'} "
        f"({r.get('from_date')} to {r.get('to_date')})"
        for r in requests
    ]
    return f"There are {len(requests)} leave request(s) awaiting approval:\n" + "\n".join(lines)


def _format_org_leave_calendar(result: Dict[str, Any]) -> str:
    who_is_out = result.get("who_is_out", [])
    if not who_is_out:
        return "No one on the team has approved leave in the next 14 days."
    lines = [
        f"- {r.get('employee_name') or 'Unknown employee'}: {r.get('from_date')} to {r.get('to_date')}"
        for r in who_is_out
    ]
    return "Here's who's out over the next 14 days:\n" + "\n".join(lines)


def _format_hr_analytics_summary(result: Dict[str, Any]) -> str:
    total = result.get("headcount_total", 0)
    by_department = result.get("headcount_by_department", {})
    if not total:
        return "I couldn't find any headcount data yet."
    lines = [f"- {dept}: {count}" for dept, count in sorted(by_department.items())]
    return f"Total headcount: {total}\n" + "\n".join(lines)


def _format_admin_leave_action(action_word: str, result: Dict[str, Any]) -> str:
    """Shared by the approve/reject-via-chat formatters below - both
    handlers return the same {"resolution": ...} shape."""
    resolution = result.get("resolution")
    if resolution == "none_pending":
        return "There are no leave requests awaiting approval right now."
    if resolution == "no_match":
        pending = result.get("pending", [])
        names = sorted({p.get("employee_name") or "Unknown" for p in pending})
        return "I couldn't tell which pending request you meant. Pending requests are from: " + ", ".join(names) + "."
    if resolution == "ambiguous":
        matches = result.get("matches", [])
        lines = [
            f"- {m.get('employee_name') or 'Unknown employee'}: {m.get('leave_type') or 'Leave'} "
            f"({m.get('from_date')} to {m.get('to_date')})"
            for m in matches
        ]
        return "I found more than one matching request — which did you mean?\n" + "\n".join(lines)
    request = result.get("request", {})
    name = request.get("employee_name") or "the employee"
    leave_type = request.get("leave_type") or "leave"
    return f"{action_word} {name}'s {leave_type} request ({request.get('from_date')} to {request.get('to_date')})."


def _format_admin_approve_leave(result: Dict[str, Any]) -> str:
    return _format_admin_leave_action("Approved", result)


def _format_admin_reject_leave(result: Dict[str, Any]) -> str:
    return _format_admin_leave_action("Rejected", result)


_FORMATTERS: Dict[str, Callable[[Dict[str, Any]], str]] = {
    "get_leave_balance": _format_leave_balance,
    "get_employee_profile": _format_employee_profile,
    "get_reporting_manager": _format_reporting_manager,
    "get_org_leave_summary": _format_org_leave_summary,
    "list_team_roster": _format_team_roster,
    "get_holiday_calendar": _format_holiday_calendar,
    "get_my_leave_requests": _format_my_leave_requests,
    "get_my_attendance": _format_my_attendance,
    "list_pending_leave_requests": _format_pending_leave_requests,
    "get_org_leave_calendar": _format_org_leave_calendar,
    "admin_approve_leave_via_chat": _format_admin_approve_leave,
    "admin_reject_leave_via_chat": _format_admin_reject_leave,
    "get_hr_analytics_summary": _format_hr_analytics_summary,
}


def format_mcp_result(tool_name: str, result: Dict[str, Any]) -> str:
    formatter = _FORMATTERS.get(tool_name)
    if formatter is None:
        return "Here is the information you asked for."
    return formatter(result)


def format_mcp_error(error_type: str, error: str) -> str:
    if error_type == "identity":
        return "Please sign in again to access your employee data."
    return "I couldn't retrieve that information right now — please try again in a moment."


def format_forbidden() -> str:
    return "That information isn't available to your account."


def format_unavailable() -> str:
    return (
        "I can't help with that yet, but it's on the roadmap. For now I can answer "
        "company-policy questions, or tell you your own leave balance, profile, or "
        "reporting manager."
    )


def format_unknown() -> str:
    return (
        "I'm not sure what you're asking. I can help with company policies, or your "
        "own leave balance, profile, and reporting manager."
    )


def format_compound() -> str:
    return "I can only help with one thing at a time right now — could you ask that as two separate questions?"
