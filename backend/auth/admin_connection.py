# ============================================================
# auth/admin_connection.py - The single privileged Zoho connection
#
# Backs internal-login sessions (Phase 6): unlike the per-employee Token
# Vault, there is exactly one of these for the whole org, sourced from
# ZOHO_ADMIN_REFRESH_TOKEN (see docs/ZOHO_ADMIN_TOKEN_SETUP.md) rather than
# a login flow. Used for two things only:
#   1. Employee directory sync (auth/directory.py)
#   2. MCP tool calls made by internal-login sessions (mcp_server/identity.py)
#
# Encrypted at rest with the same Fernet key as the per-employee Token
# Vault - if that key is ever compromised both are compromised together,
# which is the correct blast radius (one key protects "all Zoho access
# this app can perform", not per-record).
# ============================================================

import sys
import time
from dataclasses import dataclass
from pathlib import Path
from threading import Lock
from typing import Optional

from cryptography.fernet import Fernet, InvalidToken

sys.path.append(str(Path(__file__).parent.parent))
from config import (
    TOKEN_ENCRYPTION_KEY,
    ZOHO_ADMIN_ACCOUNTS_BASE_URL,
    ZOHO_ADMIN_CLIENT_ID,
    ZOHO_ADMIN_CLIENT_SECRET,
    ZOHO_ADMIN_REFRESH_TOKEN,
)

from . import oauth


class AdminConnectionError(Exception):
    pass


_fernet = Fernet(TOKEN_ENCRYPTION_KEY.encode())


@dataclass
class _AdminRecord:
    encrypted_access_token: bytes
    access_token_expires_at: float


class AdminConnection:
    """Single-slot equivalent of TokenVault, keyed by nothing (there's only one)."""

    def __init__(self) -> None:
        self._record: Optional[_AdminRecord] = None
        self._lock = Lock()

    def _cached_access_token(self) -> Optional[str]:
        with self._lock:
            record = self._record
        if record is None or time.time() >= record.access_token_expires_at:
            return None
        try:
            return _fernet.decrypt(record.encrypted_access_token).decode()
        except InvalidToken:
            return None

    def _store(self, access_token: str, expires_in: int) -> None:
        record = _AdminRecord(
            encrypted_access_token=_fernet.encrypt(access_token.encode()),
            access_token_expires_at=time.time() + max(expires_in - 30, 0),
        )
        with self._lock:
            self._record = record

    async def get_valid_access_token(self) -> str:
        """Valid Zoho access token for the org-wide admin connection, refreshing if needed."""
        if not ZOHO_ADMIN_REFRESH_TOKEN:
            raise AdminConnectionError(
                "ZOHO_ADMIN_REFRESH_TOKEN is not configured - internal login cannot fetch "
                "Zoho data until the one-time admin connection is set up "
                "(see docs/ZOHO_ADMIN_TOKEN_SETUP.md)."
            )

        cached = self._cached_access_token()
        if cached:
            return cached

        try:
            tokens = await oauth.refresh_access_token(
                ZOHO_ADMIN_REFRESH_TOKEN,
                accounts_base_url=ZOHO_ADMIN_ACCOUNTS_BASE_URL,
                client_id=ZOHO_ADMIN_CLIENT_ID or None,
                client_secret=ZOHO_ADMIN_CLIENT_SECRET or None,
            )
        except oauth.ZohoOAuthError as exc:
            raise AdminConnectionError(f"Could not refresh the admin Zoho connection: {exc}") from exc

        self._store(tokens.access_token, tokens.expires_in)
        return tokens.access_token


# Singleton, mirroring token_vault's pattern.
admin_connection = AdminConnection()
