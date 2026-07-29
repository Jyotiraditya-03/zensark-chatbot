# ============================================================
# hr/router.py - The dashboard's real API (Phase 7)
#
#   Employee-level (GET /hr/leave/*, /hr/holidays, /hr/directory,
#   /hr/attendance*, /hr/notifications*) - Depends(get_current_user), same
#   as every other employee-level endpoint in this app.
#
#   Admin-only (/hr/admin/analytics, /hr/admin/leave-calendar,
#   /hr/admin/leave-policy*, /hr/admin/audit-log) - Depends(require_admin),
#   same gate as /upload-documents etc.
#
#   Admin-OR-manager (/hr/admin/leave-requests*) - Depends(require_approver)
#   (Phase 9): a direct reporting manager can also list/approve/reject
#   their own reports' leave requests here, not just global admins - see
#   auth/dependencies.py's is_approver and mcp_server/tools.py's
#   _scope_leave_requests_to_caller/_authorize_leave_action for the two
#   layers (list filtering, per-record ownership check) that keep a
#   manager confined to their own reports. Left under the /admin/ prefix
#   rather than renamed, to avoid frontend/test churn for what's still the
#   same endpoints - the dependency and internal scoping are what actually
#   changed, not the URL.
#
# Deliberately reuses the SAME handler functions the chat agent's tools call
# (mcp_server/tools.py) rather than duplicating business logic - the
# dashboard and the chat are two doors into the same functions, both of
# which now perform real multi-field writes (apply/cancel leave, regularize
# attendance): Phase 10 replaced the old zero-argument-only chat dispatcher
# with a real tool-calling agent (router/chat_orchestrator.py) that extracts
# these fields from free text itself, the same way a typed form here
# collects them. Every write here (dashboard or chat) is audit-logged
# (hr/audit.py) and enforces the same IDOR-prevention/required_role rules
# either door goes through - see mcp_server/tools.py's module docstring and
# mcp_server/server.py's call_tool for where those are actually enforced.
# ============================================================

import sys
from dataclasses import asdict
from datetime import date, timedelta
from pathlib import Path
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field

sys.path.append(str(Path(__file__).parent.parent))
from auth.admin_connection import AdminConnectionError, admin_connection
from auth.dependencies import CurrentUser, get_current_user, is_approver, require_admin, require_approver
from auth.directory import employee_directory
from config import ZOHO_ADMIN_REFRESH_TOKEN, ZOHO_SCOPES
from mcp_server import tools as mcp_tools
from mcp_server import zoho_people_client as zp
from mcp_server.identity import IdentityError, get_access_token_for
from mcp_server.tools import ToolError

from . import audit
from . import notifications as notif
from .leave_policy import LeavePolicyEntry, LeavePolicyError, compute_next_accrual, leave_policy_store

router = APIRouter(prefix="/hr", tags=["HR"])


# -- Shared helpers --------------------------------------------------

async def _access_token(user: CurrentUser) -> str:
    try:
        return await get_access_token_for(user)
    except IdentityError as exc:
        raise HTTPException(status_code=401, detail=str(exc))


def _zoho_error(exc: zp.ZohoPeopleError) -> HTTPException:
    return HTTPException(status_code=502, detail=str(exc))


# -- Request bodies ----------------------------------------------------

class ApplyLeaveRequest(BaseModel):
    leave_type: str = Field(..., min_length=1, max_length=100)
    from_date: date
    to_date: date
    day_type: str = Field(default="full", pattern="^(full|half)$")
    reason: str = Field(default="", max_length=1000)


class RejectLeaveRequest(BaseModel):
    comment: str = Field(default="", max_length=1000)


class RegularizeAttendanceRequest(BaseModel):
    date: date
    check_in: str = Field(..., min_length=1, max_length=20)
    check_out: str = Field(..., min_length=1, max_length=20)
    reason: str = Field(default="", max_length=1000)


class LeavePolicyEntryBody(BaseModel):
    leave_type: str = Field(..., min_length=1, max_length=100)
    annual_entitlement: float = Field(..., ge=0)
    accrual_frequency: str = Field(default="monthly")
    accrual_anchor_day: int = Field(default=1, ge=1, le=28)


class UpdateProfileRequest(BaseModel):
    # Deliberately a short allowlist, not the full employee record -
    # designation/department/salary/employment-status/manager stay
    # admin/HR-controlled in Zoho directly. Field names are best-effort,
    # same "unconfirmed, check /mcp/debug/form-fields" caveat as other
    # Phase 7/8 writes.
    mobile: Optional[str] = Field(default=None, max_length=30)
    emergency_contact_name: Optional[str] = Field(default=None, max_length=200)
    emergency_contact_number: Optional[str] = Field(default=None, max_length=30)


