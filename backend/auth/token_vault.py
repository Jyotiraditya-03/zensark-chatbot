# ============================================================
# auth/token_vault.py - Encrypted, in-memory Zoho token storage
#
# Per ADD §3/§11: refresh tokens are encrypted at rest and keyed by
# employee (ZUID). Storage is in-memory for this phase, matching the
# existing app's session-storage pattern (see `sessions` in api.py) —
# it does not survive a restart, which just means an employee logs in
# again. That's an accepted, documented limitation (README already
# carries the same caveat for chat sessions), not a data-loss risk,
# since Zoho remains the source of truth for the employee's own consent.
#
# Swapping this for a persistent store (SQLite/Redis) later is a
# drop-in replacement — nothing outside this module knows how it's
# backed.
# ============================================================

import sys
import time
from dataclasses import dataclass
from pathlib import Path
from threading import Lock
from typing import Dict, Optional

from cryptography.fernet import Fernet, InvalidToken

sys.path.append(str(Path(__file__).parent.parent))
from config import TOKEN_ENCRYPTION_KEY


class TokenVaultError(Exception):
    pass


if not TOKEN_ENCRYPTION_KEY:
    raise TokenVaultError(
        "TOKEN_ENCRYPTION_KEY is not set. Generate one with:\n"
        '  python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"'
    )

_fernet = Fernet(TOKEN_ENCRYPTION_KEY.encode())


@dataclass
class _Record:
    encrypted_refresh_token: bytes
    encrypted_access_token: bytes
    access_token_expires_at: float  # unix timestamp
    accounts_base_url: str  # this employee's Zoho data center — refresh
                             # calls must target the same one (see oauth.py)


class TokenVault:
    def __init__(self) -> None:
        self._store: Dict[str, _Record] = {}
        self._lock = Lock()

    def store(
        self,
        zuid: str,
        refresh_token: str,
        access_token: str,
        expires_in: int,
        accounts_base_url: str,
    ) -> None:
        record = _Record(
            encrypted_refresh_token=_fernet.encrypt(refresh_token.encode()),
            encrypted_access_token=_fernet.encrypt(access_token.encode()),
            # Refresh a little early (30s margin) rather than racing expiry.
            access_token_expires_at=time.time() + max(expires_in - 30, 0),
            accounts_base_url=accounts_base_url,
        )
        with self._lock:
            self._store[zuid] = record

    def get_accounts_base_url(self, zuid: str) -> Optional[str]:
        with self._lock:
            record = self._store.get(zuid)
        return record.accounts_base_url if record else None

    def update_access_token(self, zuid: str, access_token: str, expires_in: int) -> None:
        with self._lock:
            record = self._store.get(zuid)
            if record is None:
                raise TokenVaultError(f"No token record for {zuid}; store() must run first.")
            record.encrypted_access_token = _fernet.encrypt(access_token.encode())
            record.access_token_expires_at = time.time() + max(expires_in - 30, 0)

    def get_refresh_token(self, zuid: str) -> Optional[str]:
        with self._lock:
            record = self._store.get(zuid)
        if record is None:
            return None
        try:
            return _fernet.decrypt(record.encrypted_refresh_token).decode()
        except InvalidToken:
            return None

    def get_valid_access_token(self, zuid: str) -> Optional[str]:
        """Returns a cached access token only if it isn't near expiry.

        Callers should treat None as "refresh via oauth.refresh_access_token
        then call update_access_token" rather than an error.
        """
        with self._lock:
            record = self._store.get(zuid)
        if record is None or time.time() >= record.access_token_expires_at:
            return None
        try:
            return _fernet.decrypt(record.encrypted_access_token).decode()
        except InvalidToken:
            return None

    def clear(self, zuid: str) -> None:
        with self._lock:
            self._store.pop(zuid, None)


# Singleton, mirroring the existing `sessions` dict pattern in api.py.
token_vault = TokenVault()
