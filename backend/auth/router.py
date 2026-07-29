# ============================================================
# auth/router.py - Login, callback, logout, current-user endpoints
#
#   GET  /auth/login              - redirect to Zoho for authentication
#   GET  /auth/callback           - Zoho redirects back here with a code
#   POST /auth/logout             - clear session + revoke stored Zoho tokens
#   GET  /auth/me                 - current session's identity (401 if signed out)
#   GET  /auth/config             - which login methods are enabled (Phase 6)
#   POST /auth/internal/claim     - first-time chatbot-only password setup
#   POST /auth/internal/login     - internal email+password login
#   POST /auth/internal/sync-directory - admin-triggered directory resync
# ============================================================

import secrets
import sys
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, Field
from rich.console import Console

sys.path.append(str(Path(__file__).parent.parent))
from config import ENABLE_INTERNAL_LOGIN, FRONTEND_URL

from . import oauth
from .accounts import AccountError, internal_accounts
from .admin_connection import AdminConnectionError
from .dependencies import CurrentUser, get_current_user, is_approver, require_admin
from .directory import employee_directory
from .roles import resolve_role
from .session import (
    clear_oauth_state_cookie,
    clear_session_cookie,
    create_session_token,
    read_oauth_state_cookie,
    set_oauth_state_cookie,
    set_session_cookie,
)
from .token_vault import token_vault

console = Console()
router = APIRouter(prefix="/auth", tags=["Auth"])


@router.get("/login")
async def login() -> RedirectResponse:
    state = secrets.token_urlsafe(24)
    url = oauth.get_authorization_url(state)
    resp = RedirectResponse(url, status_code=302)
    set_oauth_state_cookie(resp, state)
    return resp


@router.get("/callback")
async def callback(
    request: Request,
    code: str = "",
    state: str = "",
    error: str = "",
    accounts_server: str = Query(default="", alias="accounts-server"),
) -> RedirectResponse:
    def fail(reason: str) -> RedirectResponse:
        console.print(f"[red][auth] callback failed: {reason}[/red]")
        resp = RedirectResponse(f"{FRONTEND_URL}/?auth_error={reason}", status_code=302)
        clear_oauth_state_cookie(resp)
        return resp

    if error:
        return fail("access_denied")

    expected_state = read_oauth_state_cookie(request)
    if not state or not expected_state or not secrets.compare_digest(state, expected_state):
        return fail("state_mismatch")

    if not code:
        return fail("missing_code")

    # Zoho's authorize step always redirects to ZOHO_ACCOUNTS_BASE_URL, but
    # the account itself may live on a different data center — Zoho tells us
    # via this param, and the token/userinfo calls must target it specifically
    # or they fail with invalid_client for accounts outside the default DC.
    dc_base_url = f"https://{accounts_server}" if accounts_server and "://" not in accounts_server else accounts_server or None

    try:
        tokens = await oauth.exchange_code(code, accounts_base_url=dc_base_url)
        user_info = await oauth.fetch_user_info(tokens.access_token, accounts_base_url=dc_base_url)
    except oauth.ZohoOAuthError as exc:
        console.print(f"[red][auth] Zoho OAuth error: {exc}[/red]")
        return fail("zoho_error")

    if not tokens.refresh_token:
        # Shouldn't happen given access_type=offline + prompt=consent, but
        # fail loudly rather than silently proceeding without one — Phase 3's
        # MCP calls will need it.
        console.print("[yellow][auth] Warning: no refresh_token returned by Zoho.[/yellow]")

    role = resolve_role(user_info.email)
    await token_vault.store(
        zuid=user_info.zuid,
        refresh_token=tokens.refresh_token or "",
        access_token=tokens.access_token,
        expires_in=tokens.expires_in,
        accounts_base_url=dc_base_url or oauth.ZOHO_ACCOUNTS_BASE_URL,
    )

    session_token = create_session_token(
        zuid=user_info.zuid, email=user_info.email, name=user_info.display_name, role=role,
    )

    console.print(f"[green][auth] Login OK: {user_info.email} (role={role})[/green]")

    resp = RedirectResponse(FRONTEND_URL, status_code=302)
    set_session_cookie(resp, session_token)
    clear_oauth_state_cookie(resp)
    return resp


