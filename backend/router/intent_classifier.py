# ============================================================
# router/intent_classifier.py - Turn a question into an intent
#
# Hybrid, per the Phase 4 ADD: a rule layer resolves the common phrasings
# for free (0 LLM calls); an LLM fallback only runs on the long tail, and
# its output is constrained to a fixed enum + validated before use.
# Anything outside that enum becomes UNKNOWN - never silently guessed,
# never silently defaulted to RAG.
# ============================================================

import asyncio
import json
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import List, Optional, Tuple

from rich.console import Console

sys.path.append(str(Path(__file__).parent.parent))
from config import GROQ_API_KEY, GROQ_MODEL, LLM_MODEL, OLLAMA_BASE_URL, USE_GROQ_API
from rag_chain import is_general_query

from .intents import IntentCategory

console = Console()


@dataclass
class IntentResult:
    intent: IntentCategory
    is_compound: bool
    source: str  # "rule" | "llm" | "llm_invalid" | "llm_error"


# -- Rule layer ----------------------------------------------------------
# Substring matches (not startswith-anchored like GENERAL_PATTERNS) since
# these phrases are distinctive enough to appear anywhere in a sentence,
# e.g. "hey, how many leaves do I have left this year".
LEAVE_BALANCE_PATTERNS = [
    "leave balance", "leaves do i have", "leave do i have", "how many leaves",
    "how many leave", "leaves left", "leaves remaining", "leave remaining",
    "days off do i have", "leave days do i have",
]

REPORTING_MANAGER_PATTERNS = [
    "reporting manager", "my manager", "who do i report to", "who i report to",
    "who is my manager",
]

EMPLOYEE_PROFILE_PATTERNS = [
    "my profile", "my employee id", "my designation", "my department",
    "my employee details", "my employee profile", "my joining date",
    "my date of joining",
]

POLICY_PATTERNS = ["policy", "policies"]

ORG_LEAVE_SUMMARY_PATTERNS = [
    "who's on leave", "who is on leave", "team leave summary", "leave summary for",
    "who's out this week", "who is out this week", "employees on leave",
]

TEAM_ROSTER_PATTERNS = [
    "team roster", "list my team", "list of employees", "employee roster",
    "who works in", "show me the team",
]

ATTENDANCE_PATTERNS = [
    "my attendance", "attendance record", "check-in history", "my check ins",
    "my check-ins", "attendance history",
]

HOLIDAY_CALENDAR_PATTERNS = [
    "holiday calendar", "company holidays", "list of holidays", "upcoming holidays",
    "public holidays", "when is the next holiday",
]

MY_LEAVE_REQUESTS_PATTERNS = [
    "leave request status", "is my leave approved", "did my leave get approved",
    "my leave application", "status of my leave", "leave application status",
    "has my leave been approved",
]

# Distinct phrasing from ORG_LEAVE_SUMMARY_PATTERNS above on purpose - both
# are admin/HR-only "who's out" style questions, but the rule layer treats
# >1 pattern-list hit on the same message as compound/unknown, so these
# must not overlap with ORG_LEAVE_SUMMARY_PATTERNS' phrasing.
ORG_LEAVE_CALENDAR_PATTERNS = [
    "team calendar", "leave calendar", "who's out today", "who is out today",
    "out of office calendar",
]

PENDING_APPROVALS_PATTERNS = [
    "pending approvals", "leave requests to approve", "leave approval queue",
    "requests awaiting approval", "leaves to approve",
]

HR_ANALYTICS_PATTERNS = [
    "headcount", "hr analytics", "department breakdown", "leave trends",
    "analytics dashboard",
]

# Phase 8: the one admin write action chat supports. These templated
# phrasings are the free, zero-LLM-call common case; "approve Ada's leave
# request" (name in the middle) isn't a fixed substring these can match -
# that's caught by the LLM fallback below instead, same division of labor
# as every other intent in this file.
ADMIN_APPROVE_LEAVE_PATTERNS = [
    "approve the leave", "approve this leave", "approve that leave",
    "approve her leave", "approve his leave", "approve their leave",
    "approve leave for", "approve the leave request", "approve this request",
]

ADMIN_REJECT_LEAVE_PATTERNS = [
    "reject the leave", "reject this leave", "reject that leave",
    "reject her leave", "reject his leave", "reject their leave",
    "reject leave for", "reject the leave request", "reject this request",
    "deny the leave request",
]


def _matches_phrase(q: str, patterns: List[str]) -> bool:
    return any(p in q for p in patterns)


