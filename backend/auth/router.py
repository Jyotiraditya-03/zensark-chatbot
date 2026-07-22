# ============================================================
# auth/router.py - Login, callback, logout, current-user endpoints
#
#   GET  /auth/login     - redirect to Zoho for authentication
#   GET  /auth/callback  - Zoho redirects back here with a code
#   POST /auth/logout    - clear session + revoke stored Zoho tokens
#   GET  /auth/me         - current session's identity (401 if signed out)
# ============================================================

import secrets
import sys
from pathlib import Path

from fastapi import APIRouter, Depends, Query, Request, Response
from fastapi.responses import RedirectResponse
from rich.console import Console

sys.path.append(str(Path(__file__).parent.parent))
from config import FRONTEND_URL

from . import oauth
from .dependencies import CurrentUser, get_current_user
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
    token_vault.store(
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
    token_vault.clear(user.zuid)
    clear_session_cookie(response)
    return {"message": "Logged out."}


@router.get("/me")
async def me(user: CurrentUser = Depends(get_current_user)) -> dict:
    return {"email": user.email, "name": user.name, "role": user.role}
