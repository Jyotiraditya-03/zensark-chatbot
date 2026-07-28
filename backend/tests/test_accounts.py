from auth import accounts as accounts_module
from auth.accounts import AccountError, InternalAccountStore


def _mock_db(monkeypatch):
    """claim() now writes through to Postgres (Phase 8) - these tests
    exercise the in-memory behavior only, so db.execute is faked to a
    no-op, matching this codebase's existing monkeypatch-a-module-function
    convention rather than requiring a real database for the unit suite."""
    async def fake_execute(query, *args):
        return "INSERT 0 1"

    monkeypatch.setattr(accounts_module.db, "execute", fake_execute)


async def test_claim_then_verify_succeeds(monkeypatch):
    _mock_db(monkeypatch)
    store = InternalAccountStore()
    await store.claim("person@zensark.com", "correct-horse-battery")
    assert store.verify("person@zensark.com", "correct-horse-battery") is True


async def test_verify_wrong_password_fails(monkeypatch):
    _mock_db(monkeypatch)
    store = InternalAccountStore()
    await store.claim("person@zensark.com", "correct-horse-battery")
    assert store.verify("person@zensark.com", "wrong-password") is False


def test_verify_unknown_email_fails_without_raising():
    store = InternalAccountStore()
    assert store.verify("nobody@zensark.com", "whatever-password") is False


async def test_claim_is_case_and_whitespace_insensitive_on_email(monkeypatch):
    _mock_db(monkeypatch)
    store = InternalAccountStore()
    await store.claim("  Person@Zensark.com  ", "correct-horse-battery")
    assert store.verify("person@zensark.com", "correct-horse-battery") is True


async def test_claim_twice_raises(monkeypatch):
    _mock_db(monkeypatch)
    store = InternalAccountStore()
    await store.claim("person@zensark.com", "correct-horse-battery")
    try:
        await store.claim("person@zensark.com", "another-password-here")
        assert False, "expected AccountError"
    except AccountError:
        pass


async def test_claim_rejects_short_password(monkeypatch):
    _mock_db(monkeypatch)
    store = InternalAccountStore()
    try:
        await store.claim("person@zensark.com", "short")
        assert False, "expected AccountError"
    except AccountError:
        pass
    assert store.verify("person@zensark.com", "short") is False


async def test_claim_rejects_short_password_without_writing_to_db(monkeypatch):
    calls = {"count": 0}

    async def fake_execute(query, *args):
        calls["count"] += 1
        return "INSERT 0 1"

    monkeypatch.setattr(accounts_module.db, "execute", fake_execute)
    store = InternalAccountStore()
    try:
        await store.claim("person@zensark.com", "short")
    except AccountError:
        pass
    assert calls["count"] == 0, "a rejected claim must never reach the database"


async def test_password_is_never_stored_in_plaintext(monkeypatch):
    _mock_db(monkeypatch)
    store = InternalAccountStore()
    await store.claim("person@zensark.com", "correct-horse-battery")
    account = store._by_email["person@zensark.com"]
    assert b"correct-horse-battery" not in account.password_hash


async def test_hydrate_loads_accounts_from_the_database(monkeypatch):
    async def fake_fetch(query):
        return [{"email": "ada@zensark.com", "password_hash": "$2b$12$fakehashvalue", "claimed_at": 123.0}]

    monkeypatch.setattr(accounts_module.db, "fetch", fake_fetch)
    store = InternalAccountStore()
    await store.hydrate()
    assert store.is_claimed("ada@zensark.com") is True
