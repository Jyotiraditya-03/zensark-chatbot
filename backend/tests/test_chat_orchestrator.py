# Tests the Phase 10 agent loop in router/chat_orchestrator.py. The real
# LLM call is mocked (FakeLLM/FakeAIMessage below stand in for
# ChatGroq.bind_tools().ainvoke()) - these tests prove the loop's CONTROL
# FLOW (tool-call handling, role-based tool filtering, source/chunk
# bookkeeping, the iteration cap, legacy-mode bypass), not real model
# behavior.
import rag_chain
from auth.dependencies import CurrentUser
from router import chat_orchestrator
import mcp_server.tools as mcp_tools_module


def _employee_user() -> CurrentUser:
    return CurrentUser(zuid="z1", email="ada@zensark.com", name="Ada", role="employee", auth_method="zoho_oauth")


def _admin_user() -> CurrentUser:
    return CurrentUser(zuid="z2", email="admin@zensark.com", name="Admin", role="admin", auth_method="zoho_oauth")


class FakeMemory:
    def __init__(self):
        self.messages = []
        self.human = []
        self.ai = []

    def add_human_message(self, msg):
        self.human.append(msg)
        self.messages.append(type("M", (), {"role": "human", "content": msg})())

    def add_ai_message(self, msg):
        self.ai.append(msg)
        self.messages.append(type("M", (), {"role": "assistant", "content": msg})())


class FakeAIMessage:
    def __init__(self, content="", tool_calls=None):
        self.content = content
        self.tool_calls = tool_calls or []


class FakeLLMWithTools:
    """`responses` items are either a FakeAIMessage to return, or an
    exception instance to raise (used to simulate Groq's malformed-tool-
    call 400s for the retry tests below). `.bind(temperature=...)` just
    records the kwargs and returns self - retry attempts share the same
    response queue, they don't need genuinely distinct bound clients."""

    def __init__(self, responses, captured):
        self._responses = list(responses)
        self._captured = captured

    def bind(self, **kwargs):
        self._captured.setdefault("binds", []).append(kwargs)
        return self

    async def ainvoke(self, messages):
        self._captured["messages"] = messages
        item = self._responses.pop(0)
        if isinstance(item, BaseException):
            raise item
        return item


class FakeLLM:
    """Stands in for rag_chain.get_llm()'s return value. `responses` is
    the queue of FakeAIMessage objects the bound-tools client returns, one
    per .ainvoke() call, in order."""

    def __init__(self, responses):
        self.responses = responses
        self.captured = {}
        self.bound_tool_names = None

    def bind_tools(self, tools):
        self.bound_tool_names = [t["function"]["name"] for t in tools]
        return FakeLLMWithTools(self.responses, self.captured)

    async def ainvoke(self, messages):
        # Only reached by the "hit MAX_TOOL_ITERATIONS" forced-final-call path.
        return FakeAIMessage(content="forced final answer")


async def test_no_tool_call_returns_the_direct_reply(monkeypatch):
    fake_llm = FakeLLM([FakeAIMessage(content="Hi there!")])
    monkeypatch.setattr(rag_chain, "get_llm", lambda: fake_llm)

    memory = FakeMemory()
    result = await chat_orchestrator.handle_chat_request(_employee_user(), "hello", memory)

    assert result.answer == "Hi there!"
    assert memory.human == ["hello"]
    assert memory.ai == ["Hi there!"]


async def test_a_tool_call_is_executed_and_fed_back(monkeypatch):
    fake_llm = FakeLLM([
        FakeAIMessage(tool_calls=[{"name": "get_leave_balance", "args": {}, "id": "call_1"}]),
        FakeAIMessage(content="You have 12 days of Earned Leave."),
    ])
    monkeypatch.setattr(rag_chain, "get_llm", lambda: fake_llm)

    async def fake_call_tool(tool_name, user, args=None):
        assert tool_name == "get_leave_balance"
        return {"status": "ok", "result": {"balances": [{"leave_type": "Earned Leave", "balance": 12}]}}

    monkeypatch.setattr(chat_orchestrator, "call_tool", fake_call_tool)

    result = await chat_orchestrator.handle_chat_request(_employee_user(), "how many leaves do I have", FakeMemory())

    assert "12 days" in result.answer


async def test_agent_recovers_from_a_hallucinated_tool_name(monkeypatch):
    # Groq's tool-calling is prompt-based text-tag parsing (see the
    # malformed-tool-call retry tests below), not grammar-constrained
    # decoding - nothing guarantees the model only ever names a tool it was
    # actually offered (_build_tool_schemas filters what's OFFERED, not what
    # the model is capable of saying). Deliberately does NOT monkeypatch
    # call_tool, so this exercises the real mcp_server.server.call_tool and
    # its ToolNotFoundError, not a stand-in - the turn must recover and
    # keep going, never crash.
    fake_llm = FakeLLM([
        FakeAIMessage(tool_calls=[{"name": "definitely_not_a_real_tool", "args": {}, "id": "call_1"}]),
        FakeAIMessage(content="I couldn't do that, but here's what I can help with instead."),
    ])
    monkeypatch.setattr(rag_chain, "get_llm", lambda: fake_llm)

    result = await chat_orchestrator.handle_chat_request(_employee_user(), "do something weird", FakeMemory())

    assert "couldn't do that" in result.answer.lower()


