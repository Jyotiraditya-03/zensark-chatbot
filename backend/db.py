# ============================================================
# db.py - Postgres connection pool + schema bootstrap (Phase 8)
#
# Thin and generic on purpose: fetchrow/fetch/execute are the only surface
# every domain module (auth/token_vault.py, auth/accounts.py,
# auth/directory.py, hr/leave_policy.py, hr/notifications.py, hr/audit.py)
# talks to - SQL strings live in those modules, not here, so this file
# doesn't need to know what any of them store. Tests monkeypatch these three
# functions directly (matching this codebase's existing no-mocking-library,
# fake-function test style), so no real Postgres is needed to run the unit
# suite - see e.g. backend/tests/test_admin_connection.py for the existing
# monkeypatch-a-module-function convention this follows.
#
# Cache-aside, not "every read hits the DB": each domain module keeps its
# existing in-memory dict as the read path (unchanged, still synchronous)
# and this module is only what durably backs writes + startup hydration.
#
# The DATABASE_URL check is deliberately lazy (inside init_pool(), not at
# import time) - unlike TOKEN_ENCRYPTION_KEY's eager check in token_vault.py,
# this module is imported transitively by nearly every test file, and a
# real Postgres/DATABASE_URL shouldn't be a precondition for running the
# unit suite. It still fails loudly, just at actual startup instead of at
# import time.
# ============================================================

import sys
from pathlib import Path
from typing import Any, List, Optional

import asyncpg

sys.path.append(str(Path(__file__).parent))
from config import DATABASE_URL


class DatabaseError(Exception):
    pass


_pool: Optional[asyncpg.Pool] = None

_SCHEMA = """
CREATE TABLE IF NOT EXISTS token_vault (
    zuid TEXT PRIMARY KEY,
    encrypted_refresh_token TEXT NOT NULL,
    encrypted_access_token TEXT NOT NULL,
    access_token_expires_at DOUBLE PRECISION NOT NULL,
    accounts_base_url TEXT NOT NULL,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS internal_accounts (
    email TEXT PRIMARY KEY,
    password_hash TEXT NOT NULL,
    claimed_at DOUBLE PRECISION NOT NULL
);

CREATE TABLE IF NOT EXISTS employee_directory_cache (
    email TEXT PRIMARY KEY,
    json_blob TEXT NOT NULL,
    synced_at DOUBLE PRECISION NOT NULL
);

CREATE TABLE IF NOT EXISTS leave_policy (
    leave_type TEXT PRIMARY KEY,
    annual_entitlement DOUBLE PRECISION NOT NULL,
    accrual_frequency TEXT NOT NULL,
    accrual_anchor_day INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS notification_state (
    zuid TEXT NOT NULL,
    record_id TEXT NOT NULL,
    status TEXT NOT NULL,
    PRIMARY KEY (zuid, record_id)
);

CREATE TABLE IF NOT EXISTS notification_acks (
    zuid TEXT NOT NULL,
    notification_id TEXT NOT NULL,
    PRIMARY KEY (zuid, notification_id)
);

CREATE TABLE IF NOT EXISTS audit_log (
    id SERIAL PRIMARY KEY,
    actor_email TEXT NOT NULL,
    action TEXT NOT NULL,
    target TEXT,
    detail TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
"""


async def init_pool() -> None:
    """Creates the shared pool and bootstraps the schema. Called once from
    api.py's lifespan startup, before any module's hydrate() runs."""
    global _pool
    if _pool is not None:
        return
    if not DATABASE_URL:
        raise DatabaseError(
            "DATABASE_URL is not set. Every store that used to be in-memory-only "
            "(or, for the leave policy, a local JSON file) now needs a real "
            "Postgres database to survive a restart/redeploy - see .env.example."
        )
    _pool = await asyncpg.create_pool(DATABASE_URL, min_size=1, max_size=10)
    async with _pool.acquire() as conn:
        await conn.execute(_SCHEMA)


async def close_pool() -> None:
    global _pool
    if _pool is not None:
        await _pool.close()
        _pool = None


def _get_pool() -> asyncpg.Pool:
    if _pool is None:
        raise DatabaseError("Database pool not initialized - call db.init_pool() at startup first.")
    return _pool


async def fetchrow(query: str, *args: Any) -> Optional[asyncpg.Record]:
    return await _get_pool().fetchrow(query, *args)


async def fetch(query: str, *args: Any) -> List[asyncpg.Record]:
    return await _get_pool().fetch(query, *args)


async def execute(query: str, *args: Any) -> str:
    return await _get_pool().execute(query, *args)
