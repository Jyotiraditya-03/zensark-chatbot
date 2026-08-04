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


async def test_get_reporting_manager_never_returns_a_contact_email(monkeypatch):
    # Regression test: "who's my manager" must give a name, never the
    # manager's own contact email - see manager_fields()'s docstring for why.
    async def fake_search_own_form_record(access_token, form_link_name, own_email, email_field="EmailID"):
        return {
            "response": {
                "status": 0,
                "result": [{"123": [{"Reporting_To": "Grace Hopper", "Reporting_To.MailID": "grace@zensark.com"}]}],
            }
        }

    monkeypatch.setattr(zp, "search_own_form_record", fake_search_own_form_record)

    result = await zp.get_reporting_manager("token", "ada@zensark.com")

    assert result["has_manager"] is True
    assert result["manager_name"] == "Grace Hopper"
    assert "manager_email" not in result