async def test_employee_never_gets_offered_admin_only_tools(monkeypatch):
    fake_llm = FakeLLM([FakeAIMessage(content="ok")])
    monkeypatch.setattr(rag_chain, "get_llm", lambda: fake_llm)

    await chat_orchestrator.handle_chat_request(_employee_user(), "what's our headcount", FakeMemory())

    assert "get_hr_analytics_summary" not in fake_llm.bound_tool_names
    assert "list_team_roster" not in fake_llm.bound_tool_names
    assert "get_leave_balance" in fake_llm.bound_tool_names


async def test_admin_is_offered_admin_only_tools(monkeypatch):
    fake_llm = FakeLLM([FakeAIMessage(content="ok")])
    monkeypatch.setattr(rag_chain, "get_llm", lambda: fake_llm)

    await chat_orchestrator.handle_chat_request(_admin_user(), "what's our headcount", FakeMemory())

    assert "get_hr_analytics_summary" in fake_llm.bound_tool_names
    assert "list_team_roster" in fake_llm.bound_tool_names


async def test_manager_is_offered_approver_tools_but_not_admin_only_ones(monkeypatch):
    import auth.dependencies as deps_module

    fake_llm = FakeLLM([FakeAIMessage(content="ok")])
    monkeypatch.setattr(rag_chain, "get_llm", lambda: fake_llm)
    monkeypatch.setattr(deps_module.employee_directory, "is_manager", lambda email: email == "ada@zensark.com")

    await chat_orchestrator.handle_chat_request(_employee_user(), "how are my reports doing on leave", FakeMemory())

    # get_org_leave_summary/list_pending_leave_requests are required_role=
    # "approver" (admin OR a manager) - a manager gets these even without
    # the admin role, but still never the fully admin-only tools.
    assert "get_org_leave_summary" in fake_llm.bound_tool_names
    assert "list_pending_leave_requests" in fake_llm.bound_tool_names
    assert "get_hr_analytics_summary" not in fake_llm.bound_tool_names
    assert "list_team_roster" not in fake_llm.bound_tool_names


async def test_search_company_documents_populates_sources_and_chunks(monkeypatch):
    fake_llm = FakeLLM([
        FakeAIMessage(tool_calls=[{"name": "search_company_documents", "args": {"query": "leave policy"}, "id": "call_1"}]),
        FakeAIMessage(content="Here's the leave policy."),
    ])
    monkeypatch.setattr(rag_chain, "get_llm", lambda: fake_llm)

    class FakeDoc:
        def __init__(self, content, metadata):
            self.page_content = content
            self.metadata = metadata

    import retriever

    def fake_search_documents(query, top_k=5):
        return [(FakeDoc("Leave policy text", {"source_file": "handbook.pdf", "file_type": "pdf"}), 0.9)]

    monkeypatch.setattr(retriever, "search_documents", fake_search_documents)

    result = await chat_orchestrator.handle_chat_request(_employee_user(), "what's the leave policy", FakeMemory())

    assert result.answer == "Here's the leave policy."
    assert result.retrieved_chunks == 1
    assert result.sources[0]["file"] == "handbook.pdf"


async def test_hitting_the_iteration_cap_forces_a_final_text_only_call(monkeypatch):
    # Every bound-tools call keeps requesting a tool - never resolves on
    # its own within MAX_TOOL_ITERATIONS, so the loop must fall back to a
    # plain (no-tools) final call rather than looping forever.
    responses = [
        FakeAIMessage(tool_calls=[{"name": "get_leave_balance", "args": {}, "id": f"call_{i}"}])
        for i in range(chat_orchestrator.MAX_TOOL_ITERATIONS)
    ]
    fake_llm = FakeLLM(responses)
    monkeypatch.setattr(rag_chain, "get_llm", lambda: fake_llm)

    async def fake_call_tool(tool_name, user, args=None):
        return {"status": "ok", "result": {"balances": []}}

    monkeypatch.setattr(chat_orchestrator, "call_tool", fake_call_tool)

    result = await chat_orchestrator.handle_chat_request(_employee_user(), "loop forever", FakeMemory())

    assert result.answer == "forced final answer"