# -- Employee: profile -----------------------------------------------------

@router.get("/profile")
async def get_profile(user: CurrentUser = Depends(get_current_user)) -> dict:
    access_token = await _access_token(user)
    try:
        return await mcp_tools._get_employee_profile(access_token, user)
    except zp.ZohoPeopleError as exc:
        raise _zoho_error(exc)


@router.put("/profile")
async def update_profile(body: UpdateProfileRequest, user: CurrentUser = Depends(get_current_user)) -> dict:
    fields = {k: v for k, v in body.model_dump().items() if v is not None}
    if not fields:
        raise HTTPException(status_code=400, detail="Nothing to update.")
    access_token = await _access_token(user)
    erecno = await mcp_tools._resolve_own_erecno(access_token, user)
    try:
        result = await zp.update_employee_profile(access_token, erecno, fields)
    except zp.ZohoPeopleError as exc:
        raise _zoho_error(exc)
    return {"status": "saved", "result": result}


# -- Employee: leave -----------------------------------------------------

@router.get("/leave/balance")
async def leave_balance(user: CurrentUser = Depends(get_current_user)) -> dict:
    access_token = await _access_token(user)
    try:
        return await mcp_tools._get_leave_balance(access_token, user)
    except zp.ZohoPeopleError as exc:
        raise _zoho_error(exc)


@router.get("/leave/requests")
async def leave_requests(user: CurrentUser = Depends(get_current_user)) -> dict:
    access_token = await _access_token(user)
    try:
        return await mcp_tools._get_my_leave_requests(access_token, user)
    except zp.ZohoPeopleError as exc:
        raise _zoho_error(exc)


@router.post("/leave/apply", status_code=status.HTTP_201_CREATED)
async def apply_leave(body: ApplyLeaveRequest, user: CurrentUser = Depends(get_current_user)) -> dict:
    if body.to_date < body.from_date:
        raise HTTPException(status_code=400, detail="to_date cannot be before from_date.")
    access_token = await _access_token(user)
    erecno = await mcp_tools._resolve_own_erecno(access_token, user)
    try:
        result = await zp.apply_leave(
            access_token, erecno, body.leave_type, body.from_date, body.to_date, body.reason, body.day_type,
        )
    except zp.ZohoPeopleError as exc:
        raise _zoho_error(exc)
    return {"status": "submitted", "result": result}


@router.post("/leave/{record_id}/cancel")
async def cancel_leave(record_id: str, user: CurrentUser = Depends(get_current_user)) -> dict:
    access_token = await _access_token(user)
    try:
        await mcp_tools._authorize_own_leave_cancellation(access_token, user, record_id)
        result = await zp.cancel_leave_request(access_token, record_id)
    except zp.ZohoPeopleError as exc:
        raise _zoho_error(exc)
    except ToolError as exc:
        raise HTTPException(status_code=403, detail=str(exc))
    await audit.record(user.email, "cancel_leave", target=record_id, detail={"via": "dashboard"})
    return {"status": "cancelled", "result": result}


@router.get("/holidays")
async def holidays(user: CurrentUser = Depends(get_current_user)) -> dict:
    access_token = await _access_token(user)
    try:
        return await mcp_tools._get_holiday_calendar(access_token, user)
    except zp.ZohoPeopleError as exc:
        raise _zoho_error(exc)


@router.get("/directory")
async def directory(user: CurrentUser = Depends(get_current_user)) -> dict:
    """Open to any signed-in employee - safe fields only (no DOB/status),
    distinct from the admin-only list_team_roster chat tool."""
    entries = employee_directory.all_entries().values()
    rows = [
        {
            "name": f"{e.first_name or ''} {e.last_name or ''}".strip() or e.email,
            "email": e.email,
            "department": e.department,
            "designation": e.designation,
            "location": e.location,
        }
        for e in entries
    ]
    return {"directory": rows, "count": len(rows)}


@router.get("/attendance")
async def attendance(user: CurrentUser = Depends(get_current_user)) -> dict:
    access_token = await _access_token(user)
    try:
        return await mcp_tools._get_my_attendance(access_token, user)
    except zp.ZohoPeopleError as exc:
        raise _zoho_error(exc)