@router.post("/logout")
async def logout(response: Response, user: CurrentUser = Depends(get_current_user)) -> dict:
    await token_vault.clear(user.zuid)
    clear_session_cookie(response)
    return {"message": "Logged out."}


@router.get("/me")
async def me(user: CurrentUser = Depends(get_current_user)) -> dict:
    # can_approve: admin, or a manager with at least one direct report (see
    # auth/dependencies.is_approver) - lets the frontend show the Approvals
    # nav item to managers too, not just admins.
    return {"email": user.email, "name": user.name, "role": user.role, "can_approve": is_approver(user)}


# -- Internal (chatbot-only) login - Phase 6 -----------------------------

@router.get("/config")
async def auth_config() -> dict:
    """Lets the frontend decide which login option(s) to show."""
    return {"internal_login_enabled": ENABLE_INTERNAL_LOGIN}


class ClaimRequest(BaseModel):
    email: str = Field(..., min_length=3, max_length=254)
    password: str = Field(..., min_length=1, max_length=200)


class InternalLoginRequest(BaseModel):
    email: str = Field(..., min_length=3, max_length=254)
    password: str = Field(..., min_length=1, max_length=200)


def _require_internal_login_enabled() -> None:
    if not ENABLE_INTERNAL_LOGIN:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Not found.")


def _issue_internal_session(response: Response, email: str) -> dict:
    entry = employee_directory.lookup(email)
    if entry is None:
        # Directory sync ran after claim/login validated the email but the
        # entry has since disappeared (e.g. re-sync race, employee removed
        # from Zoho) - fail closed rather than issue a session with no
        # backing employee record.
        raise HTTPException(status_code=502, detail="Could not resolve your employee record. Please try again.")

    name = f"{entry.first_name or ''} {entry.last_name or ''}".strip() or entry.email
    role = resolve_role(entry.email)
    session_token = create_session_token(
        zuid=entry.erecno, email=entry.email, name=name, role=role, auth_method="internal",
    )
    set_session_cookie(response, session_token)
    console.print(f"[green][auth] Internal login OK: {entry.email} (role={role})[/green]")
    return {"email": entry.email, "name": name, "role": role}


@router.post("/internal/claim")
async def internal_claim(body: ClaimRequest, response: Response) -> dict:
    """First-time setup: create a chatbot-only password for a real,
    directory-listed employee. Not their Zoho account password - see
    config.ENABLE_INTERNAL_LOGIN's docstring for why."""
    _require_internal_login_enabled()

    email = body.email.strip().lower()
    entry = employee_directory.lookup(email)
    if entry is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="This email isn't in the employee directory. Contact your admin if this seems wrong.",
        )

    try:
        await internal_accounts.claim(email, body.password)
    except AccountError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))

    return _issue_internal_session(response, email)


@router.post("/internal/login")
async def internal_login(body: InternalLoginRequest, response: Response) -> dict:
    _require_internal_login_enabled()

    email = body.email.strip().lower()
    if not internal_accounts.verify(email, body.password):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid email or password.")

    return _issue_internal_session(response, email)


@router.post("/internal/sync-directory")
async def internal_sync_directory(admin: CurrentUser = Depends(require_admin)) -> dict:
    """Admin-triggered resync (also runs automatically on a timer - see
    api.py's lifespan) - useful right after the admin connection is first
    configured, without waiting for the next scheduled sync."""
    try:
        count = await employee_directory.sync()
    except AdminConnectionError as exc:
        raise HTTPException(status_code=502, detail=str(exc))
    return {"synced": count}
