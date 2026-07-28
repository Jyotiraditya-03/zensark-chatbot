# ============================================================
# mcp_server/server.py - In-process tool dispatch
#
# Stands in for a real MCP transport in v1 (ADD §13): the FastAPI route
# already has an authenticated CurrentUser from Phase 2's session, so this
# calls the tool handler directly rather than round-tripping through a
# signed service assertion — there's no process boundary to cross yet.
# Extracting this to a real network-separated MCP service later means
# adding an assertion-verification step here, not rewriting the tools.
# ============================================================

import sys
from pathlib import Path
from typing import Any, Dict

sys.path.append(str(Path(__file__).parent.parent))
from auth.dependencies import CurrentUser

from .identity import IdentityError, get_access_token_for
from .tools import TOOLS, ToolError
from .zoho_people_client import ZohoPeopleError


class ToolNotFoundError(Exception):
    pass


async def call_tool(tool_name: str, user: CurrentUser) -> Dict[str, Any]:
    spec = TOOLS.get(tool_name)
    if spec is None:
        raise ToolNotFoundError(f"Unknown tool: {tool_name}")

    try:
        access_token = await get_access_token_for(user)
    except IdentityError as exc:
        return {"status": "error", "error_type": "identity", "error": str(exc)}

    try:
        result = await spec.handler(access_token, user)
    except ZohoPeopleError as exc:
        return {"status": "error", "error_type": "zoho_people", "error": str(exc)}
    except ToolError as exc:
        return {"status": "error", "error_type": "tool", "error": str(exc)}

    return {"status": "ok", "result": result}