async def test_a_failed_turn_never_gets_recorded_into_memory(monkeypatch):
    class FailingLLM:
        def bind_tools(self, tools):
            raise RuntimeError("boom")

    monkeypatch.setattr(rag_chain, "get_llm", lambda: FailingLLM())

    memory = FakeMemory()
    try:
        await chat_orchestrator.handle_chat_request(_employee_user(), "hello", memory)
        assert False, "expected the exception to propagate"
    except RuntimeError:
        pass

    assert memory.human == []
    assert memory.ai == []


async def test_legacy_mode_bypasses_the_agent_entirely(monkeypatch):
    monkeypatch.setattr(chat_orchestrator, "ENABLE_INTELLIGENT_ROUTING", False)

    llm_called = {"value": False}

    def fake_get_llm():
        llm_called["value"] = True
        raise AssertionError("legacy mode must never touch the agent's LLM")

    monkeypatch.setattr(rag_chain, "get_llm", fake_get_llm)

    class FakeChain:
        def answer_general(self, question, memory):
            return rag_chain.RAGResponse(answer="hi!")

        def answer_from_documents(self, question, memory):
            return rag_chain.RAGResponse(answer="doc answer")

    monkeypatch.setattr(rag_chain, "get_rag_chain", lambda: FakeChain())
    monkeypatch.setattr(rag_chain, "is_general_query", lambda q: True)

    result = await chat_orchestrator.handle_chat_request(_employee_user(), "hi", FakeMemory())

    assert llm_called["value"] is False
    assert result.answer == "hi!"


# -- Groq malformed-tool-call retry (chat_orchestrator._ainvoke_with_tool_call_retry) --
# Groq's Llama tool-calling occasionally malforms its own call tag (a
# stochastic sampling slip, not a deterministic bug - see the function's
# own docstring), surfacing as a 400 groq.BadRequestError with error code
# "tool_use_failed". These tests fake that exact exception shape rather
# than a generic Exception, since the retry must be narrowly scoped to it.
import httpx
from groq import BadRequestError as GroqBadRequestError


def _fake_groq_bad_request(code: str, message: str = "tool call validation failed") -> GroqBadRequestError:
    request = httpx.Request("POST", "https://api.groq.com/openai/v1/chat/completions")
    response = httpx.Response(400, request=request)
    return GroqBadRequestError(message, response=response, body={"error": {"code": code, "message": message}})


def test_is_malformed_tool_call_error_matches_only_tool_use_failed():
    assert chat_orchestrator._is_malformed_tool_call_error(_fake_groq_bad_request("tool_use_failed")) is True
    assert chat_orchestrator._is_malformed_tool_call_error(_fake_groq_bad_request("context_length_exceeded")) is False
    assert chat_orchestrator._is_malformed_tool_call_error(RuntimeError("unrelated")) is False


async def test_agent_retries_a_malformed_tool_call_and_succeeds(monkeypatch):
    fake_llm = FakeLLM([
        _fake_groq_bad_request("tool_use_failed"),
        FakeAIMessage(content="Recovered on retry."),
    ])
    monkeypatch.setattr(rag_chain, "get_llm", lambda: fake_llm)

    result = await chat_orchestrator.handle_chat_request(_employee_user(), "hello", FakeMemory())

    assert result.answer == "Recovered on retry."
    # Second attempt must have used a lower, explicit temperature, not the
    # client's own default - confirms the retry actually rebinds, not just
    # reuses the same call.
    assert fake_llm.captured["binds"] == [{"temperature": 0.2}]


async def test_agent_does_not_retry_a_different_400_error(monkeypatch):
    fake_llm = FakeLLM([_fake_groq_bad_request("context_length_exceeded", "too many tokens")])
    monkeypatch.setattr(rag_chain, "get_llm", lambda: fake_llm)

    try:
        await chat_orchestrator.handle_chat_request(_employee_user(), "hello", FakeMemory())
        assert False, "expected the non-matching error to propagate without retrying"
    except GroqBadRequestError:
        pass

    assert "binds" not in fake_llm.captured, "must not retry an error that isn't the malformed-tool-call one"


async def test_agent_degrades_gracefully_after_exhausting_retries(monkeypatch):
    # Reproduces a real live occurrence: Groq's malformed-tool-call error
    # recurred across all 3 retry attempts. Rather than letting that raw
    # exception propagate (api.py's /chat/stream handler would relay its
    # text close to verbatim to the user), the turn must still return a
    # normal, honest answer - never a crash.
    fake_llm = FakeLLM([
        _fake_groq_bad_request("tool_use_failed"),
        _fake_groq_bad_request("tool_use_failed"),
        _fake_groq_bad_request("tool_use_failed"),
    ])
    monkeypatch.setattr(rag_chain, "get_llm", lambda: fake_llm)

    memory = FakeMemory()
    result = await chat_orchestrator.handle_chat_request(_employee_user(), "hello", memory)

    assert "trouble" in result.answer.lower() or "rephrasing" in result.answer.lower()
    # The gracefully-degraded reply still completes the turn normally.
    assert memory.human == ["hello"]
    assert memory.ai == [result.answer]
