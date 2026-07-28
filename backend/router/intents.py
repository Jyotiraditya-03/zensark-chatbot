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
    MY_LEAVE_REQUESTS = "my_leave_requests"
    # Phase 6, admin/HR only - required_role gates these below.
    ORG_LEAVE_SUMMARY = "org_leave_summary"
    TEAM_ROSTER = "team_roster"
    # Phase 7, admin/HR only.
    PENDING_APPROVALS = "pending_approvals"
    ORG_LEAVE_CALENDAR = "org_leave_calendar"
    HR_ANALYTICS = "hr_analytics"
    # Phase 8, admin/HR only - the one write action chat supports (see
    # mcp_server/tools.py's current_question / _match_pending_requests).
    ADMIN_APPROVE_LEAVE = "admin_approve_leave"
    ADMIN_REJECT_LEAVE = "admin_reject_leave"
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
    # Phase 7: both of these now have real tools (Phase 3/6 shipped without
    # them, registered as UNAVAILABLE in the meantime so the classifier
    # could still name them instead of dumping everything HR-shaped into
    # UNKNOWN).
    IntentCategory.ATTENDANCE: RouteTarget(DestinationType.MCP_TOOL, tool_name="get_my_attendance"),
    IntentCategory.HOLIDAY_CALENDAR: RouteTarget(DestinationType.MCP_TOOL, tool_name="get_holiday_calendar"),
    IntentCategory.MY_LEAVE_REQUESTS: RouteTarget(DestinationType.MCP_TOOL, tool_name="get_my_leave_requests"),
    IntentCategory.ORG_LEAVE_SUMMARY: RouteTarget(
        DestinationType.MCP_TOOL, tool_name="get_org_leave_summary", required_role="admin"
    ),
    IntentCategory.TEAM_ROSTER: RouteTarget(
        DestinationType.MCP_TOOL, tool_name="list_team_roster", required_role="admin"
    ),
    IntentCategory.PENDING_APPROVALS: RouteTarget(
        DestinationType.MCP_TOOL, tool_name="list_pending_leave_requests", required_role="admin"
    ),
    IntentCategory.ORG_LEAVE_CALENDAR: RouteTarget(
        DestinationType.MCP_TOOL, tool_name="get_org_leave_calendar", required_role="admin"
    ),
    IntentCategory.HR_ANALYTICS: RouteTarget(
        DestinationType.MCP_TOOL, tool_name="get_hr_analytics_summary", required_role="admin"
    ),
    IntentCategory.ADMIN_APPROVE_LEAVE: RouteTarget(
        DestinationType.MCP_TOOL, tool_name="admin_approve_leave_via_chat", required_role="admin"
    ),
    IntentCategory.ADMIN_REJECT_LEAVE: RouteTarget(
        DestinationType.MCP_TOOL, tool_name="admin_reject_leave_via_chat", required_role="admin"
    ),
}


def register_route(intent: IntentCategory, target: RouteTarget) -> None:
    """Extensibility hook - register a new intent -> destination mapping
    (e.g. a future Jira/ServiceNow tool) without editing this module."""
    _REGISTRY[intent] = target


def get_route(intent: IntentCategory) -> Optional[RouteTarget]:
    return _REGISTRY.get(intent)
