import rag_chain
from rag_chain import RAGResponse
from router import chat_orchestrator
from router.dispatcher import DispatchResult
from router.intent_classifier import IntentResult
from router.intents import IntentCategory


class FakeMemory:
    def __init__(self):
        self.human = []
        self.ai = []

    def add_human_message(self, msg):
        self.human.append(msg)

    def add_ai_message(self, msg):
        self.ai.append(msg)


class FakeUser:
    zuid = "test-zuid"
    email = "test@example.com"


def _fake_classify(result: IntentResult):
    async def _classify(question):
        return result
    return _classify


async def test_compound_question_short_circuits_before_dispatch(monkeypatch):
    monkeypatch.setattr(
        chat_orchestrator.intent_classifier, "classify",
        _fake_classify(IntentResult(intent=IntentCategory.UNKNOWN, is_compound=True, source="rule")),
    )
    dispatch_called = {"value": False}

    async def fake_dispatch(*args, **kwargs):
        dispatch_called["value"] = True
        return DispatchResult(answer="should not happen")

    monkeypatch.setattr(chat_orchestrator, "dispatch", fake_dispatch)

    memory = FakeMemory()
    result = await chat_orchestrator.handle_chat_request(FakeUser(), "irrelevant text", memory)

    assert dispatch_called["value"] is False
    assert "one thing at a time" in result.answer.lower()
    assert memory.human == ["irrelevant text"]
    assert memory.ai == [result.answer]


async def test_unknown_intent_short_circuits_before_dispatch(monkeypatch):
    monkeypatch.setattr(
        chat_orchestrator.intent_classifier, "classify",
        _fake_classify(IntentResult(intent=IntentCategory.UNKNOWN, is_compound=False, source="llm_invalid")),
    )
    dispatch_called = {"value": False}

    async def fake_dispatch(*args, **kwargs):
        dispatch_called["value"] = True
        return DispatchResult(answer="should not happen")

    monkeypatch.setattr(chat_orchestrator, "dispatch", fake_dispatch)

    result = await chat_orchestrator.handle_chat_request(FakeUser(), "gibberish", FakeMemory())

    assert dispatch_called["value"] is False
    assert "not sure" in result.answer.lower()


async def test_resolved_intent_reaches_dispatch_with_the_right_target(monkeypatch):
    monkeypatch.setattr(
        chat_orchestrator.intent_classifier, "classify",
        _fake_classify(IntentResult(intent=IntentCategory.EMPLOYEE_LEAVE_BALANCE, is_compound=False, source="rule")),
    )
    captured = {}

    async def fake_dispatch(target, user, question, memory):
        captured["target"] = target
        captured["user"] = user
        return DispatchResult(answer="12 days left")

    monkeypatch.setattr(chat_orchestrator, "dispatch", fake_dispatch)

    result = await chat_orchestrator.handle_chat_request(FakeUser(), "how many leaves do I have", FakeMemory())

    assert result.answer == "12 days left"
    assert captured["target"].tool_name == "get_leave_balance"
    assert captured["user"].zuid == "test-zuid"


async def test_legacy_mode_bypasses_the_router_entirely(monkeypatch):
    monkeypatch.setattr(chat_orchestrator, "ENABLE_INTELLIGENT_ROUTING", False)

    classify_called = {"value": False}

    async def fake_classify(question):
        classify_called["value"] = True
        return IntentResult(intent=IntentCategory.UNKNOWN, is_compound=False, source="rule")

    monkeypatch.setattr(chat_orchestrator.intent_classifier, "classify", fake_classify)

    class FakeChain:
        def answer_general(self, question, memory):
            return RAGResponse(answer="hi!")

        def answer_from_documents(self, question, memory):
            return RAGResponse(answer="doc answer")

    monkeypatch.setattr(rag_chain, "get_rag_chain", lambda: FakeChain())
    monkeypatch.setattr(rag_chain, "is_general_query", lambda q: True)

    result = await chat_orchestrator.handle_chat_request(FakeUser(), "hi", FakeMemory())

    assert classify_called["value"] is False, "legacy mode must never touch the router's classifier"
    assert result.answer == "hi!"