def _classify_via_rules(question: str) -> Optional[IntentResult]:
    q = question.lower().strip().rstrip("!?.,")

    substantive_hits = [
        intent
        for intent, patterns in (
            (IntentCategory.EMPLOYEE_LEAVE_BALANCE, LEAVE_BALANCE_PATTERNS),
            (IntentCategory.REPORTING_MANAGER, REPORTING_MANAGER_PATTERNS),
            (IntentCategory.EMPLOYEE_PROFILE, EMPLOYEE_PROFILE_PATTERNS),
            (IntentCategory.COMPANY_POLICY, POLICY_PATTERNS),
            (IntentCategory.ORG_LEAVE_SUMMARY, ORG_LEAVE_SUMMARY_PATTERNS),
            (IntentCategory.TEAM_ROSTER, TEAM_ROSTER_PATTERNS),
            (IntentCategory.ATTENDANCE, ATTENDANCE_PATTERNS),
            (IntentCategory.HOLIDAY_CALENDAR, HOLIDAY_CALENDAR_PATTERNS),
            (IntentCategory.MY_LEAVE_REQUESTS, MY_LEAVE_REQUESTS_PATTERNS),
            (IntentCategory.ORG_LEAVE_CALENDAR, ORG_LEAVE_CALENDAR_PATTERNS),
            (IntentCategory.PENDING_APPROVALS, PENDING_APPROVALS_PATTERNS),
            (IntentCategory.HR_ANALYTICS, HR_ANALYTICS_PATTERNS),
            (IntentCategory.ADMIN_APPROVE_LEAVE, ADMIN_APPROVE_LEAVE_PATTERNS),
            (IntentCategory.ADMIN_REJECT_LEAVE, ADMIN_REJECT_LEAVE_PATTERNS),
        )
        if _matches_phrase(q, patterns)
    ]

    # More than one *substantive* category in the same message is a real
    # compound question. A greeting stapled onto one real question
    # ("hi, what's the leave policy?") is not - that's handled below by
    # only falling back to GENERAL_CHAT when nothing substantive matched.
    if len(substantive_hits) > 1:
        return IntentResult(intent=IntentCategory.UNKNOWN, is_compound=True, source="rule")
    if len(substantive_hits) == 1:
        return IntentResult(intent=substantive_hits[0], is_compound=False, source="rule")
    if is_general_query(question):
        return IntentResult(intent=IntentCategory.GENERAL_CHAT, is_compound=False, source="rule")
    return None


# -- LLM fallback ----------------------------------------------------------
_CLASSIFIER_TEMPLATE = """You are an intent router for an internal enterprise assistant. Classify the user's message into exactly one of these categories:

- company_policy: questions about company-wide policies or written company documents (leave policy, password policy, security policy, HR policy, etc.)
- employee_leave_balance: the user asking about THEIR OWN leave balance or how many leave days they personally have
- employee_profile: the user asking about THEIR OWN profile (employee ID, department, designation, join date)
- reporting_manager: the user asking who THEIR OWN reporting manager is
- attendance: the user asking about THEIR OWN attendance records
- holiday_calendar: the user asking about the company holiday calendar
- my_leave_requests: the user asking about the STATUS of a leave request/application they submitted (pending/approved/rejected) - not their balance, the request's status
- org_leave_summary: an admin/HR question about WHO ON THE TEAM is on leave, or a leave summary across multiple employees (not just the user's own leave)
- team_roster: an admin/HR question asking for a list of employees / team members / who works in a department
- pending_approvals: an admin/HR question asking which leave requests are still awaiting approval
- org_leave_calendar: an admin/HR question about a team/org leave calendar - who is out on a given day or date range
- hr_analytics: an admin/HR question about headcount, department breakdowns, or org-wide leave trends
- admin_approve_leave: an admin/HR instruction to APPROVE a specific employee's pending leave request (e.g. "approve Ada's leave request") - an instruction to act, not a question
- admin_reject_leave: an admin/HR instruction to REJECT or deny a specific employee's pending leave request - an instruction to act, not a question
- general_chat: greetings, small talk, thanks, or questions about the assistant itself
- unknown: anything that does not clearly fit one of the above, or is unrelated to company knowledge or the user's own employee data

Respond with ONLY a JSON object, no other text, in exactly this shape:
{{"intent": "<one of the category names above, exactly as written>", "is_compound": <true if the message asks for more than one distinct thing that would need different categories, otherwise false>}}

Message: {question}"""


def _get_classifier_llm():
    """A small, temperature-0 LLM dedicated to classification - kept
    separate from RAGChain's generation LLM so its temperature can't drift
    from 0, and so a classification call is never mistaken for a chat call."""
    if USE_GROQ_API and GROQ_API_KEY:
        from langchain_groq import ChatGroq
        return ChatGroq(model=GROQ_MODEL, api_key=GROQ_API_KEY, temperature=0, max_tokens=80)

    from langchain_ollama import ChatOllama
    return ChatOllama(model=LLM_MODEL, base_url=OLLAMA_BASE_URL, temperature=0, num_predict=80)


def _parse_classifier_json(raw: str) -> Optional[Tuple[str, bool]]:
    text = raw.strip()
    if text.startswith("```"):
        text = text.strip("`")
        if text.lower().startswith("json"):
            text = text[4:]
        text = text.strip()

    try:
        data = json.loads(text)
    except (json.JSONDecodeError, ValueError):
        return None

    if not isinstance(data, dict):
        return None

    intent = data.get("intent")
    is_compound = data.get("is_compound", False)
    if not isinstance(intent, str) or not isinstance(is_compound, bool):
        return None
    return intent, is_compound


async def _classify_via_llm(question: str) -> IntentResult:
    safe_question = question.replace("{", "{{").replace("}", "}}")
    prompt = _CLASSIFIER_TEMPLATE.format(question=safe_question)

    try:
        llm = _get_classifier_llm()
        response = await asyncio.to_thread(llm.invoke, prompt)
        raw = response.content if hasattr(response, "content") else str(response)
    except Exception as exc:
        console.print(f"[yellow][router] classifier LLM call failed: {exc}[/yellow]")
        return IntentResult(intent=IntentCategory.UNKNOWN, is_compound=False, source="llm_error")

    parsed = _parse_classifier_json(raw)
    if parsed is None:
        return IntentResult(intent=IntentCategory.UNKNOWN, is_compound=False, source="llm_invalid")

    intent_str, is_compound = parsed
    try:
        intent = IntentCategory(intent_str)
    except ValueError:
        return IntentResult(intent=IntentCategory.UNKNOWN, is_compound=False, source="llm_invalid")

    return IntentResult(intent=intent, is_compound=is_compound, source="llm")


# -- Public entry point ----------------------------------------------------
async def classify(question: str) -> IntentResult:
    rule_result = _classify_via_rules(question)
    if rule_result is not None:
        return rule_result
    return await _classify_via_llm(question)