@router.post("/attendance/regularize", status_code=status.HTTP_201_CREATED)
async def regularize_attendance(
    body: RegularizeAttendanceRequest, user: CurrentUser = Depends(get_current_user)
) -> dict:
    access_token = await _access_token(user)
    erecno = await mcp_tools._resolve_own_erecno(access_token, user)
    try:
        result = await zp.submit_attendance_regularization(
            access_token, erecno, body.date, body.check_in, body.check_out, body.reason,
        )
    except zp.ZohoPeopleError as exc:
        raise _zoho_error(exc)
    return {"status": "submitted", "result": result}


# -- Employee: notifications ----------------------------------------------

@router.get("/notifications")
async def get_notifications_route(user: CurrentUser = Depends(get_current_user)) -> dict:
    access_token = await _access_token(user)
    erecno = await mcp_tools._resolve_own_erecno(access_token, user)
    try:
        holidays_result = await zp.get_holidays(access_token)
    except zp.ZohoPeopleError:
        holidays_result = []

    # is_approver: global admin OR a direct manager with reports of their
    # own - either way they can have leave requests awaiting their decision,
    # so both get the "pending approvals" notification below, scoped to
    # what they can actually see (notif.get_notifications' `is_admin` param
    # predates managers gaining this too; kept as-is to avoid touching its
    # own tests for what's just a value change here, not a behavior one).
    pending_count = 0
    caller_is_approver = is_approver(user)
    if caller_is_approver:
        try:
            pending = await zp.get_org_pending_leave_requests(access_token)
            pending_count = len(mcp_tools._scope_leave_requests_to_caller(pending, user))
        except zp.ZohoPeopleError:
            pending_count = 0

    items = await notif.get_notifications(
        zuid=user.zuid,
        access_token=access_token,
        erecno=erecno,
        holidays=holidays_result,
        is_admin=caller_is_approver,
        pending_count=pending_count,
    )
    return {"notifications": [asdict(n) for n in items], "count": len(items)}


@router.post("/notifications/{notification_id}/ack")
async def ack_notification(notification_id: str, user: CurrentUser = Depends(get_current_user)) -> dict:
    await notif.ack(user.zuid, notification_id)
    return {"status": "ok"}


# -- Admin: approvals, calendar, analytics, policy --------------------------

@router.get("/admin/leave-requests")
async def admin_leave_requests(
    user: CurrentUser = Depends(require_approver),
    status_filter: str = Query(default="pending", alias="status"),
) -> dict:
    access_token = await _access_token(user)
    try:
        if status_filter == "pending":
            return await mcp_tools._list_pending_leave_requests(access_token, user)
        records = await zp._forms_get_all_records(access_token, zp.LEAVE_FORM)
        parsed = [zp.leave_request_fields(r) for r in records]
        if status_filter != "all":
            parsed = [
                r for r in parsed
                if str(r.get("status") or "").strip().lower() == status_filter.strip().lower()
            ]
        named = mcp_tools._attach_employee_names(parsed)
        return {"requests": mcp_tools._scope_leave_requests_to_caller(named, user)}
    except zp.ZohoPeopleError as exc:
        raise _zoho_error(exc)


@router.post("/admin/leave-requests/{record_id}/approve")
async def admin_approve_leave(record_id: str, user: CurrentUser = Depends(require_approver)) -> dict:
    access_token = await _access_token(user)
    try:
        await mcp_tools._authorize_leave_action(access_token, record_id, user)
        result = await zp.approve_leave_request(access_token, record_id)
    except zp.ZohoPeopleError as exc:
        raise _zoho_error(exc)
    except ToolError as exc:
        raise HTTPException(status_code=403, detail=str(exc))
    await audit.record(user.email, "approve_leave", target=record_id, detail={"via": "dashboard", "role": user.role})
    return {"status": "approved", "result": result}


@router.post("/admin/leave-requests/{record_id}/reject")
async def admin_reject_leave(
    record_id: str, body: RejectLeaveRequest, user: CurrentUser = Depends(require_approver)
) -> dict:
    access_token = await _access_token(user)
    try:
        await mcp_tools._authorize_leave_action(access_token, record_id, user)
        result = await zp.reject_leave_request(access_token, record_id, body.comment)
    except zp.ZohoPeopleError as exc:
        raise _zoho_error(exc)
    except ToolError as exc:
        raise HTTPException(status_code=403, detail=str(exc))
    await audit.record(user.email, "reject_leave", target=record_id, detail={"via": "dashboard", "comment": body.comment, "role": user.role})
    return {"status": "rejected", "result": result}


