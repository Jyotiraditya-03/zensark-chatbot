from router.intents import DestinationType, IntentCategory
from router.routing_engine import resolve


def test_general_and_policy_intents_resolve_correctly():
    assert resolve(IntentCategory.GENERAL_CHAT).destination == DestinationType.GENERAL
    assert resolve(IntentCategory.COMPANY_POLICY).destination == DestinationType.RAG
    assert resolve(IntentCategory.HR_POLICY).destination == DestinationType.RAG
    assert resolve(IntentCategory.SECURITY_POLICY).destination == DestinationType.RAG


def test_mcp_intents_resolve_to_the_right_tool():
    leave = resolve(IntentCategory.EMPLOYEE_LEAVE_BALANCE)
    assert leave.destination == DestinationType.MCP_TOOL
    assert leave.tool_name == "get_leave_balance"

    profile = resolve(IntentCategory.EMPLOYEE_PROFILE)
    assert profile.destination == DestinationType.MCP_TOOL
    assert profile.tool_name == "get_employee_profile"

    manager = resolve(IntentCategory.REPORTING_MANAGER)
    assert manager.destination == DestinationType.MCP_TOOL
    assert manager.tool_name == "get_reporting_manager"


def test_phase_7_intents_resolve_to_the_right_tool():
    # Phase 3/6 shipped ATTENDANCE/HOLIDAY_CALENDAR as UNAVAILABLE
    # placeholders (see git history) - Phase 7 gives them real tools.
    attendance = resolve(IntentCategory.ATTENDANCE)
    assert attendance.destination == DestinationType.MCP_TOOL
    assert attendance.tool_name == "get_my_attendance"

    holidays = resolve(IntentCategory.HOLIDAY_CALENDAR)
    assert holidays.destination == DestinationType.MCP_TOOL
    assert holidays.tool_name == "get_holiday_calendar"

    my_requests = resolve(IntentCategory.MY_LEAVE_REQUESTS)
    assert my_requests.destination == DestinationType.MCP_TOOL
    assert my_requests.tool_name == "get_my_leave_requests"


def test_phase_7_admin_intents_are_role_gated():
    pending = resolve(IntentCategory.PENDING_APPROVALS)
    assert pending.destination == DestinationType.MCP_TOOL
    assert pending.tool_name == "list_pending_leave_requests"
    assert pending.required_role == "admin"

    calendar = resolve(IntentCategory.ORG_LEAVE_CALENDAR)
    assert calendar.destination == DestinationType.MCP_TOOL
    assert calendar.tool_name == "get_org_leave_calendar"
    assert calendar.required_role == "admin"

    analytics = resolve(IntentCategory.HR_ANALYTICS)
    assert analytics.destination == DestinationType.MCP_TOOL
    assert analytics.tool_name == "get_hr_analytics_summary"
    assert analytics.required_role == "admin"


def test_phase_8_admin_chat_action_intents_are_role_gated():
    approve = resolve(IntentCategory.ADMIN_APPROVE_LEAVE)
    assert approve.destination == DestinationType.MCP_TOOL
    assert approve.tool_name == "admin_approve_leave_via_chat"
    assert approve.required_role == "admin"

    reject = resolve(IntentCategory.ADMIN_REJECT_LEAVE)
    assert reject.destination == DestinationType.MCP_TOOL
    assert reject.tool_name == "admin_reject_leave_via_chat"
    assert reject.required_role == "admin"


def test_unregistered_intent_degrades_gracefully():
    # UNKNOWN is deliberately never registered - resolve() must not raise.
    assert resolve(IntentCategory.UNKNOWN).destination == DestinationType.UNAVAILABLE
