# ============================================================
# router/dispatcher.py - Execute a resolved route
#
# The only module that actually calls RAGChain or the MCP tool dispatcher.
# Failures from either are caught here and turned into the same
# DispatchResult shape - callers never have to know which engine ran, or
# that one of them failed.
# ============================================================

import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional

sys.path.append(str(Path(__file__).parent.parent))
from auth.dependencies import CurrentUser

from . import response_formatter as fmt
from .intents import DestinationType, RouteTarget


@dataclass
class DispatchResult:
    answer: str
    sources: List[Dict[str, Any]] = field(default_factory=list)
    retrieved_chunks: int = 0
    # None on success; a short machine-readable tag on failure (e.g.
    # "identity", "zoho_people", "rag_error") - observability.py logs this,
    # it is never shown to the user (response_formatter already turned the
    # underlying error into a friendly answer by this point).
    error_type: Optional[str] = None


def record_turn(memory, question: str, answer: str) -> None:
    memory.add_human_message(question)
    memory.add_ai_message(answer)


async def dispatch(target: RouteTarget, user: CurrentUser, question: str, memory) -> DispatchResult:
    if target.destination == DestinationType.GENERAL:
        from rag_chain import get_rag_chain
        response = get_rag_chain().answer_general(question, memory)
        return DispatchResult(
            answer=response.answer,
            error_type="general_error" if response.error else None,
        )

    if target.destination == DestinationType.RAG:
        from rag_chain import get_rag_chain
        response = get_rag_chain().answer_from_documents(question, memory)
        return DispatchResult(
            answer=response.answer,
            sources=response.sources,
            retrieved_chunks=response.retrieved_chunks,
            error_type="rag_error" if response.error else None,
        )

    if target.destination == DestinationType.MCP_TOOL:
        if target.required_role and user.role != target.required_role:
            # Registered but role-gated (e.g. an admin-only org report) -
            # a plain employee asking is a normal, expected case, not an
            # error - same "not something I can help with" tone as
            # UNAVAILABLE, never a system-y "403 forbidden" message.
            answer = fmt.format_forbidden()
            record_turn(memory, question, answer)
            return DispatchResult(answer=answer, error_type="forbidden")

        from mcp_server.server import call_tool
        from mcp_server.tools import current_question

        # Read only by the two admin chat-action tools (approve/reject a
        # named pending request) - see mcp_server/tools.py's current_question
        # docstring for why this is a ContextVar rather than a third handler
        # argument threaded through every tool.
        token = current_question.set(question)
        try:
            outcome = await call_tool(target.tool_name, user)
        finally:
            current_question.reset(token)
        if outcome.get("status") == "ok":
            answer = fmt.format_mcp_result(target.tool_name, outcome.get("result", {}))
            error_type = None
        else:
            error_type = outcome.get("error_type") or "mcp_error"
            answer = fmt.format_mcp_error(error_type, outcome.get("error", ""))
        record_turn(memory, question, answer)
        return DispatchResult(answer=answer, error_type=error_type)

    # DestinationType.UNAVAILABLE - a registered-but-unbuilt intent
    # (e.g. attendance) or an unrecognized one falling through the registry.
    # Not an error - a graceful, expected "not built yet" response.
    answer = fmt.format_unavailable()
    record_turn(memory, question, answer)
    return DispatchResult(answer=answer)
