from auth.accounts import AccountError, InternalAccountStore


def test_claim_then_verify_succeeds():
    store = InternalAccountStore()
    store.claim("person@zensark.com", "correct-horse-battery")
    assert store.verify("person@zensark.com", "correct-horse-battery") is True


def test_verify_wrong_password_fails():
    store = InternalAccountStore()
    store.claim("person@zensark.com", "correct-horse-battery")
    assert store.verify("person@zensark.com", "wrong-password") is False


def test_verify_unknown_email_fails_without_raising():
    store = InternalAccountStore()
    assert store.verify("nobody@zensark.com", "whatever-password") is False


def test_claim_is_case_and_whitespace_insensitive_on_email():
    store = InternalAccountStore()
    store.claim("  Person@Zensark.com  ", "correct-horse-battery")
    assert store.verify("person@zensark.com", "correct-horse-battery") is True


def test_claim_twice_raises():
    store = InternalAccountStore()
    store.claim("person@zensark.com", "correct-horse-battery")
    try:
        store.claim("person@zensark.com", "another-password-here")
        assert False, "expected AccountError"
    except AccountError:
        pass


def test_claim_rejects_short_password():
    store = InternalAccountStore()
    try:
        store.claim("person@zensark.com", "short")
        assert False, "expected AccountError"
    except AccountError:
        pass
    assert store.verify("person@zensark.com", "short") is False


def test_password_is_never_stored_in_plaintext():
    store = InternalAccountStore()
    store.claim("person@zensark.com", "correct-horse-battery")
    account = store._by_email["person@zensark.com"]
    assert b"correct-horse-battery" not in account.password_hash
