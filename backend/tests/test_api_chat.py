# Regression tests for api.py's chat error handling.
#
# Both /chat and /chat/stream used to let an uncaught exception from
# handle_chat_request reach the client close to verbatim (see
# _safe_chat_error_message's docstring in api.py) - a hallucinated tool name
# from Groq's prompt-based tool-calling (not grammar-constrained decoding,
# see chat_orchestrator.py's _is_malformed_tool_call_error note) was one
# concrete, plausible way to trigger this, but the fix covers any uncaught
# exception, not just that one.
import json

import pytest
from fastapi.testclient import TestClient

import api as api_module
from api import app
from auth.dependencies import CurrentUser, get_current_user


def _employee_user() -> CurrentUser:
    return CurrentUser(zuid="z1", email="ada@zensark.com", name="Ada", role="employee", auth_method="zoho_oauth")


def _admin_user() -> CurrentUser:
    return CurrentUser(zuid="z2", email="admin@zensark.com", name="Admin", role="admin", auth_method="zoho_oauth")


@pytest.fixture(autouse=True)
def _clear_overrides():
    yield
    app.dependency_overrides.clear()


def test_safe_chat_error_message_flags_rate_limit():
    assert "rate limit" in api_module._safe_chat_error_message("Error code: 429 - rate limit exceeded").lower()


def test_safe_chat_error_message_distinguishes_daily_quota_from_a_short_rate_limit():
    # Regression test for a real occurrence: Groq's free tier is a rolling
    # per-day token quota, not a short per-minute rate limit - its own error
    # text says "tokens per day (TPD)" and can mean a ~50 minute reset, so
    # "please wait a moment" would be actively misleading here.
    daily_quota_err = (
        "Error code: 429 - {'error': {'message': 'Rate limit reached for model "
        "`llama-3.3-70b-versatile` ... on tokens per day (TPD): Limit 100000, "
        "Used 99442, Requested 4069. Please try again in 50m33.504s.', "
        "'type': 'tokens', 'code': 'rate_limit_exceeded'}}"
    )
    msg = api_module._safe_chat_error_message(daily_quota_err)
    assert "daily" in msg.lower()
    assert "a moment" not in msg.lower()


def test_safe_chat_error_message_flags_bad_groq_key_for_an_employee():
    assert "administrator" in api_module._safe_chat_error_message("Invalid API Key provided", is_admin=False).lower()


def test_safe_chat_error_message_gives_an_admin_something_actionable():
    # Regression test for a real report: an admin hit this exact message and
    # was confused by "contact your administrator" when THEY are the admin -
    # a self-hosting admin has no one else to contact. Confirmed live (see
    # this conversation) that a genuinely invalid GROQ_API_KEY produces
    # Groq's own "Invalid API Key"/"invalid_api_key" error text, so an admin
    # should be pointed at that env var directly instead of a dead end.
    msg = api_module._safe_chat_error_message("Invalid API Key provided", is_admin=True)
    assert "administrator" not in msg.lower()
    assert "GROQ_API_KEY" in msg


def test_safe_chat_error_message_never_echoes_raw_text_for_unrelated_errors():
    # The exact regression this guards against: a real Zoho OAuth-scope
    # error contains "Invalid" but must never be echoed raw, nor
    # misclassified as a bad Groq API key (that would send whoever reads it
    # to fix the wrong thing entirely).
    raw = "Zoho error 7218: Invalid OAuth Scope for this refresh token"
    safe = api_module._safe_chat_error_message(raw)
    assert raw not in safe
    assert "7218" not in safe
    assert "administrator" not in safe.lower()


def test_chat_endpoint_returns_safe_502_on_uncaught_agent_error(monkeypatch):
    async def fake_handle_chat_request(user, question, memory):
        raise RuntimeError("Unknown tool: some_hallucinated_tool_name")

    monkeypatch.setattr(api_module, "handle_chat_request", fake_handle_chat_request)
    app.dependency_overrides[get_current_user] = _employee_user

    with TestClient(app) as client:
        resp = client.post("/chat", json={"question": "hello", "session_id": "s1"})

    assert resp.status_code == 502
    detail = resp.json()["detail"]
    assert "some_hallucinated_tool_name" not in detail
    assert "Unknown tool" not in detail


def test_chat_endpoint_gives_an_admin_the_api_key_hint_but_not_an_employee(monkeypatch):
    async def fake_handle_chat_request(user, question, memory):
        raise RuntimeError("Error code: 401 - {'error': {'message': 'Invalid API Key', 'code': 'invalid_api_key'}}")

    monkeypatch.setattr(api_module, "handle_chat_request", fake_handle_chat_request)

    app.dependency_overrides[get_current_user] = _admin_user
    with TestClient(app) as client:
        admin_detail = client.post("/chat", json={"question": "hello", "session_id": "s1"}).json()["detail"]
    assert "GROQ_API_KEY" in admin_detail

    app.dependency_overrides[get_current_user] = _employee_user
    with TestClient(app) as client:
        employee_detail = client.post("/chat", json={"question": "hello", "session_id": "s1"}).json()["detail"]
    assert "GROQ_API_KEY" not in employee_detail
    assert "administrator" in employee_detail.lower()


def test_chat_stream_endpoint_returns_safe_error_on_uncaught_agent_error(monkeypatch):
    async def fake_handle_chat_request(user, question, memory):
        raise RuntimeError("Unknown tool: some_hallucinated_tool_name")

    monkeypatch.setattr(api_module, "handle_chat_request", fake_handle_chat_request)
    app.dependency_overrides[get_current_user] = _employee_user

    with TestClient(app) as client:
        with client.stream("POST", "/chat/stream", json={"question": "hello", "session_id": "s1"}) as resp:
            body = "".join(resp.iter_text())

    events = [json.loads(line[len("data: "):]) for line in body.splitlines() if line.startswith("data: ")]
    error_events = [e for e in events if "error" in e]
    assert len(error_events) == 1
    assert "some_hallucinated_tool_name" not in error_events[0]["error"]
    assert "Unknown tool" not in error_events[0]["error"]
