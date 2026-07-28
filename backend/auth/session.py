# ============================================================
# auth/session.py - Backend-issued session cookie
#
# Per ADD §3/§8: the browser only ever holds an opaque, signed,
# httpOnly session token — never a Zoho access/refresh token. The
# session is a stateless signed JWT (no server-side session-id lookup
# needed for validation), separate from the Token Vault, which holds
# the actual Zoho credentials server-side.
# ============================================================

import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

import jwt
from fastapi import Request, Response

sys.path.append(str(Path(__file__).parent.parent))
from config import SESSION_SECRET_KEY, SESSION_TTL_MINUTES, SESSION_COOKIE_SECURE

if not SESSION_SECRET_KEY:
    raise RuntimeError(
        "SESSION_SECRET_KEY is not set. Generate one with:\n"
        '  python -c "import secrets; print(secrets.token_urlsafe(32))"'
    )

SESSION_COOKIE_NAME = "zsk_session"
OAUTH_STATE_COOKIE_NAME = "zsk_oauth_state"
_ALGO = "HS256"

# Renew the cookie once less than half its TTL remains, so an active
# employee is never logged out mid-session (ADD §8: "sliding renewal").
_RENEW_THRESHOLD_SECONDS = (SESSION_TTL_MINUTES * 60) // 2


@dataclass
class SessionClaims:
    zuid: str
    email: str
    name: str
    role: str
    exp: int
    auth_method: str = "zoho_oauth"


def create_session_token(
    zuid: str, email: str, name: str, role: str, auth_method: str = "zoho_oauth"
) -> str:
    now = int(time.time())
    payload = {
        "sub": zuid,
        "email": email,
        "name": name,
        "role": role,
        "auth_method": auth_method,
        "iat": now,
        "exp": now + SESSION_TTL_MINUTES * 60,
    }
    return jwt.encode(payload, SESSION_SECRET_KEY, algorithm=_ALGO)


def decode_session_token(token: str) -> Optional[SessionClaims]:
    try:
        payload = jwt.decode(token, SESSION_SECRET_KEY, algorithms=[_ALGO])
    except jwt.PyJWTError:
        return None
    return SessionClaims(
        zuid=payload["sub"],
        email=payload["email"],
        name=payload["name"],
        role=payload["role"],
        exp=payload["exp"],
        # Backward-compatible with cookies issued before Phase 6 - they're
        # all Zoho OAuth logins, and the field simply won't be present yet.
        auth_method=payload.get("auth_method", "zoho_oauth"),
    )


def needs_renewal(claims: SessionClaims) -> bool:
    return (claims.exp - int(time.time())) < _RENEW_THRESHOLD_SECONDS


def set_session_cookie(response: Response, token: str) -> None:
    response.set_cookie(
        key=SESSION_COOKIE_NAME,
        value=token,
        max_age=SESSION_TTL_MINUTES * 60,
        httponly=True,
        secure=SESSION_COOKIE_SECURE,
        samesite="lax",
        path="/",
    )


def clear_session_cookie(response: Response) -> None:
    response.delete_cookie(key=SESSION_COOKIE_NAME, path="/")


def set_oauth_state_cookie(response: Response, state: str) -> None:
    response.set_cookie(
        key=OAUTH_STATE_COOKIE_NAME,
        value=state,
        max_age=5 * 60,  # login round-trip should complete in minutes, not hours
        httponly=True,
        secure=SESSION_COOKIE_SECURE,
        samesite="lax",
        path="/auth",
    )


def read_oauth_state_cookie(request: Request) -> Optional[str]:
    return request.cookies.get(OAUTH_STATE_COOKIE_NAME)


def clear_oauth_state_cookie(response: Response) -> None:
    response.delete_cookie(key=OAUTH_STATE_COOKIE_NAME, path="/auth")