@router.get("/admin/leave-calendar")
async def admin_leave_calendar(
    admin: CurrentUser = Depends(require_admin),
    from_: Optional[date] = Query(default=None, alias="from"),
    to: Optional[date] = Query(default=None),
) -> dict:
    today = date.today()
    from_date = from_ or today
    to_date = to or (today + timedelta(days=14))
    if to_date < from_date:
        raise HTTPException(status_code=400, detail="'to' cannot be before 'from'.")
    access_token = await _access_token(admin)
    try:
        records = await zp.get_org_leave_calendar(access_token, from_date, to_date)
    except zp.ZohoPeopleError as exc:
        raise _zoho_error(exc)
    return {"who_is_out": mcp_tools._attach_employee_names(records)}


@router.get("/admin/analytics")
async def admin_analytics(admin: CurrentUser = Depends(require_admin)) -> dict:
    access_token = await _access_token(admin)
    try:
        return await mcp_tools._get_hr_analytics_summary(access_token, admin)
    except zp.ZohoPeopleError as exc:
        raise _zoho_error(exc)


@router.get("/admin/zoho-connection-health")
async def zoho_connection_health(admin: CurrentUser = Depends(require_admin)) -> dict:
    """Admin-only, dashboard-only (deliberately never exposed to the chat
    agent - see AGENT_SYSTEM_PROMPT, which lists exactly which routes it may
    link to, and this isn't one of them). Surfaces what's otherwise only
    visible by reading server logs: whether the shared admin Zoho
    connection is even configured, whether it can currently mint an access
    token at all, and the most recent Zoho API error from either door into
    Zoho (chat's tools, or this router's own dashboard routes - see
    ZohoPeopleError's docstring in zoho_people_client.py).

    Deliberately does NOT attempt a real write to "test" write scopes -
    Zoho's read and write scopes are different grants, so a successful read
    wouldn't prove anything about write access, and there's no safe way to
    probe a write scope without actually writing something. If a manager
    reports a leave action failing, the "last Zoho API error" field below,
    together with docs/ZOHO_ADMIN_TOKEN_SETUP.md's Troubleshooting section,
    is the fastest way to confirm it's the known OAuth-scope gap (refresh
    token issued before write scopes existed) rather than something new.
    """
    configured = bool(ZOHO_ADMIN_REFRESH_TOKEN)
    connection_alive = False
    connection_error: Optional[str] = None
    if configured:
        try:
            await admin_connection.get_valid_access_token()
            connection_alive = True
        except AdminConnectionError as exc:
            connection_error = str(exc)
    else:
        connection_error = "ZOHO_ADMIN_REFRESH_TOKEN is not set - see docs/ZOHO_ADMIN_TOKEN_SETUP.md."

    return {
        "admin_connection_configured": configured,
        "admin_connection_alive": connection_alive,
        "admin_connection_error": connection_error,
        "configured_scopes": [s.strip() for s in ZOHO_SCOPES.split(",") if s.strip()],
        "configured_scopes_note": (
            "These are the scopes this app is set up to REQUEST on a fresh Zoho "
            "consent - not proof of what the current admin refresh token was "
            "actually GRANTED. Zoho fixes a token's scopes at issuance, so this "
            "list can look correct while write actions still fail with an "
            "'Invalid OAuth Scope' error if the token predates a scope change."
        ),
        "last_zoho_api_error": zp.get_last_error(),
    }


@router.get("/admin/leave-policy")
async def get_leave_policy(admin: CurrentUser = Depends(require_admin)) -> dict:
    entries = leave_policy_store.get_all()
    return {
        "policies": [
            {**asdict(entry), "projection": compute_next_accrual(entry)}
            for entry in entries.values()
        ]
    }


@router.put("/admin/leave-policy")
async def upsert_leave_policy(body: LeavePolicyEntryBody, admin: CurrentUser = Depends(require_admin)) -> dict:
    entry = LeavePolicyEntry(
        leave_type=body.leave_type,
        annual_entitlement=body.annual_entitlement,
        accrual_frequency=body.accrual_frequency,
        accrual_anchor_day=body.accrual_anchor_day,
    )
    try:
        await leave_policy_store.upsert(entry)
    except LeavePolicyError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    await audit.record(admin.email, "upsert_leave_policy", target=entry.leave_type, detail=asdict(entry))
    return {"status": "saved", "policy": asdict(entry)}


@router.delete("/admin/leave-policy/{leave_type}")
async def delete_leave_policy(leave_type: str, admin: CurrentUser = Depends(require_admin)) -> dict:
    await leave_policy_store.delete(leave_type)
    await audit.record(admin.email, "delete_leave_policy", target=leave_type)
    return {"status": "deleted"}


@router.get("/admin/audit-log")
async def get_audit_log(admin: CurrentUser = Depends(require_admin)) -> dict:
    entries = await audit.list_recent()
    return {"entries": [asdict(e) for e in entries]}
