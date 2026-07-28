import mcp_server.server as mcp_server_module
import rag_chain
from rag_chain import RAGResponse
from router.dispatcher import dispatch
from router.intents import DestinationType, RouteTarget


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
    role = "employee"


async def test_dispatch_general(monkeypatch):
    class FakeChain:
        def answer_general(self, question, memory):
            return RAGResponse(answer="Hello there!")

    monkeypatch.setattr(rag_chain, "get_rag_chain", lambda: FakeChain())

    result = await dispatch(RouteTarget(DestinationType.GENERAL), FakeUser(), "hi", FakeMemory())
    assert result.answer == "Hello there!"
    assert result.error_type is None


async def test_dispatch_rag(monkeypatch):
    class FakeChain:
        def answer_from_documents(self, question, memory):
            return RAGResponse(answer="Policy text", sources=[{"file": "handbook.pdf"}], retrieved_chunks=3)

    monkeypatch.setattr(rag_chain, "get_rag_chain", lambda: FakeChain())

    result = await dispatch(RouteTarget(DestinationType.RAG), FakeUser(), "what is the policy", FakeMemory())
    assert result.answer == "Policy text"
    assert result.retrieved_chunks == 3
    assert result.error_type is None


async def test_dispatch_rag_error_is_flagged_but_not_raised(monkeypatch):
    class FakeChain:
        def answer_from_documents(self, question, memory):
            return RAGResponse(answer="[!] Error: boom", error="boom")

    monkeypatch.setattr(rag_chain, "get_rag_chain", lambda: FakeChain())

    result = await dispatch(RouteTarget(DestinationType.RAG), FakeUser(), "what is the policy", FakeMemory())
    assert result.error_type == "rag_error"


async def test_dispatch_mcp_success_never_passes_an_employee_identifier(monkeypatch):
    captured = {}

    async def fake_call_tool(tool_name, user):
        captured["tool_name"] = tool_name
        captured["user"] = user
        return {"status": "ok", "result": {"balances": [
            {"leave_type": "Sick Leave", "balance": 6, "booked": None},
        ]}}

    monkeypatch.setattr(mcp_server_module, "call_tool", fake_call_tool)

    memory = FakeMemory()
    target = RouteTarget(DestinationType.MCP_TOOL, tool_name="get_leave_balance")
    result = await dispatch(target, FakeUser(), "how many leaves do I have", memory)

    # The only thing threaded into call_tool is the tool name and the
    # server-side user object - never anything derived from the question.
    assert captured["tool_name"] == "get_leave_balance"
    assert captured["user"].zuid == "test-zuid"
    assert "Sick Leave" in result.answer
    assert result.error_type is None
    assert memory.human == ["how many leaves do I have"]
    assert memory.ai == [result.answer]


async def test_dispatch_mcp_identity_error_never_leaks_internals(monkeypatch):
    async def fake_call_tool(tool_name, user):
        return {"status": "error", "error_type": "identity", "error": "No stored Zoho credentials"}

    monkeypatch.setattr(mcp_server_module, "call_tool", fake_call_tool)

    target = RouteTarget(DestinationType.MCP_TOOL, tool_name="get_leave_balance")
    result = await dispatch(target, FakeUser(), "how many leaves do I have", FakeMemory())

    assert result.error_type == "identity"
    assert "zoho" not in result.answer.lower()
    assert "sign in again" in result.answer.lower()


async def test_dispatch_mcp_role_gated_tool_denies_non_admin_without_calling_call_tool(monkeypatch):
    call_tool_invoked = {"value": False}

    async def fake_call_tool(tool_name, user):
        call_tool_invoked["value"] = True
        return {"status": "ok", "result": {}}

    monkeypatch.setattr(mcp_server_module, "call_tool", fake_call_tool)

    target = RouteTarget(DestinationType.MCP_TOOL, tool_name="get_org_leave_summary", required_role="admin")
    memory = FakeMemory()
    result = await dispatch(target, FakeUser(), "who's on leave this week", memory)

    assert call_tool_invoked["value"] is False, "role-gated tools must never be invoked for a non-matching role"
    assert result.error_type == "forbidden"
    assert memory.human == ["who's on leave this week"]
    assert memory.ai == [result.answer]


async def test_dispatch_mcp_role_gated_tool_allows_matching_role(monkeypatch):
    async def fake_call_tool(tool_name, user):
        return {"status": "ok", "result": {"roster": [{"name": "Ada", "email": "ada@x.com", "department": None, "designation": None}]}}

    monkeypatch.setattr(mcp_server_module, "call_tool", fake_call_tool)

    class AdminUser(FakeUser):
        role = "admin"

    target = RouteTarget(DestinationType.MCP_TOOL, tool_name="list_team_roster", required_role="admin")
    result = await dispatch(target, AdminUser(), "list my team", FakeMemory())

    assert result.error_type is None
    assert "Ada" in result.answer


async def test_dispatch_unavailable_intent_does_not_crash():
    # Regression test: this branch previously called an undefined `_record`
    # (renamed to record_turn elsewhere but this call site was missed),
    # which would raise NameError the first time an unbuilt intent
    # (e.g. attendance) was ever actually routed here.
    memory = FakeMemory()
    result = await dispatch(RouteTarget(DestinationType.UNAVAILABLE), FakeUser(), "when is the next holiday", memory)

    assert "roadmap" in result.answer.lower()
    assert memory.human == ["when is the next holiday"]
    assert memory.ai == [result.answer]
