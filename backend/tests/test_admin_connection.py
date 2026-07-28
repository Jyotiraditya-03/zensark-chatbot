import pytest

from auth import admin_connection as admin_connection_module
from auth import oauth
from auth.admin_connection import AdminConnection, AdminConnectionError


def test_raises_clearly_when_refresh_token_not_configured(monkeypatch):
    monkeypatch.setattr(admin_connection_module, "ZOHO_ADMIN_REFRESH_TOKEN", "")
    conn = AdminConnection()
    with pytest.raises(AdminConnectionError, match="ZOHO_ADMIN_REFRESH_TOKEN"):
        import asyncio
        asyncio.run(conn.get_valid_access_token())


async def test_fetches_and_caches_access_token(monkeypatch):
    monkeypatch.setattr(admin_connection_module, "ZOHO_ADMIN_REFRESH_TOKEN", "fake-admin-refresh-token")
    calls = {"count": 0}

    async def fake_refresh(refresh_token, accounts_base_url=None, client_id=None, client_secret=None):
        calls["count"] += 1
        assert refresh_token == "fake-admin-refresh-token"
        return oauth.ZohoTokenResponse(access_token="fake-access-token", refresh_token=None, expires_in=3600)

    monkeypatch.setattr(oauth, "refresh_access_token", fake_refresh)

    conn = AdminConnection()
    token1 = await conn.get_valid_access_token()
    token2 = await conn.get_valid_access_token()

    assert token1 == "fake-access-token"
    assert token2 == "fake-access-token"
    assert calls["count"] == 1, "second call should reuse the cached token, not refresh again"


async def test_refresh_uses_the_self_clients_own_credentials_not_the_login_apps(monkeypatch):
    # Regression test: refreshing the admin connection with the wrong
    # client_id/secret (the employee-login app's, instead of the Self
    # Client's own) fails against Zoho with invalid_code - this is exactly
    # the real bug hit when first wiring this up.
    monkeypatch.setattr(admin_connection_module, "ZOHO_ADMIN_REFRESH_TOKEN", "fake-admin-refresh-token")
    monkeypatch.setattr(admin_connection_module, "ZOHO_ADMIN_CLIENT_ID", "self-client-id")
    monkeypatch.setattr(admin_connection_module, "ZOHO_ADMIN_CLIENT_SECRET", "self-client-secret")
    captured = {}

    async def fake_refresh(refresh_token, accounts_base_url=None, client_id=None, client_secret=None):
        captured["client_id"] = client_id
        captured["client_secret"] = client_secret
        return oauth.ZohoTokenResponse(access_token="fake-access-token", refresh_token=None, expires_in=3600)

    monkeypatch.setattr(oauth, "refresh_access_token", fake_refresh)

    conn = AdminConnection()
    await conn.get_valid_access_token()

    assert captured["client_id"] == "self-client-id"
    assert captured["client_secret"] == "self-client-secret"


async def test_refresh_failure_raises_admin_connection_error(monkeypatch):
    monkeypatch.setattr(admin_connection_module, "ZOHO_ADMIN_REFRESH_TOKEN", "fake-admin-refresh-token")

    async def fake_refresh(refresh_token, accounts_base_url=None, client_id=None, client_secret=None):
        raise oauth.ZohoOAuthError("token revoked")

    monkeypatch.setattr(oauth, "refresh_access_token", fake_refresh)

    conn = AdminConnection()
    with pytest.raises(AdminConnectionError):
        await conn.get_valid_access_token()
