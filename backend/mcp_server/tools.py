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

import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Awaitable, Callable, Dict

sys.path.append(str(Path(__file__).parent.parent))
from auth.dependencies import CurrentUser
from auth.directory import employee_directory

from . import zoho_people_client as zp


@dataclass
class ToolSpec:
    name: str
    description: str
    input_schema: Dict[str, Any]
    # (access_token, user) -> result.
    handler: Callable[[str, CurrentUser], Awaitable[Dict[str, Any]]]


class ToolError(Exception):
    pass


async def _get_leave_balance(access_token: str, user: CurrentUser) -> Dict[str, Any]:
    if user.auth_method == "internal":
        entry = employee_directory.lookup(user.email)
        if entry is None:
            raise ToolError("Your account isn't in the synced employee directory yet.")
        result = await zp.get_leave_balance_by_erecno(access_token, entry.erecno)
    else:
        result = await zp.get_leave_balance(access_token, user.email)
    return {"balances": result["balances"]}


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
}
