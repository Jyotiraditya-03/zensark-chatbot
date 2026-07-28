# ============================================================
# auth/oauth.py - Zoho OAuth 2.0 client
#
# Implements the Authorization Code flow against Zoho's documented
# server-based-app endpoints:
#   https://www.zoho.com/accounts/protocol/oauth/web-apps/authorization.html
#   https://www.zoho.com/accounts/protocol/oauth/web-apps/access-token.html
#
# No PKCE: Zoho's documented server-app flow does not list
# code_challenge/code_challenge_method support, and this is a confidential
# client (client_secret stays server-side) — state-based CSRF protection
# is used instead (see auth/session.py). See the Phase 2 rollout notes for
# the full rationale.
# ============================================================

import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Optional
from urllib.parse import urlencode

import httpx

sys.path.append(str(Path(__file__).parent.parent))
from config import (
    ZOHO_ACCOUNTS_BASE_URL,
    ZOHO_CLIENT_ID,
    ZOHO_CLIENT_SECRET,
    ZOHO_REDIRECT_URI,
    ZOHO_SCOPES,
)


class ZohoOAuthError(Exception):
    """Raised for any failure talking to Zoho's OAuth endpoints."""


@dataclass
class ZohoTokenResponse:
    access_token: str
    refresh_token: Optional[str]
    expires_in: int  # seconds


@dataclass
class ZohoUserInfo:
    zuid: str
    email: str
    display_name: str


def get_authorization_url(state: str) -> str:
    """Build the /oauth/v2/auth redirect URL for step 1 of the login flow."""
    if not ZOHO_CLIENT_ID:
        raise ZohoOAuthError("ZOHO_CLIENT_ID is not configured.")

    params = {
        "client_id": ZOHO_CLIENT_ID,
        "response_type": "code",
        "redirect_uri": ZOHO_REDIRECT_URI,
        "scope": ZOHO_SCOPES,
        "access_type": "offline",   # required to receive a refresh_token
        "prompt": "consent",        # force consent so a refresh_token is
                                     # re-issued even on repeat logins
        "state": state,
    }
    return f"{ZOHO_ACCOUNTS_BASE_URL}/oauth/v2/auth?{urlencode(params)}"


async def exchange_code(code: str, accounts_base_url: Optional[str] = None) -> ZohoTokenResponse:
    """Step 2: trade a single-use authorization code for tokens.

    Zoho's authorize redirect (step 1) always goes to ZOHO_ACCOUNTS_BASE_URL,
    but the actual token/userinfo endpoints for a given account live on
    whichever data center that account is registered in (.com/.in/.eu/...).
    Zoho tells us which one via the `accounts-server` param it appends to
    the /auth/callback redirect — pass that through here rather than
    assuming every employee is on the same DC as the configured default,
    or the exchange fails with `invalid_client` for accounts on another DC.
    """
    if not (ZOHO_CLIENT_ID and ZOHO_CLIENT_SECRET):
        raise ZohoOAuthError("ZOHO_CLIENT_ID / ZOHO_CLIENT_SECRET are not configured.")

    base_url = accounts_base_url or ZOHO_ACCOUNTS_BASE_URL
    params = {
        "client_id": ZOHO_CLIENT_ID,
        "client_secret": ZOHO_CLIENT_SECRET,
        "grant_type": "authorization_code",
        "code": code,
        "redirect_uri": ZOHO_REDIRECT_URI,
    }
    async with httpx.AsyncClient(timeout=10.0) as client:
        resp = await client.post(f"{base_url}/oauth/v2/token", params=params)

    data = resp.json()
    if "access_token" not in data:
        raise ZohoOAuthError(f"Token exchange failed: {data.get('error', data)}")

    return ZohoTokenResponse(
        access_token=data["access_token"],
        refresh_token=data.get("refresh_token"),
        expires_in=int(data.get("expires_in", 3600)),
    )


async def refresh_access_token(
    refresh_token: str,
    accounts_base_url: Optional[str] = None,
    client_id: Optional[str] = None,
    client_secret: Optional[str] = None,
) -> ZohoTokenResponse:
    """Use a stored refresh_token to mint a new access_token.

    Zoho does not return a new refresh_token here — the original keeps
    working until revoked. Must hit the same data center the refresh_token
    was issued from (see exchange_code).

    client_id/client_secret default to this app's own Server-based
    Application (ZOHO_CLIENT_ID/SECRET, used for employee login) - but a
    refresh_token is only valid against the exact client that issued it,
    so callers refreshing a token minted by a *different* registered app
    (e.g. auth/admin_connection.py's Self Client) must pass that app's own
    credentials explicitly, or Zoho rejects the refresh.
    """
    base_url = accounts_base_url or ZOHO_ACCOUNTS_BASE_URL
    params = {
        "client_id": client_id or ZOHO_CLIENT_ID,
        "client_secret": client_secret or ZOHO_CLIENT_SECRET,
        "grant_type": "refresh_token",
        "refresh_token": refresh_token,
    }
    async with httpx.AsyncClient(timeout=10.0) as client:
        resp = await client.post(f"{base_url}/oauth/v2/token", params=params)

    data = resp.json()
    if "access_token" not in data:
        raise ZohoOAuthError(f"Token refresh failed: {data.get('error', data)}")

    return ZohoTokenResponse(
        access_token=data["access_token"],
        refresh_token=None,
        expires_in=int(data.get("expires_in", 3600)),
    )


async def fetch_user_info(access_token: str, accounts_base_url: Optional[str] = None) -> ZohoUserInfo:
    """Resolve identity via GET /oauth/user/info (needs AaaServer.profile.READ)."""
    base_url = accounts_base_url or ZOHO_ACCOUNTS_BASE_URL
    headers = {"Authorization": f"Zoho-oauthtoken {access_token}"}
    async with httpx.AsyncClient(timeout=10.0) as client:
        resp = await client.get(f"{base_url}/oauth/user/info", headers=headers)

    if resp.status_code != 200:
        raise ZohoOAuthError(f"user/info fetch failed: HTTP {resp.status_code} {resp.text}")

    data = resp.json()

    # Field casing isn't fully pinned down in Zoho's public docs — accept
    # the common variants seen across Zoho API versions rather than assume
    # one exact shape. Verify against a real response during local testing
    # (the /auth/callback handler logs the raw payload at DEBUG level).
    zuid = str(data.get("ZUID") or data.get("zuid") or "")
    email = data.get("Email") or data.get("email") or data.get("EmailId") or data.get("email_id")
    display_name = (
        data.get("Display_Name")
        or data.get("display_name")
        or " ".join(filter(None, [data.get("First_Name"), data.get("Last_Name")])).strip()
        or email
    )

    if not zuid or not email:
        raise ZohoOAuthError(
            f"user/info response missing ZUID or email — got keys: {list(data.keys())}"
        )

    return ZohoUserInfo(zuid=zuid, email=email.lower(), display_name=display_name or email)
