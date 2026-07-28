# Makes backend/'s flat-import style (`import rag_chain`, `from router...`)
# work from tests without a package prefix, matching how api.py itself
# imports (sys.path.append(this file's parent) at the top of api.py).
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pytest


@pytest.fixture(autouse=True)
def _mock_database_lifecycle(monkeypatch):
    """Phase 8: api.py's real lifespan now calls db.init_pool() and every
    store's hydrate() at startup - any test that spins up the real app via
    TestClient(app) (test_auth_gate.py, test_hr_router.py, etc.) would
    otherwise need a real Postgres just to construct the app. Faked to
    safe no-ops here (empty fetch/fetchrow, execute as a no-op) so the
    whole suite stays runnable without a database, same as before Phase 8.

    Individual tests that construct their own fake db.fetch/execute (to
    assert on exact queries/args, e.g. test_leave_policy.py) still work as
    expected - monkeypatch is function-scoped and shared with the test
    body, so a test's own setattr call runs after this fixture's and wins.
    """
    import db as db_module

    async def _noop():
        return None

    async def _fake_fetch(query, *args):
        return []

    async def _fake_fetchrow(query, *args):
        return None

    async def _fake_execute(query, *args):
        return "OK"

    monkeypatch.setattr(db_module, "init_pool", _noop)
    monkeypatch.setattr(db_module, "close_pool", _noop)
    monkeypatch.setattr(db_module, "fetch", _fake_fetch)
    monkeypatch.setattr(db_module, "fetchrow", _fake_fetchrow)
    monkeypatch.setattr(db_module, "execute", _fake_execute)
