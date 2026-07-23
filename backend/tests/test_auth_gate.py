# Integration tests against the real FastAPI app (no auth override) -
# proves the router is unreachable without a valid session, covering the
# brief's "unauthorized access" / "session expiry" test categories at the
# endpoint-wiring level.
from fastapi.testclient import TestClient

from api import app


def test_chat_requires_authentication():
    with TestClient(app) as client:
        resp = client.post("/chat", json={"question": "hi", "session_id": "x"})
    assert resp.status_code == 401


def test_chat_stream_requires_authentication():
    with TestClient(app) as client:
        resp = client.post("/chat/stream", json={"question": "hi", "session_id": "x"})
    assert resp.status_code == 401


def test_mcp_tool_endpoint_requires_authentication():
    with TestClient(app) as client:
        resp = client.post("/mcp/tools/get_leave_balance")
    assert resp.status_code == 401


def test_admin_only_documents_endpoint_requires_authentication():
    with TestClient(app) as client:
        resp = client.get("/documents")
    assert resp.status_code == 401
