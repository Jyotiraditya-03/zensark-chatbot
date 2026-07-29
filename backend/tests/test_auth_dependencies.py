# is_approver is the one dynamic role check in this app (auth/roles.py's
# ROLE_ADMIN allowlist is static, this isn't) - unit-tested directly here
# rather than only through the heavier TestClient integration tests in
# test_hr_router.py, since it's pure logic with no HTTP/session involved.
import auth.dependencies as deps_module
from auth.dependencies import CurrentUser, is_approver


def _user(email: str, role: str = "employee") -> CurrentUser:
    return CurrentUser(zuid="z1", email=email, name="Test User", role=role, auth_method="zoho_oauth")


def test_is_approver_true_for_admin_even_with_no_reports(monkeypatch):
    monkeypatch.setattr(deps_module.employee_directory, "is_manager", lambda email: False)
    assert is_approver(_user("admin@zensark.com", role="admin")) is True


def test_is_approver_true_for_a_manager_with_reports(monkeypatch):
    monkeypatch.setattr(deps_module.employee_directory, "is_manager", lambda email: email == "grace@zensark.com")
    assert is_approver(_user("grace@zensark.com")) is True


def test_is_approver_false_for_a_plain_employee(monkeypatch):
    monkeypatch.setattr(deps_module.employee_directory, "is_manager", lambda email: False)
    assert is_approver(_user("ada@zensark.com")) is False
