from router import response_formatter as fmt


def test_format_leave_balance_with_data():
    result = {"balances": [
        {"leave_type": "Earned Leave", "balance": 12, "booked": None},
        {"leave_type": "Sick Leave", "balance": 6, "booked": None},
    ]}
    text = fmt.format_mcp_result("get_leave_balance", result)
    assert "Earned Leave: 12 day(s)" in text
    assert "Sick Leave: 6 day(s)" in text


def test_format_leave_balance_empty():
    text = fmt.format_mcp_result("get_leave_balance", {"balances": []})
    assert "couldn't find" in text.lower()


def test_format_employee_profile():
    result = {
        "employee_id": "HOPE001", "first_name": "Kiran", "last_name": "Kumar",
        "department": "CEO", "designation": None, "employment_status": "Active",
        "date_of_joining": "06-Feb-2019", "location": None,
    }
    text = fmt.format_mcp_result("get_employee_profile", result)
    assert "HOPE001" in text
    assert "Kiran Kumar" in text
    assert "CEO" in text


def test_format_reporting_manager_present():
    text = fmt.format_mcp_result("get_reporting_manager", {
        "has_manager": True, "manager_name": "Jane Doe", "manager_email": "jane@x.com",
    })
    assert "Jane Doe" in text
    assert "jane@x.com" in text


def test_format_reporting_manager_absent():
    text = fmt.format_mcp_result("get_reporting_manager", {
        "has_manager": False, "manager_name": None, "manager_email": None,
    })
    assert "don't currently have" in text.lower()


def test_format_mcp_error_never_leaks_internal_system_names():
    identity_msg = fmt.format_mcp_error("identity", "No stored Zoho credentials for this session")
    assert "sign in again" in identity_msg.lower()
    assert "zoho" not in identity_msg.lower()

    generic_msg = fmt.format_mcp_error("zoho_people", "HTTP 500 some raw zoho error detail")
    assert "zoho" not in generic_msg.lower()
    assert "http" not in generic_msg.lower()


def test_fixed_messages_never_mention_internal_systems():
    for text in (fmt.format_compound(), fmt.format_unknown(), fmt.format_unavailable()):
        lowered = text.lower()
        for banned in ("pinecone", "mcp", "zoho", "vector search", "groq"):
            assert banned not in lowered


def test_compound_and_unknown_and_unavailable_copy():
    assert "one thing at a time" in fmt.format_compound().lower()
    assert "not sure" in fmt.format_unknown().lower()
    assert "roadmap" in fmt.format_unavailable().lower()


def test_format_org_leave_summary_with_data():
    result = {"employees": [
        {"name": "Ada Lovelace", "balances": [{"leave_type": "Casual", "balance": 5, "booked": 1}]},
    ]}
    text = fmt.format_mcp_result("get_org_leave_summary", result)
    assert "Ada Lovelace" in text
    assert "Casual: 5" in text


def test_format_org_leave_summary_empty():
    text = fmt.format_mcp_result("get_org_leave_summary", {"employees": []})
    assert "couldn't find" in text.lower()


def test_format_team_roster_with_data():
    result = {"roster": [
        {"name": "Ada Lovelace", "email": "ada@zensark.com", "department": "Engineering", "designation": "Analyst"},
    ]}
    text = fmt.format_mcp_result("list_team_roster", result)
    assert "Ada Lovelace" in text
    assert "ada@zensark.com" in text
    assert "1 employee" in text


def test_format_team_roster_empty():
    text = fmt.format_mcp_result("list_team_roster", {"roster": []})
    assert "couldn't find" in text.lower()


def test_format_forbidden_never_leaks_internal_system_names():
    text = fmt.format_forbidden()
    lowered = text.lower()
    for banned in ("pinecone", "mcp", "zoho", "vector search", "groq", "admin"):
        assert banned not in lowered
