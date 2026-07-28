import pytest

from auth.admin_connection import AdminConnectionError
from auth.dependencies import CurrentUser
from mcp_server import identity


def _zoho_oauth_user() -> CurrentUser:
    return CurrentUser(zuid="z1", email="ada@zensark.com", name="Ada", role="employee", auth_method="zoho_oauth")


def _internal_user() -> CurrentUser:
    return CurrentUser(zuid="123", email="ada@zensark.com", name="Ada", role="employee", auth_method="internal")


async def test_admin_connection_is_preferred_for_a_zoho_oauth_session_when_configured(monkeypatch):
    # Regression test: a plain employee's own personal Zoho token can be
    # rejected by Zoho People's Forms API even for their own record - the
    # admin connection doesn't have that problem, so it should be used for
    # every session once configured, not only internal-login ones.
    monkeypatch.setattr(identity, "ZOHO_ADMIN_REFRESH_TOKEN", "configured")

    async def fake_admin_token():
        return "admin-access-token"

    monkeypatch.setattr(identity.admin_connection, "get_valid_access_token", fake_admin_token)

    def fail_if_called(*args, **kwargs):
        raise AssertionError("must not touch the per-user Token Vault when the admin connection is configured")

    monkeypatch.setattr(identity.token_vault, "get_valid_access_token", fail_if_called)

    token = await identity.get_access_token_for(_zoho_oauth_user())
    assert token == "admin-access-token"


async def test_admin_connection_failure_raises_identity_error(monkeypatch):
    monkeypatch.setattr(identity, "ZOHO_ADMIN_REFRESH_TOKEN", "configured")

    async def fake_admin_token():
        raise AdminConnectionError("refresh token revoked")

    monkeypatch.setattr(identity.admin_connection, "get_valid_access_token", fake_admin_token)

    with pytest.raises(identity.IdentityError):
        await identity.get_access_token_for(_zoho_oauth_user())


async def test_falls_back_to_per_user_token_vault_when_admin_connection_not_configured(monkeypatch):
    monkeypatch.setattr(identity, "ZOHO_ADMIN_REFRESH_TOKEN", "")
    monkeypatch.setattr(identity.token_vault, "get_valid_access_token", lambda zuid: "personal-access-token")

    token = await identity.get_access_token_for(_zoho_oauth_user())
    assert token == "personal-access-token"


async def test_internal_login_without_admin_connection_configured_fails_clearly(monkeypatch):
    monkeypatch.setattr(identity, "ZOHO_ADMIN_REFRESH_TOKEN", "")

    with pytest.raises(identity.IdentityError, match="admin Zoho connection"):
        await identity.get_access_token_for(_internal_user())
