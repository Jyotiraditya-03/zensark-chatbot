# ============================================================
# router/chat_orchestrator.py - The full Phase 4 request lifecycle
#
# The only thing api.py calls for chat. By the time this runs,
# authentication and session validation have already happened (FastAPI's
# Depends(get_current_user) on the route). This owns everything after
# that: classify -> resolve -> dispatch -> uniform result.
# ============================================================

import sys
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List

sys.path.append(str(Path(__file__).parent.parent))
from auth.dependencies import CurrentUser
from config import ENABLE_INTELLIGENT_ROUTING

from . import intent_classifier
from . import response_formatter as fmt
from .dispatcher import dispatch, record_turn
from .intents import IntentCategory
from .observability import log_routing_decision
from .routing_engine import resolve


def _ms(start: float) -> float:
    return round((time.perf_counter() - start) * 1000, 1)


@dataclass
class ChatOrchestratorResult:
    answer: str
    sources: List[Dict[str, Any]] = field(default_factory=list)
    retrieved_chunks: int = 0


async def _legacy_handle(question: str, memory) -> ChatOrchestratorResult:
    """ENABLE_INTELLIGENT_ROUTING=false: Phase 3 behavior, always RAG except
    small talk. A rollback valve, not the normal path."""
    from rag_chain import get_rag_chain, is_general_query

    chain = get_rag_chain()
    response = chain.answer_general(question, memory) if is_general_query(question) \
        else chain.answer_from_documents(question, memory)
    return ChatOrchestratorResult(
        answer=response.answer,
        sources=response.sources,
        retrieved_chunks=response.retrieved_chunks,
    )


async def handle_chat_request(user: CurrentUser, question: str, memory) -> ChatOrchestratorResult:
    if not ENABLE_INTELLIGENT_ROUTING:
        return await _legacy_handle(question, memory)

    classify_start = time.perf_counter()
    classification = await intent_classifier.classify(question)
    classify_ms = _ms(classify_start)

    if classification.is_compound:
        answer = fmt.format_compound()
        record_turn(memory, question, answer)
        log_routing_decision(
            zuid=user.zuid, intent=classification.intent.value, destination="compound",
            method=classification.source, classify_ms=classify_ms, status="compound",
        )
        return ChatOrchestratorResult(answer=answer)

    if classification.intent == IntentCategory.UNKNOWN:
        answer = fmt.format_unknown()
        record_turn(memory, question, answer)
        log_routing_decision(
            zuid=user.zuid, intent=classification.intent.value, destination="unknown",
            method=classification.source, classify_ms=classify_ms, status="unknown",
        )
        return ChatOrchestratorResult(answer=answer)

    target = resolve(classification.intent)

    dispatch_start = time.perf_counter()
    result = await dispatch(target, user, question, memory)
    dispatch_ms = _ms(dispatch_start)

    log_routing_decision(
        zuid=user.zuid,
        intent=classification.intent.value,
        destination=target.destination.value,
        method=classification.source,
        classify_ms=classify_ms,
        dispatch_ms=dispatch_ms,
        status="error" if result.error_type else "ok",
        error_type=result.error_type,
    )

    return ChatOrchestratorResult(
        answer=result.answer,
        sources=result.sources,
        retrieved_chunks=result.retrieved_chunks,
    )
