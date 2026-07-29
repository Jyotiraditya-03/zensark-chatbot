# ============================================================
# auth/dependencies.py - FastAPI auth dependencies
#
# get_current_user  -> 401 if no valid session (use on any employee-level
#                       protected route)
# require_admin     -> 401 if no session, 403 if session role != admin
#                       (use on document/KB management routes)
# require_approver  -> 401 if no session, 403 unless admin OR a manager
#                       with at least one direct report (use on leave-
#                       approval routes only - see is_approver below)
#
# Role is re-derived from the signed session on every call (ADD §4/§11
# — "re-checked every request", never trusted from a client-supplied
# value elsewhere in the request).
# ============================================================

from dataclasses import dataclass

from fastapi import Depends, HTTPException, Request, Response, status

from .directory import employee_directory
from .session import (
    SESSION_COOKIE_NAME,
    decode_session_token,
    needs_renewal,
    create_session_token,
    set_session_cookie,
)
from .roles import ROLE_ADMIN


@dataclass
class CurrentUser:
    zuid: str
    email: str
    name: str
    role: str
    # "zoho_oauth" (default, Phase 2) or "internal" (Phase 6) - decides
    # which identity path mcp_server/identity.py uses to reach Zoho data.
    auth_method: str = "zoho_oauth"


async def get_current_user(request: Request, response: Response) -> CurrentUser:
    token = request.cookies.get(SESSION_COOKIE_NAME)
    if not token:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Not signed in.")

    claims = decode_session_token(token)
    if claims is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Session expired or invalid — please sign in again.",
        )

    # Sliding renewal: an active employee shouldn't be logged out mid-task.
    if needs_renewal(claims):
        new_token = create_session_token(
            claims.zuid, claims.email, claims.name, claims.role, claims.auth_method
        )
        set_session_cookie(response, new_token)

    return CurrentUser(
        zuid=claims.zuid, email=claims.email, name=claims.name, role=claims.role,
        auth_method=claims.auth_method,
    )


async def require_admin(user: CurrentUser = Depends(get_current_user)) -> CurrentUser:
    if user.role != ROLE_ADMIN:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Admin access required.",
        )
    return user


def is_approver(user: CurrentUser) -> bool:
    """True for a global admin, or an employee who is at least one other
    employee's reporting manager (live org-chart data from the synced
    directory, never a static allowlist - see EmployeeDirectory.is_manager).
    "Manager" is deliberately not a third value of `role`: it can change any
    time the org chart does, so it's re-checked against the directory cache
    on every call rather than baked into the signed session at login."""
    return user.role == ROLE_ADMIN or employee_directory.is_manager(user.email)


async def require_approver(user: CurrentUser = Depends(get_current_user)) -> CurrentUser:
    if not is_approver(user):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Approver access required.",
        )
    return user
