# ============================================================
# mcp_server/router.py - Phase 3 test surface
#
# Deliberately NOT wired into /chat — routing chat questions to these
# tools is Phase 4 (Intelligent Routing), out of scope here per the
# roadmap's own phase boundaries. These routes exist only so each tool
# can be exercised and verified directly before that phase starts.
# ============================================================

import sys
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException

sys.path.append(str(Path(__file__).parent.parent))
from auth.dependencies import CurrentUser, get_current_user, require_admin

from . import zoho_people_client as zp
from .identity import IdentityError, get_access_token_for
from .server import ToolNotFoundError, call_tool
from .zoho_people_client import ZohoPeopleError

router = APIRouter(prefix="/mcp", tags=["MCP (Phase 3 test surface)"])


@router.post("/tools/{tool_name}")
async def invoke_tool(tool_name: str, user: CurrentUser = Depends(get_current_user)) -> dict:
    try:
        return await call_tool(tool_name, user)
    except ToolNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


# -- Admin-only diagnostics — discover real field/form names before -----
# -- building get_employee_profile / get_reporting_manager --------------

@router.get("/debug/forms")
async def debug_list_forms(admin: CurrentUser = Depends(require_admin)) -> dict:
    try:
        token = await get_access_token_for(admin)
        return await zp.list_forms(token)
    except (IdentityError, ZohoPeopleError) as exc:
        raise HTTPException(status_code=502, detail=str(exc))


@router.get("/debug/form-fields")
async def debug_form_fields(
    form_link_name: str,
    admin: CurrentUser = Depends(require_admin),
) -> dict:
    try:
        token = await get_access_token_for(admin)
        return await zp.list_form_fields(token, form_link_name)
    except (IdentityError, ZohoPeopleError) as exc:
        raise HTTPException(status_code=502, detail=str(exc))


@router.get("/debug/employee-record")
async def debug_employee_record(
    form_link_name: str,
    admin: CurrentUser = Depends(require_admin),
) -> dict:
    try:
        token = await get_access_token_for(admin)
        return await zp.search_own_form_record(token, form_link_name, admin.email)
    except (IdentityError, ZohoPeopleError) as exc:
        raise HTTPException(status_code=502, detail=str(exc))
