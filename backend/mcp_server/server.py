# ============================================================
# mcp_server/server.py - In-process tool dispatch
#
# Stands in for a real MCP transport in v1 (ADD §13): the FastAPI route
# already has an authenticated CurrentUser from Phase 2's session, so this
# calls the tool handler directly rather than round-tripping through a
# signed service assertion — there's no process boundary to cross yet.
# Extracting this to a real network-separated MCP service later means
# adding an assertion-verification step here, not rewriting the tools.
#
# `required_role` is enforced HERE, before a handler ever runs - this is
# the one place every tool call passes through, whether it's the chat
# agent (router/chat_orchestrator.py) or a REST endpoint calling a handler
# directly bypasses this (hr/router.py does that on purpose - see its own
# module docstring - so those routes use FastAPI's own require_admin/
# require_approver dependencies instead).
#
# Errors are sanitized here into fixed, generic messages before being
# returned - once an agent can see and repeat tool results in its replies,
# a raw Zoho/HTTP exception string is no longer just a log line, it's
# something the LLM could paraphrase back to the user, so the same "never
# leak internal system names" guarantee this app has always had now has to
# be enforced at this boundary rather than in a template layer.
# ============================================================

import sys
from pathlib import Path
from typing import Any, Dict, Optional

from rich.console import Console

sys.path.append(str(Path(__file__).parent.parent))
from auth.dependencies import CurrentUser, is_approver

from .identity import IdentityError, get_access_token_for
from .tools import TOOLS, ToolError
from .zoho_people_client import ZohoPeopleError

console = Console()


class ToolNotFoundError(Exception):
    pass


def is_tool_authorized(spec, user: CurrentUser) -> bool:
    if spec.required_role == "approver":
        return is_approver(user)
    return not spec.required_role or user.role == spec.required_role


async def call_tool(tool_name: str, user: CurrentUser, args: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    spec = TOOLS.get(tool_name)
    if spec is None:
        raise ToolNotFoundError(f"Unknown tool: {tool_name}")

    if not is_tool_authorized(spec, user):
        # A non-matching role is a normal, expected case (an employee's
        # agent session simply never gets offered this tool - see
        # chat_orchestrator.py's tool-list filtering) - this is defense in
        # depth for a forged/unexpected tool call, not the primary gate.
        return {"status": "error", "error_type": "forbidden", "error": "That action isn't available to your account."}

    try:
        access_token = await get_access_token_for(user)
    except IdentityError:
        return {"status": "error", "error_type": "identity", "error": "Please sign in again to access your employee data."}

    try:
        result = await spec.handler(access_token, user, args)
    except ZohoPeopleError as exc:
        console.print(f"[red][mcp] {tool_name} failed: {exc}[/red]")
        return {"status": "error", "error_type": "zoho_people", "error": "I couldn't complete that action right now - please try again in a moment."}
    except ToolError as exc:
        # ToolError messages are hand-written, user-safe sentences (see
        # tools.py) - never raw exception/system text - safe to surface as-is.
        return {"status": "error", "error_type": "tool", "error": str(exc)}

    return {"status": "ok", "result": result}
