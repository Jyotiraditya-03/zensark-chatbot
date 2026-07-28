# Rule layer: pure string matching, no mocking needed, must never touch
# an LLM. LLM fallback: the LLM itself is mocked - these tests exist to
# prove the *contract* (constrained enum, invalid output -> Unknown, never
# a crash) rather than to test real Groq output.
import pytest

from router import intent_classifier
from router.intents import IntentCategory

RULE_CASES = [
    ("What is the leave policy?", IntentCategory.COMPANY_POLICY, False),
    ("What is our password policy?", IntentCategory.COMPANY_POLICY, False),
    ("How many leaves do I have?", IntentCategory.EMPLOYEE_LEAVE_BALANCE, False),
    ("How many leaves do I have left?", IntentCategory.EMPLOYEE_LEAVE_BALANCE, False),
    ("Who is my reporting manager?", IntentCategory.REPORTING_MANAGER, False),
    ("What is my department?", IntentCategory.EMPLOYEE_PROFILE, False),
    ("Hi there", IntentCategory.GENERAL_CHAT, False),
    ("hello", IntentCategory.GENERAL_CHAT, False),
    ("thanks a lot", IntentCategory.GENERAL_CHAT, False),
    ("What is the leave policy and how many leaves do I have?", IntentCategory.UNKNOWN, True),
    # A greeting stapled onto one real question is not compound.
    ("hi, what's the leave policy?", IntentCategory.COMPANY_POLICY, False),
    ("Who's on leave this week?", IntentCategory.ORG_LEAVE_SUMMARY, False),
    ("Can I get the team leave summary for July?", IntentCategory.ORG_LEAVE_SUMMARY, False),
    ("Show me the team roster", IntentCategory.TEAM_ROSTER, False),
    ("List of employees in Engineering", IntentCategory.TEAM_ROSTER, False),
    ("What's my attendance history?", IntentCategory.ATTENDANCE, False),
    ("Can I see the company holiday calendar?", IntentCategory.HOLIDAY_CALENDAR, False),
    ("Is my leave approved yet?", IntentCategory.MY_LEAVE_REQUESTS, False),
    ("What's the status of my leave application?", IntentCategory.MY_LEAVE_REQUESTS, False),
    ("Pull up the leave calendar for the team", IntentCategory.ORG_LEAVE_CALENDAR, False),
    ("Show me the leave requests to approve", IntentCategory.PENDING_APPROVALS, False),
    ("What's our current headcount?", IntentCategory.HR_ANALYTICS, False),
    ("Please approve the leave request", IntentCategory.ADMIN_APPROVE_LEAVE, False),
    ("Reject the leave request", IntentCategory.ADMIN_REJECT_LEAVE, False),
]


@pytest.mark.parametrize("question,expected_intent,expected_compound", RULE_CASES)
async def test_rule_layer_classification(question, expected_intent, expected_compound):
    result = await intent_classifier.classify(question)
    assert result.intent == expected_intent
    assert result.is_compound is expected_compound
    assert result.source == "rule"


class _FakeResponse:
    def __init__(self, content: str):
        self.content = content


async def test_llm_fallback_used_only_when_no_rule_matches(monkeypatch):
    called = {"value": False}

    class FakeLLM:
        def invoke(self, prompt):
            called["value"] = True
            return _FakeResponse('{"intent": "unknown", "is_compound": false}')

    monkeypatch.setattr(intent_classifier, "_get_classifier_llm", lambda: FakeLLM())

    result = await intent_classifier.classify("Can you sort my inbox?")

    assert called["value"] is True
    assert result.intent == IntentCategory.UNKNOWN
    assert result.source == "llm"


async def test_llm_fallback_rejects_intent_outside_the_enum(monkeypatch):
    class FakeLLM:
        def invoke(self, prompt):
            return _FakeResponse('{"intent": "make_coffee", "is_compound": false}')

    monkeypatch.setattr(intent_classifier, "_get_classifier_llm", lambda: FakeLLM())

    result = await intent_classifier.classify("Something with no rule match")

    assert result.intent == IntentCategory.UNKNOWN
    assert result.source == "llm_invalid"


async def test_llm_fallback_rejects_malformed_json(monkeypatch):
    class FakeLLM:
        def invoke(self, prompt):
            return _FakeResponse("not json at all")

    monkeypatch.setattr(intent_classifier, "_get_classifier_llm", lambda: FakeLLM())

    result = await intent_classifier.classify("Something with no rule match")

    assert result.intent == IntentCategory.UNKNOWN
    assert result.source == "llm_invalid"


async def test_llm_fallback_survives_a_call_failure(monkeypatch):
    class FakeLLM:
        def invoke(self, prompt):
            raise RuntimeError("network down")

    monkeypatch.setattr(intent_classifier, "_get_classifier_llm", lambda: FakeLLM())

    result = await intent_classifier.classify("Something with no rule match")

    assert result.intent == IntentCategory.UNKNOWN
    assert result.source == "llm_error"


async def test_llm_fallback_strips_markdown_code_fences(monkeypatch):
    class FakeLLM:
        def invoke(self, prompt):
            return _FakeResponse('```json\n{"intent": "company_policy", "is_compound": false}\n```')

    monkeypatch.setattr(intent_classifier, "_get_classifier_llm", lambda: FakeLLM())

    result = await intent_classifier.classify("Something with no rule match")

    assert result.intent == IntentCategory.COMPANY_POLICY
    assert result.source == "llm"
