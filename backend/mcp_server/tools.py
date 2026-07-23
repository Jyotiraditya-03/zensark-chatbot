# ============================================================
# mcp_server/tools.py - Tool registry
#
# Same shape a real MCP tool definition would have (name, description,
# JSON-schema-style input_schema, async handler) so this can be wrapped
# with the real MCP SDK later without touching the handlers themselves —
# see ADD §13 for why v1 stays SDK-free but protocol-shaped.
#
# Every handler takes only an access_token — never an employee identifier.
# That omission is the whole IDOR-prevention mechanism (ADD §5): identity
# is whatever the token belongs to, not something a caller can pass in.
# ============================================================

from dataclasses import dataclass
from typing import Any, Awaitable, Callable, Dict

from . import zoho_people_client as zp


@dataclass
class ToolSpec:
    name: str
    description: str
    input_schema: Dict[str, Any]
    # (access_token, own_email) -> result. own_email is always the
    # authenticated session's own verified email — see server.py.
    handler: Callable[[str, str], Awaitable[Dict[str, Any]]]


async def _get_leave_balance(access_token: str, own_email: str) -> Dict[str, Any]:
    result = await zp.get_leave_balance(access_token, own_email)
    return {"balances": result["balances"]}


async def _get_employee_profile(access_token: str, own_email: str) -> Dict[str, Any]:
    return await zp.get_employee_profile(access_token, own_email)


async def _get_reporting_manager(access_token: str, own_email: str) -> Dict[str, Any]:
    return await zp.get_reporting_manager(access_token, own_email)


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
}
