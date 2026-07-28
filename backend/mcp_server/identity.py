# ============================================================
# mcp_server/identity.py - Resolve a valid Zoho access token for a tool call
#
# Reuses Phase 2's Token Vault + OAuth refresh flow rather than duplicating
# token handling here. This is the one place MCP tool calls touch identity —
# every tool handler receives an access_token, never a zuid/email it could
# use to look up someone else.
# ============================================================

import sys
from pathlib import Path

sys.path.append(str(Path(__file__).parent.parent))
from auth import oauth
from auth.admin_connection import AdminConnectionError, admin_connection
from auth.dependencies import CurrentUser
from auth.token_vault import token_vault
from config import ZOHO_ACCOUNTS_BASE_URL, ZOHO_ADMIN_REFRESH_TOKEN


class IdentityError(Exception):
    pass


async def get_access_token_for(user: CurrentUser) -> str:
    """Valid Zoho access token to act on this session's own employee data.

    Prefers the org-wide admin connection whenever it's configured,
    regardless of how the session authenticated - confirmed empirically
    (2026-07) that a regular employee's own personal Zoho access token can
    be rejected by Zoho People's Forms API (used by every MCP tool here)
    even for a self-scoped search of their own record, apparently gated by
    Zoho People's *internal* permission system rather than the OAuth
    scopes actually granted. The admin connection doesn't have that
    problem. This never widens what a caller can see: every call site
    still filters to the caller's own email/erecno explicitly (see
    mcp_server/tools.py and zoho_people_client.py) - only WHOSE credential
    does the asking changes, never WHOSE data comes back.

    Falls back to the employee's own per-user Token Vault token only if no
    admin connection is configured at all (e.g. Phase 6 not set up yet) -
    preserves the original Phase 2/3 behavior for deployments that never
    opt into the admin connection.
    """
    if ZOHO_ADMIN_REFRESH_TOKEN:
        try:
            return await admin_connection.get_valid_access_token()
        except AdminConnectionError as exc:
            raise IdentityError(str(exc)) from exc

    if user.auth_method == "internal":
        raise IdentityError(
            "Internal login requires the admin Zoho connection to be configured — please sign in again."
        )

    token = token_vault.get_valid_access_token(user.zuid)
    if token:
        return token

    refresh_token = token_vault.get_refresh_token(user.zuid)
    if not refresh_token:
        raise IdentityError("No stored Zoho credentials for this session — please sign in again.")

    accounts_base_url = token_vault.get_accounts_base_url(user.zuid) or ZOHO_ACCOUNTS_BASE_URL
    try:
        tokens = await oauth.refresh_access_token(refresh_token, accounts_base_url=accounts_base_url)
    except oauth.ZohoOAuthError as exc:
        raise IdentityError(f"Could not refresh Zoho session: {exc}") from exc

    await token_vault.update_access_token(user.zuid, tokens.access_token, tokens.expires_in)
    return tokens.access_token
