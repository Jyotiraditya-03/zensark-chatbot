# ============================================================
# router/chat_orchestrator.py - The full chat request lifecycle (Phase 10)
#
# The only thing api.py calls for chat. By the time this runs,
# authentication and session validation have already happened (FastAPI's
# Depends(get_current_user) on the route).
#
# Phase 4-9 built a hybrid: a rule layer matched common phrasings for free,
# an LLM classified the long tail into a fixed intent enum, a registry
# resolved that enum to exactly one destination, and a template renderer
# turned tool results into sentences - explicitly so the LLM never saw raw
# employee data (see the old response_formatter.py's module docstring).
# That traded real language understanding for a hard privacy guarantee.
#
# Phase 10 (this file) makes the opposite, explicit tradeoff: a real
# tool-calling agent decides which tool(s) to call from actual NLU (no
# keyword patterns to maintain, no "unknown" fallthrough for phrasing the
# rule layer didn't anticipate) and composes the final reply directly from
# the tool results - which means real employee data (leave balances,
# names, dates) now reaches the LLM. That's a deliberate choice, not an
# oversight: multi-field writes chat previously refused to attempt (apply
# leave, regularize attendance) are now something the agent can actually
# do, because a real model can extract several fields from free text far
# more reliably than substring matching ever could.
#
# What's still enforced exactly as before, agent or not:
#   - IDOR-prevention (mcp_server/tools.py): a handler only ever resolves
#     the CALLER's own erecno/data, or an org-wide report; the agent can
#     supply WHAT (dates, a name to match against an already-authorized
#     list) but never WHOSE.
#   - required_role gating (mcp_server/server.py's call_tool): admin/
#     approver-only tools are never even offered to an unauthorized
#     session's agent, and re-checked at execution time regardless.
#   - Audit logging (hr/audit.py) for every write, chat-driven or not.
#   - Sanitized errors: raw Zoho/HTTP exception text never reaches the LLM
#     (mcp_server/server.py strips it before returning a tool result) -
#     the "never leak internal system names" guarantee moved from a
#     template layer to that execution boundary instead.
# ============================================================

import json
import sys
import time
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Any, Dict, List, Optional

from groq import BadRequestError as GroqBadRequestError
from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage

sys.path.append(str(Path(__file__).parent.parent))
from auth.dependencies import CurrentUser, is_approver
from config import AGENT_SYSTEM_PROMPT, ENABLE_INTELLIGENT_ROUTING

from mcp_server.server import ToolNotFoundError, call_tool, is_tool_authorized
from mcp_server.tools import TOOLS
from .observability import log_agent_turn


def _ms(start: float) -> float:
    return round((time.perf_counter() - start) * 1000, 1)


@dataclass
class ChatOrchestratorResult:
    answer: str
    sources: List[Dict[str, Any]] = field(default_factory=list)
    retrieved_chunks: int = 0


async def _legacy_handle(question: str, memory) -> ChatOrchestratorResult:
    """ENABLE_INTELLIGENT_ROUTING=false: plain RAG/general split, no tools,
    no agent - a rollback valve if the agent needs to be turned off without
    a redeploy, same role this flag has always played."""
    from rag_chain import get_rag_chain, is_general_query

    chain = get_rag_chain()
    response = chain.answer_general(question, memory) if is_general_query(question) \
        else chain.answer_from_documents(question, memory)
    return ChatOrchestratorResult(
        answer=response.answer,
        sources=response.sources,
        retrieved_chunks=response.retrieved_chunks,
    )


# -- The one non-Zoho tool: company document search ---------------------
_SEARCH_DOCS_TOOL_NAME = "search_company_documents"

_SEARCH_DOCS_SCHEMA = {
    "type": "function",
    "function": {
        "name": _SEARCH_DOCS_TOOL_NAME,
        "description": (
            "Search indexed company documents - policies, handbooks, procedures, and any "
            "general company/about-us information - for anything about the company itself "
            "that isn't the employee's own personal HR data (use the HR tools for that). "
            "Try this before answering a general question about the company from your own "
            "knowledge - only fall back to a generic answer if it reports nothing found."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "The search query - usually the user's question, or a short paraphrase of it."},
            },
            "required": ["query"],
            "additionalProperties": False,
        },
    },
}


