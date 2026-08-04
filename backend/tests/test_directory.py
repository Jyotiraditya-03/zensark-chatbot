from auth import directory as directory_module
from auth.directory import EmployeeDirectory


_RAW_RECORD = {
    "_erecno": "123",
    "EmployeeID": "EMP001",
    "FirstName": "Ada",
    "LastName": "Lovelace",
    "EmailID": "ada@zensark.com",
    "Department": "Engineering",
    "Designation": "Analyst",
    "Employeestatus": "Active",
    "Dateofjoining": "01-Jan-2020",
    "LocationName": "Remote",
    "Reporting_To": "Grace Hopper",
    "Reporting_To.MailID": "grace@zensark.com",
}


def _mock_db(monkeypatch):
    """sync() now writes the whole cache through to Postgres (Phase 8) -
    faked to a no-op here, same convention as every other Phase 8-migrated
    store's tests (see test_accounts.py)."""
    async def fake_execute(query, *args):
        return "OK"

    monkeypatch.setattr(directory_module.db, "execute", fake_execute)


async def test_sync_populates_directory_from_admin_connection(monkeypatch):
    _mock_db(monkeypatch)

    async def fake_get_valid_access_token():
        return "fake-admin-token"

    async def fake_get_all_employee_records(access_token):
        assert access_token == "fake-admin-token"
        return [_RAW_RECORD]

    monkeypatch.setattr(directory_module.admin_connection, "get_valid_access_token", fake_get_valid_access_token)
    monkeypatch.setattr(directory_module, "get_all_employee_records", fake_get_all_employee_records)

    d = EmployeeDirectory()
    assert d.is_synced() is False

    count = await d.sync()

    assert count == 1
    assert d.is_synced() is True
    entry = d.lookup("ADA@ZENSARK.COM")
    assert entry is not None
    assert entry.erecno == "123"
    assert entry.employee_id == "EMP001"


async def test_directory_entry_profile_and_manager_shape(monkeypatch):
    _mock_db(monkeypatch)

    async def fake_get_valid_access_token():
        return "fake-admin-token"

    async def fake_get_all_employee_records(access_token):
        return [_RAW_RECORD]

    monkeypatch.setattr(directory_module.admin_connection, "get_valid_access_token", fake_get_valid_access_token)
    monkeypatch.setattr(directory_module, "get_all_employee_records", fake_get_all_employee_records)

    d = EmployeeDirectory()
    await d.sync()
    entry = d.lookup("ada@zensark.com")

    assert entry.profile()["department"] == "Engineering"
    manager = entry.reporting_manager()
    assert manager["has_manager"] is True
    assert manager["manager_name"] == "Grace Hopper"
    # Regression test: a colleague's contact email should never come back
    # from a "who's my manager" answer, even though manager_email still
    # lives on the DirectoryEntry itself for internal scoping checks.
    assert "manager_email" not in manager


def test_lookup_unknown_email_returns_none():
    d = EmployeeDirectory()
    assert d.lookup("nobody@zensark.com") is None


async def test_sync_skips_records_without_email(monkeypatch):
    _mock_db(monkeypatch)

    async def fake_get_valid_access_token():
        return "fake-admin-token"

    async def fake_get_all_employee_records(access_token):
        no_email_record = dict(_RAW_RECORD)
        no_email_record["EmailID"] = ""
        no_email_record["_erecno"] = "999"
        return [no_email_record]

    monkeypatch.setattr(directory_module.admin_connection, "get_valid_access_token", fake_get_valid_access_token)
    monkeypatch.setattr(directory_module, "get_all_employee_records", fake_get_all_employee_records)

    d = EmployeeDirectory()
    count = await d.sync()
    assert count == 0


async def test_hydrate_loads_last_synced_directory_from_the_database(monkeypatch):
    import json

    async def fake_fetch(query):
        return [{
            "email": "ada@zensark.com",
            "json_blob": json.dumps({
                "erecno": "123", "email": "ada@zensark.com", "employee_id": "EMP001",
                "first_name": "Ada", "last_name": "Lovelace", "department": "Engineering",
                "designation": "Analyst", "employment_status": "Active",
                "date_of_joining": "01-Jan-2020", "location": "Remote",
                "manager_name": "Grace Hopper", "manager_email": "grace@zensark.com",
                "date_of_birth": None,
            }),
            "synced_at": 123.0,
        }]

    monkeypatch.setattr(directory_module.db, "fetch", fake_fetch)
    d = EmployeeDirectory()
    await d.hydrate()

    assert d.is_synced() is True
    entry = d.lookup("ada@zensark.com")
    assert entry is not None
    assert entry.department == "Engineering"


async def test_hydrate_with_no_rows_leaves_directory_unsynced(monkeypatch):
    async def fake_fetch(query):
        return []

    monkeypatch.setattr(directory_module.db, "fetch", fake_fetch)
    d = EmployeeDirectory()
    await d.hydrate()
    assert d.is_synced() is False


async def test_direct_reports_and_is_manager(monkeypatch):
    _mock_db(monkeypatch)

    async def fake_get_valid_access_token():
        return "fake-admin-token"

    bob_record = {
        "_erecno": "456", "EmployeeID": "EMP002", "FirstName": "Bob", "LastName": "Jones",
        "EmailID": "bob@zensark.com", "Department": "Sales", "Designation": "Rep",
        "Employeestatus": "Active", "Dateofjoining": "01-Jan-2021", "LocationName": "Remote",
        "Reporting_To": "Someone Else", "Reporting_To.MailID": "other@zensark.com",
    }

    async def fake_get_all_employee_records(access_token):
        return [_RAW_RECORD, bob_record]

    monkeypatch.setattr(directory_module.admin_connection, "get_valid_access_token", fake_get_valid_access_token)
    monkeypatch.setattr(directory_module, "get_all_employee_records", fake_get_all_employee_records)

    d = EmployeeDirectory()
    await d.sync()

    reports = d.direct_reports("grace@zensark.com")
    assert [e.email for e in reports] == ["ada@zensark.com"]
    assert d.is_manager("grace@zensark.com") is True
    assert d.is_manager("other@zensark.com") is True
    assert d.is_manager("nobody@zensark.com") is False
    assert d.direct_reports("nobody@zensark.com") == []
