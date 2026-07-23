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


def test_unbuilt_intents_resolve_to_unavailable_not_a_crash():
    assert resolve(IntentCategory.ATTENDANCE).destination == DestinationType.UNAVAILABLE
    assert resolve(IntentCategory.HOLIDAY_CALENDAR).destination == DestinationType.UNAVAILABLE


def test_unregistered_intent_degrades_gracefully():
    # UNKNOWN is deliberately never registered - resolve() must not raise.
    assert resolve(IntentCategory.UNKNOWN).destination == DestinationType.UNAVAILABLE