def _search_company_documents(query: str) -> Dict[str, Any]:
    from retriever import search_documents, format_retrieved_docs

    results = search_documents(query)
    if not results:
        return {"found": False, "message": "No relevant documents found in the knowledge base."}

    docs = [doc for doc, _score in results]
    sources: List[Dict[str, Any]] = []
    seen = set()
    for doc in docs:
        source_file = doc.metadata.get("source_file", "Unknown")
        if source_file in seen:
            continue
        seen.add(source_file)
        info: Dict[str, Any] = {"file": source_file, "file_type": doc.metadata.get("file_type", "unknown")}
        if "page" in doc.metadata:
            info["page"] = doc.metadata["page"] + 1
        sources.append(info)

    return {
        "found": True,
        "content": format_retrieved_docs(docs),
        "_sources": sources,
        "_chunk_count": len(docs),
    }


def _build_tool_schemas(user: CurrentUser) -> List[Dict[str, Any]]:
    """Every Zoho tool this specific session is authorized for (checked the
    same way call_tool re-checks it at execution time - see
    mcp_server.server.is_tool_authorized), plus document search, which
    isn't role-gated. Filtering here means the LLM is never even offered a
    tool it isn't allowed to call - defense in depth on top of the
    execution-time check, not a substitute for it."""
    schemas = [_SEARCH_DOCS_SCHEMA]
    for name, spec in TOOLS.items():
        if not is_tool_authorized(spec, user):
            continue
        schemas.append({
            "type": "function",
            "function": {"name": name, "description": spec.description, "parameters": spec.input_schema},
        })
    return schemas


MAX_TOOL_ITERATIONS = 4

# Groq serves Llama-family tool-calling via a prompt-based text tag
# (`<function=NAME>{"arg":"val"}</function>`) that its own server parses
# into structured tool_calls - not true grammar-constrained decoding. The
# model occasionally malforms that tag (e.g. drops a closing bracket, so
# the parser swallows the JSON args into the "name" slot), which Groq
# correctly rejects as a 400 "tool_use_failed". This is a stochastic
# sampling slip, not a deterministic schema/prompt bug - confirmed against
# Groq's own tool-use docs and multiple independent reports of the exact
# same failure shape against this exact model - so a fresh sample of the
# same request often succeeds. Groq's own docs recommend retrying a
# few times with temperature nudged toward 0; this mirrors that guidance.
_TOOL_CALL_RETRY_TEMPERATURES = [None, 0.2, 0.0]  # None = the bound client's own configured temperature


def _is_malformed_tool_call_error(exc: BaseException) -> bool:
    """True only for the specific "model garbled its own tool-call tag"
    failure - never for other 400s (context length, a real schema/escaping
    problem), which retrying would not fix and should surface immediately.

    Deliberately Groq-specific, not "whichever LLM provider is currently
    configured" (see rag_chain.get_llm() - Cerebras/ChatCerebras is an
    alternate provider option alongside Groq): this exact failure shape is
    confirmed for Groq's prompt-based Llama tool-calling, not guessed at for
    another provider with no evidence of the same bug. A Cerebras-side
    error still can't crash a turn - it just skips this specific retry and
    falls through to the generic exception handling below and api.py's
    sanitized error response."""
    if not isinstance(exc, GroqBadRequestError):
        return False
    body = getattr(exc, "body", None)
    if not isinstance(body, dict):
        return False
    return body.get("error", {}).get("code") == "tool_use_failed"


async def _ainvoke_with_tool_call_retry(llm_with_tools, messages) -> Any:
    """Retries only the malformed-tool-call failure above, up to
    len(_TOOL_CALL_RETRY_TEMPERATURES) attempts, lowering temperature each
    time. Returns (response, retry_count) - retry_count is 0 on a
    first-attempt success, purely for observability."""
    last_exc: Optional[BaseException] = None
    for attempt, temp in enumerate(_TOOL_CALL_RETRY_TEMPERATURES):
        try:
            bound = llm_with_tools if temp is None else llm_with_tools.bind(temperature=temp)
            response = await bound.ainvoke(messages)
            return response, attempt
        except Exception as exc:
            if not _is_malformed_tool_call_error(exc):
                raise
            last_exc = exc
    raise last_exc


def _history_messages(memory) -> List[Any]:
    """Prior turns only - the current question is appended separately by
    the caller, and isn't recorded into `memory` until a final answer
    actually exists (so a failed turn never leaves a dangling question
    with no answer in history)."""
    messages: List[Any] = []
    for msg in memory.messages:
        if msg.role == "human":
            messages.append(HumanMessage(content=msg.content))
        else:
            messages.append(AIMessage(content=msg.content))
    return messages


