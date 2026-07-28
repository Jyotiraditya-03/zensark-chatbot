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


def test_format_leave_balance_includes_accrual_projection_when_present():
    result = {"balances": [
        {
            "leave_type": "Earned Leave", "balance": 12, "booked": None,
            "entitlement": 12.0,
            "accrual": {"next_accrual_date": "2026-08-01", "days_until": 5, "accrual_amount": 1.0},
        },
    ]}
    text = fmt.format_mcp_result("get_leave_balance", result)
    assert "of 12.0/year" in text
    assert "1.0 day(s) accrue in 5 day(s)" in text
    assert "2026-08-01" in text


def test_format_leave_balance_omits_projection_when_no_policy_configured():
    result = {"balances": [
        {"leave_type": "Casual Leave", "balance": 3, "booked": None, "entitlement": None, "accrual": None},
    ]}
    text = fmt.format_mcp_result("get_leave_balance", result)
    assert "Casual Leave: 3 day(s) available" in text
    assert "accrue" not in text


def test_format_holiday_calendar_with_data():
    text = fmt.format_mcp_result("get_holiday_calendar", {"holidays": [{"name": "New Year", "date": "01-Jan-2026"}]})
    assert "New Year" in text
    assert "01-Jan-2026" in text


def test_format_holiday_calendar_empty():
    text = fmt.format_mcp_result("get_holiday_calendar", {"holidays": []})
    assert "couldn't find" in text.lower()


def test_format_my_leave_requests_with_data():
    result = {"requests": [
        {"leave_type": "Earned Leave", "from_date": "2026-08-01", "to_date": "2026-08-03", "status": "Pending"},
    ]}
    text = fmt.format_mcp_result("get_my_leave_requests", result)
    assert "Earned Leave" in text
    assert "Pending" in text


def test_format_my_attendance_with_data():
    result = {"attendance": [{"date": "2026-07-27", "check_in": "09:00", "check_out": "18:00"}]}
    text = fmt.format_mcp_result("get_my_attendance", result)
    assert "09:00" in text
    assert "18:00" in text


def test_format_pending_leave_requests_with_data():
    result = {"requests": [
        {"employee_name": "Ada Lovelace", "leave_type": "Sick Leave", "from_date": "2026-08-01", "to_date": "2026-08-02"},
    ]}
    text = fmt.format_mcp_result("list_pending_leave_requests", result)
    assert "1 leave request(s)" in text
    assert "Ada Lovelace" in text


def test_format_pending_leave_requests_empty():
    text = fmt.format_mcp_result("list_pending_leave_requests", {"requests": []})
    assert "no leave requests" in text.lower()


def test_format_org_leave_calendar_with_data():
    result = {"who_is_out": [{"employee_name": "Ada Lovelace", "from_date": "2026-08-01", "to_date": "2026-08-02"}]}
    text = fmt.format_mcp_result("get_org_leave_calendar", result)
    assert "Ada Lovelace" in text


def test_format_hr_analytics_summary():
    result = {"headcount_total": 5, "headcount_by_department": {"Engineering": 3, "Sales": 2}}
    text = fmt.format_mcp_result("get_hr_analytics_summary", result)
    assert "Total headcount: 5" in text
    assert "Engineering: 3" in text


def test_format_admin_approve_leave_approved():
    result = {"resolution": "approved", "request": {
        "employee_name": "Ada Lovelace", "leave_type": "Earned Leave", "from_date": "2026-08-01", "to_date": "2026-08-02",
    }}
    text = fmt.format_mcp_result("admin_approve_leave_via_chat", result)
    assert "Approved Ada Lovelace's Earned Leave request" in text


def test_format_admin_reject_leave_rejected():
    result = {"resolution": "rejected", "request": {
        "employee_name": "Ada Lovelace", "leave_type": "Sick Leave", "from_date": "2026-08-01", "to_date": "2026-08-02",
    }}
    text = fmt.format_mcp_result("admin_reject_leave_via_chat", result)
    assert "Rejected Ada Lovelace's Sick Leave request" in text


def test_format_admin_leave_action_none_pending():
    text = fmt.format_mcp_result("admin_approve_leave_via_chat", {"resolution": "none_pending"})
    assert "no leave requests" in text.lower()


def test_format_admin_leave_action_no_match_lists_pending_employees():
    result = {"resolution": "no_match", "pending": [{"employee_name": "Ada Lovelace"}, {"employee_name": "Grace Hopper"}]}
    text = fmt.format_mcp_result("admin_reject_leave_via_chat", result)
    assert "Ada Lovelace" in text
    assert "Grace Hopper" in text


def test_format_admin_leave_action_ambiguous_lists_matches():
    result = {"resolution": "ambiguous", "matches": [
        {"employee_name": "Ada Lovelace", "leave_type": "Earned Leave", "from_date": "2026-08-01", "to_date": "2026-08-02"},
        {"employee_name": "Ada Lovelace", "leave_type": "Sick Leave", "from_date": "2026-08-10", "to_date": "2026-08-10"},
    ]}
    text = fmt.format_mcp_result("admin_approve_leave_via_chat", result)
    assert "more than one" in text.lower()
    assert "Earned Leave" in text
    assert "Sick Leave" in text


def test_format_forbidden_never_leaks_internal_system_names():
    text = fmt.format_forbidden()
    lowered = text.lower()
    for banned in ("pinecone", "mcp", "zoho", "vector search", "groq", "admin"):
        assert banned not in lowered
