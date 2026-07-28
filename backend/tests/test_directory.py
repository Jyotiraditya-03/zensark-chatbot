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


async def test_sync_populates_directory_from_admin_connection(monkeypatch):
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
    assert manager["manager_email"] == "grace@zensark.com"


def test_lookup_unknown_email_returns_none():
    d = EmployeeDirectory()
    assert d.lookup("nobody@zensark.com") is None


async def test_sync_skips_records_without_email(monkeypatch):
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