async def _run_agent(user: CurrentUser, question: str, memory) -> ChatOrchestratorResult:
    from rag_chain import get_llm

    start = time.perf_counter()
    tools_called: List[str] = []
    sources: List[Dict[str, Any]] = []
    retrieved_chunks = 0
    final_answer = ""
    iterations = 0
    tool_call_retries = 0
    status = "ok"
    error_type = None

    try:
        llm = get_llm()
        tool_schemas = _build_tool_schemas(user)
        llm_with_tools = llm.bind_tools(tool_schemas)

        approver_note = " (able to approve/reject leave requests for their team)" if is_approver(user) else ""
        system_prompt = AGENT_SYSTEM_PROMPT.format(
            user_name=user.name, user_email=user.email, user_role=user.role,
            approver_note=approver_note, today=date.today().isoformat(),
        )

        messages: List[Any] = [SystemMessage(content=system_prompt)]
        messages.extend(_history_messages(memory))
        messages.append(HumanMessage(content=question))

        for _ in range(MAX_TOOL_ITERATIONS):
            iterations += 1
            try:
                response, retries = await _ainvoke_with_tool_call_retry(llm_with_tools, messages)
            except Exception as exc:
                if not _is_malformed_tool_call_error(exc):
                    raise
                # _ainvoke_with_tool_call_retry already exhausted every
                # retry attempt - a real (if rare) Groq reliability limit
                # that more retrying here wouldn't fix. Degrade gracefully
                # instead of letting a raw Groq/HTTP error string reach the
                # user (api.py's /chat/stream error path would otherwise
                # relay this exception's text more or less verbatim).
                status = "degraded"
                error_type = "tool_use_failed_exhausted"
                final_answer = "I'm having trouble processing that specific request right now - could you try rephrasing it, or ask me something else?"
                break
            tool_call_retries += retries
            if not getattr(response, "tool_calls", None):
                final_answer = response.content if hasattr(response, "content") else str(response)
                break

            messages.append(response)
            for call in response.tool_calls:
                tool_name = call["name"]
                tool_args = call.get("args") or {}
                tools_called.append(tool_name)

                if tool_name == _SEARCH_DOCS_TOOL_NAME:
                    result = _search_company_documents(str(tool_args.get("query") or question))
                    new_sources = result.pop("_sources", [])
                    retrieved_chunks += result.pop("_chunk_count", 0)
                    for s in new_sources:
                        if s not in sources:
                            sources.append(s)
                else:
                    try:
                        outcome = await call_tool(tool_name, user, tool_args)
                        result = outcome.get("result") if outcome.get("status") == "ok" else {"error": outcome.get("error")}
                    except ToolNotFoundError:
                        # Groq's tool-calling is prompt-based text-tag parsing
                        # (see the _is_malformed_tool_call_error note above),
                        # not grammar-constrained decoding - the model isn't
                        # actually guaranteed to name only a tool it was
                        # offered. Feed the failure back as a normal tool
                        # result instead of letting it crash the whole turn -
                        # the agent can recover (try a real tool, or explain
                        # it can't do that) the same way it already recovers
                        # from a Zoho error or a forbidden-role result.
                        result = {"error": "That action isn't available right now."}

                messages.append(ToolMessage(content=json.dumps(result, default=str), tool_call_id=call["id"]))
        else:
            # Hit the iteration cap without a final text answer - one last
            # call with no tools bound, so the model MUST respond in text
            # instead of looping forever.
            response = await llm.ainvoke(messages)
            final_answer = response.content if hasattr(response, "content") else str(response)
    except Exception:
        status = "error"
        error_type = "agent_error"
        raise
    finally:
        log_agent_turn(
            zuid=user.zuid, tools_called=tools_called, iterations=iterations,
            tool_call_retries=tool_call_retries, total_ms=_ms(start), status=status, error_type=error_type,
        )

    memory.add_human_message(question)
    memory.add_ai_message(final_answer)

    return ChatOrchestratorResult(answer=final_answer, sources=sources, retrieved_chunks=retrieved_chunks)


async def handle_chat_request(user: CurrentUser, question: str, memory) -> ChatOrchestratorResult:
    if not ENABLE_INTELLIGENT_ROUTING:
        return await _legacy_handle(question, memory)
    return await _run_agent(user, question, memory)
