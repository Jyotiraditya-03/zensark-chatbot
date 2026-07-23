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
from auth.dependencies import CurrentUser
from auth.token_vault import token_vault
from config import ZOHO_ACCOUNTS_BASE_URL


class IdentityError(Exception):
    pass


async def get_access_token_for(user: CurrentUser) -> str:
    """Valid Zoho access token for this session's own employee, refreshing if needed."""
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

    token_vault.update_access_token(user.zuid, tokens.access_token, tokens.expires_in)
    return tokens.access_token
