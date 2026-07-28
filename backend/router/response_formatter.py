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
    lines = [f"- {b['leave_type']}: {b['balance']} day(s) available" for b in balances]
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


_FORMATTERS: Dict[str, Callable[[Dict[str, Any]], str]] = {
    "get_leave_balance": _format_leave_balance,
    "get_employee_profile": _format_employee_profile,
    "get_reporting_manager": _format_reporting_manager,
    "get_org_leave_summary": _format_org_leave_summary,
    "list_team_roster": _format_team_roster,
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
