# Unit tests for zoho_people_client.py's self-recording ZohoPeopleError -
# powers hr/router.py's admin-only /admin/zoho-connection-health endpoint,
# which needs visibility into the most recent Zoho API failure regardless
# of which of the two doors into Zoho (chat's mcp_server/server.py, or a
# dashboard route in hr/router.py) actually caught it.
import mcp_server.zoho_people_client as zp


def test_get_last_error_is_none_before_any_error(monkeypatch):
    monkeypatch.setattr(zp, "_last_error", None)
    assert zp.get_last_error() is None


def test_zoho_people_error_records_itself_as_the_last_error(monkeypatch):
    monkeypatch.setattr(zp, "_last_error", None)

    zp.ZohoPeopleError("Zoho error 7218: Invalid OAuth Scope")

    last = zp.get_last_error()
    assert last is not None
    assert last["message"] == "Zoho error 7218: Invalid OAuth Scope"
    assert "at" in last


def test_a_later_error_overwrites_the_earlier_one(monkeypatch):
    monkeypatch.setattr(zp, "_last_error", None)

    zp.ZohoPeopleError("first failure")
    zp.ZohoPeopleError("second failure")

    assert zp.get_last_error()["message"] == "second failure"
