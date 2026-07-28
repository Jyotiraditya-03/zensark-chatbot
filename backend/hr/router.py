# ============================================================
# hr/router.py - The dashboard's real API (Phase 7)
#
#   Employee-level (GET /hr/leave/*, /hr/holidays, /hr/directory,
#   /hr/attendance*, /hr/notifications*) - Depends(get_current_user), same
#   as every other employee-level endpoint in this app.
#
#   Admin-only (/hr/admin/*) - Depends(require_admin), same gate as
#   /upload-documents etc.
#
# Deliberately reuses the SAME handler functions the chat's MCP tools call
# (mcp_server/tools.py) rather than duplicating business logic - the
# dashboard and the chat are two doors into the same functions. Employee
# writes (apply/cancel leave, regularize attendance) are dashboard-only,
# since dispatcher.py's chat path calls a tool with zero arguments and
# multi-field writes belong to typed REST endpoints/forms, not chat
# free-text parsing. Admin chat DOES get one write action (approve/reject a
# named pending request, Phase 8) - see router/intent_classifier.py's
# ADMIN_APPROVE_LEAVE/ADMIN_REJECT_LEAVE intents - because "which request"
# is a much more tractable extraction than several free-form fields.
# Every write here (dashboard or chat) is audit-logged (hr/audit.py).
# ============================================================

import sys
from dataclasses import asdict
from datetime import date, timedelta
from pathlib import Path
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field

sys.path.append(str(Path(__file__).parent.parent))
from auth.dependencies import CurrentUser, get_current_user, require_admin
from auth.directory import employee_directory
from mcp_server import tools as mcp_tools
from mcp_server import zoho_people_client as zp
from mcp_server.identity import IdentityError, get_access_token_for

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
        result = await zp.cancel_leave_request(access_token, record_id)
    except zp.ZohoPeopleError as exc:
        raise _zoho_error(exc)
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

    pending_count = 0
    if user.role == "admin":
        try:
            pending = await zp.get_org_pending_leave_requests(access_token)
            pending_count = len(pending)
        except zp.ZohoPeopleError:
            pending_count = 0

    items = await notif.get_notifications(
        zuid=user.zuid,
        access_token=access_token,
        erecno=erecno,
        holidays=holidays_result,
        is_admin=(user.role == "admin"),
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
    admin: CurrentUser = Depends(require_admin),
    status_filter: str = Query(default="pending", alias="status"),
) -> dict:
    access_token = await _access_token(admin)
    try:
        if status_filter == "pending":
            return await mcp_tools._list_pending_leave_requests(access_token, admin)
        records = await zp._forms_get_all_records(access_token, zp.LEAVE_FORM)
        parsed = [zp.leave_request_fields(r) for r in records]
        if status_filter != "all":
            parsed = [
                r for r in parsed
                if str(r.get("status") or "").strip().lower() == status_filter.strip().lower()
            ]
        return {"requests": mcp_tools._attach_employee_names(parsed)}
    except zp.ZohoPeopleError as exc:
        raise _zoho_error(exc)


@router.post("/admin/leave-requests/{record_id}/approve")
async def admin_approve_leave(record_id: str, admin: CurrentUser = Depends(require_admin)) -> dict:
    access_token = await _access_token(admin)
    try:
        result = await zp.approve_leave_request(access_token, record_id)
    except zp.ZohoPeopleError as exc:
        raise _zoho_error(exc)
    await audit.record(admin.email, "approve_leave", target=record_id, detail={"via": "dashboard"})
    return {"status": "approved", "result": result}


@router.post("/admin/leave-requests/{record_id}/reject")
async def admin_reject_leave(
    record_id: str, body: RejectLeaveRequest, admin: CurrentUser = Depends(require_admin)
) -> dict:
    access_token = await _access_token(admin)
    try:
        result = await zp.reject_leave_request(access_token, record_id, body.comment)
    except zp.ZohoPeopleError as exc:
        raise _zoho_error(exc)
    await audit.record(admin.email, "reject_leave", target=record_id, detail={"via": "dashboard", "comment": body.comment})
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
