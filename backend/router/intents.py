# ============================================================
# router/intents.py - Intent taxonomy and the routing registry
#
# The registry is the single extensibility point (Phase 4 ADD): adding a
# new destination (a new MCP tool, or eventually a different enterprise
# system entirely) means adding one entry here, never touching
# intent_classifier.py, routing_engine.py, or dispatcher.py.
# ============================================================

from dataclasses import dataclass
from enum import Enum
from typing import Dict, Optional


class IntentCategory(str, Enum):
    GENERAL_CHAT = "general_chat"
    COMPANY_POLICY = "company_policy"
    HR_POLICY = "hr_policy"
    SECURITY_POLICY = "security_policy"
    EMPLOYEE_LEAVE_BALANCE = "employee_leave_balance"
    EMPLOYEE_PROFILE = "employee_profile"
    REPORTING_MANAGER = "reporting_manager"
    ATTENDANCE = "attendance"
    HOLIDAY_CALENDAR = "holiday_calendar"
    # Phase 6, admin/HR only - required_role gates these below.
    ORG_LEAVE_SUMMARY = "org_leave_summary"
    TEAM_ROSTER = "team_roster"
    UNKNOWN = "unknown"


class DestinationType(str, Enum):
    GENERAL = "general"
    RAG = "rag"
    MCP_TOOL = "mcp_tool"
    UNAVAILABLE = "unavailable"


@dataclass(frozen=True)
class RouteTarget:
    """Where a resolved intent goes. `tool_name` only applies to MCP_TOOL."""
    destination: DestinationType
    tool_name: Optional[str] = None
    # Extensibility: a future role-gated tool (e.g. a manager-only team
    # summary) declares its requirement here; routing_engine checks it
    # before dispatch instead of dispatcher.py growing per-tool branches.
    required_role: Optional[str] = None


# -- The registry ------------------------------------------------------
# Several intents can point at the same destination (three policy flavors
# all resolve to RAG) - that's deliberate: the classifier stays granular
# for observability/logging, this table collapses many-to-one.
_REGISTRY: Dict[IntentCategory, RouteTarget] = {
    IntentCategory.GENERAL_CHAT: RouteTarget(DestinationType.GENERAL),
    IntentCategory.COMPANY_POLICY: RouteTarget(DestinationType.RAG),
    IntentCategory.HR_POLICY: RouteTarget(DestinationType.RAG),
    IntentCategory.SECURITY_POLICY: RouteTarget(DestinationType.RAG),
    IntentCategory.EMPLOYEE_LEAVE_BALANCE: RouteTarget(DestinationType.MCP_TOOL, tool_name="get_leave_balance"),
    IntentCategory.EMPLOYEE_PROFILE: RouteTarget(DestinationType.MCP_TOOL, tool_name="get_employee_profile"),
    IntentCategory.REPORTING_MANAGER: RouteTarget(DestinationType.MCP_TOOL, tool_name="get_reporting_manager"),
    # No MCP tool exists for these yet (Phase 3 shipped 3 tools) - registered
    # so the classifier can still name them instead of dumping everything
    # HR-shaped into UNKNOWN, while dispatch degrades gracefully.
    IntentCategory.ATTENDANCE: RouteTarget(DestinationType.UNAVAILABLE),
    IntentCategory.HOLIDAY_CALENDAR: RouteTarget(DestinationType.UNAVAILABLE),
    IntentCategory.ORG_LEAVE_SUMMARY: RouteTarget(
        DestinationType.MCP_TOOL, tool_name="get_org_leave_summary", required_role="admin"
    ),
    IntentCategory.TEAM_ROSTER: RouteTarget(
        DestinationType.MCP_TOOL, tool_name="list_team_roster", required_role="admin"
    ),
}


def register_route(intent: IntentCategory, target: RouteTarget) -> None:
    """Extensibility hook - register a new intent -> destination mapping
    (e.g. a future Jira/ServiceNow tool) without editing this module."""
    _REGISTRY[intent] = target


def get_route(intent: IntentCategory) -> Optional[RouteTarget]:
    return _REGISTRY.get(intent)
