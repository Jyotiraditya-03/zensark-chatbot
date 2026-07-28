# ============================================================
# auth/token_vault.py - Encrypted Zoho token storage
#
# Per ADD §3/§11: refresh tokens are encrypted at rest and keyed by
# employee (ZUID). Phase 8: backed by Postgres (db.py) instead of pure
# in-memory - a restart no longer forces every employee to re-authenticate
# via Zoho OAuth. Reads stay synchronous, served from the in-memory cache
# (hydrated from the DB once at startup); only writes are async and write
# through to the DB after updating the cache - see db.py's module docstring
# for why this cache-aside shape was chosen over "every read hits the DB."
# ============================================================

import sys
import time
from dataclasses import dataclass
from pathlib import Path
from threading import Lock
from typing import Dict, Optional

from cryptography.fernet import Fernet, InvalidToken

sys.path.append(str(Path(__file__).parent.parent))
import db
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

    async def hydrate(self) -> None:
        """Loads every row from Postgres into the in-memory cache - called
        once from api.py's lifespan startup, after db.init_pool()."""
        rows = await db.fetch(
            "SELECT zuid, encrypted_refresh_token, encrypted_access_token, "
            "access_token_expires_at, accounts_base_url FROM token_vault"
        )
        with self._lock:
            for row in rows:
                self._store[row["zuid"]] = _Record(
                    encrypted_refresh_token=row["encrypted_refresh_token"].encode(),
                    encrypted_access_token=row["encrypted_access_token"].encode(),
                    access_token_expires_at=row["access_token_expires_at"],
                    accounts_base_url=row["accounts_base_url"],
                )

    async def store(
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
        await db.execute(
            """
            INSERT INTO token_vault
                (zuid, encrypted_refresh_token, encrypted_access_token, access_token_expires_at, accounts_base_url, updated_at)
            VALUES ($1, $2, $3, $4, $5, now())
            ON CONFLICT (zuid) DO UPDATE SET
                encrypted_refresh_token = EXCLUDED.encrypted_refresh_token,
                encrypted_access_token = EXCLUDED.encrypted_access_token,
                access_token_expires_at = EXCLUDED.access_token_expires_at,
                accounts_base_url = EXCLUDED.accounts_base_url,
                updated_at = now()
            """,
            zuid,
            record.encrypted_refresh_token.decode(),
            record.encrypted_access_token.decode(),
            record.access_token_expires_at,
            accounts_base_url,
        )

    def get_accounts_base_url(self, zuid: str) -> Optional[str]:
        with self._lock:
            record = self._store.get(zuid)
        return record.accounts_base_url if record else None

    async def update_access_token(self, zuid: str, access_token: str, expires_in: int) -> None:
        with self._lock:
            record = self._store.get(zuid)
            if record is None:
                raise TokenVaultError(f"No token record for {zuid}; store() must run first.")
            record.encrypted_access_token = _fernet.encrypt(access_token.encode())
            record.access_token_expires_at = time.time() + max(expires_in - 30, 0)
            encrypted_access_token = record.encrypted_access_token
            expires_at = record.access_token_expires_at
        await db.execute(
            "UPDATE token_vault SET encrypted_access_token = $2, access_token_expires_at = $3, updated_at = now() WHERE zuid = $1",
            zuid,
            encrypted_access_token.decode(),
            expires_at,
        )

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

    async def clear(self, zuid: str) -> None:
        with self._lock:
            self._store.pop(zuid, None)
        await db.execute("DELETE FROM token_vault WHERE zuid = $1", zuid)


# Singleton, mirroring the existing `sessions` dict pattern in api.py.
token_vault = TokenVault()
