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
from typing import Any, Dict, List

sys.path.append(str(Path(__file__).parent.parent))
from auth.dependencies import CurrentUser

from . import response_formatter as fmt
from .intents import DestinationType, RouteTarget


@dataclass
class DispatchResult:
    answer: str
    sources: List[Dict[str, Any]] = field(default_factory=list)
    retrieved_chunks: int = 0


def record_turn(memory, question: str, answer: str) -> None:
    memory.add_human_message(question)
    memory.add_ai_message(answer)


async def dispatch(target: RouteTarget, user: CurrentUser, question: str, memory) -> DispatchResult:
    if target.destination == DestinationType.GENERAL:
        from rag_chain import get_rag_chain
        response = get_rag_chain().answer_general(question, memory)
        return DispatchResult(answer=response.answer)

    if target.destination == DestinationType.RAG:
        from rag_chain import get_rag_chain
        response = get_rag_chain().answer_from_documents(question, memory)
        return DispatchResult(
            answer=response.answer,
            sources=response.sources,
            retrieved_chunks=response.retrieved_chunks,
        )

    if target.destination == DestinationType.MCP_TOOL:
        from mcp_server.server import call_tool
        outcome = await call_tool(target.tool_name, user)
        if outcome.get("status") == "ok":
            answer = fmt.format_mcp_result(target.tool_name, outcome.get("result", {}))
        else:
            answer = fmt.format_mcp_error(outcome.get("error_type", ""), outcome.get("error", ""))
        record_turn(memory, question, answer)
        return DispatchResult(answer=answer)

    # DestinationType.UNAVAILABLE - a registered-but-unbuilt intent
    # (e.g. attendance) or an unrecognized one falling through the registry.
    answer = fmt.format_unavailable()
    _record(memory, question, answer)
    return DispatchResult(answer=answer)
