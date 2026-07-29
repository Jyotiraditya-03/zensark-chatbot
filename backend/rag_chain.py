# ============================================================
# rag_chain.py - The RAG Pipeline with Conversation Memory
#
# This is the brain of the system. It:
#   1. Takes the user's question + chat history
#   2. Retrieves relevant document chunks
#   3. Builds a prompt with context + history + question
#   4. Sends to Ollama LLM for generation
#   5. Returns answer + source citations
#
# Architecture:
#   Question -> Retriever -> Context + History -> LLM -> Answer
# ============================================================

import sys
from pathlib import Path
from typing import List, Dict, Any, Optional, Tuple
from dataclasses import dataclass, field

from rich.console import Console

# LangChain LLM + Prompt
from langchain_ollama import ChatOllama
from langchain_core.documents import Document
from langchain_core.messages import HumanMessage, AIMessage

sys.path.append(str(Path(__file__).parent))
from config import (
    OLLAMA_BASE_URL,
    LLM_MODEL,
    LLM_TEMPERATURE,
    LLM_MAX_TOKENS,
    MEMORY_MAX_MESSAGES,
    RAG_SYSTEM_PROMPT,
    RETRIEVER_TOP_K,
    GROQ_API_KEY,
    GROQ_MODEL,
    USE_GROQ_API,
    CEREBRAS_API_KEY,
    CEREBRAS_MODEL,
    USE_CEREBRAS_API,
)
from retriever import get_retriever, format_retrieved_docs

console = Console()


# -- General-chat detection (module-level; shared with router/) -----
# The real agent (router/chat_orchestrator.py's _run_agent) doesn't consult
# this at all - the LLM itself decides when to call the search_company_documents
# tool vs. answering directly, via its own system prompt. This rule-based
# check only still matters for two rollback paths that bypass the agent
# entirely: chat_orchestrator.py's _legacy_handle (ENABLE_INTELLIGENT_ROUTING=
# false) and this file's own route_question, used only by the standalone
# CLI tool at the bottom of this file.
GENERAL_PATTERNS = {
    "greetings": ["hi", "hello", "hey", "howdy", "good morning", "good afternoon", "good evening"],
    "wellbeing": ["how are you", "how r you", "what's up", "whats up"],
    "identity":  ["who are you", "what are you", "tell me about yourself", "introduce yourself",
                  "your name", "what is your name", "what can you do"],
    "thanks":    ["thank you", "thanks", "thank u", "thx"],
    "farewell":  ["bye", "goodbye", "see you", "take care"],
    "affirmation":["ok", "okay", "sure", "got it", "alright", "noted",
            "i see", "understood", "makes sense"],
}


def is_general_query(question: str) -> bool:
    """True if the question is small talk, not a document/employee-data question."""
    q = question.lower().strip().rstrip("!?.,")
    for patterns in GENERAL_PATTERNS.values():
        for pattern in patterns:
            if q == pattern or q.startswith(pattern):
                return True
    return False


# -- Data Classes ----------------------------------------------
@dataclass
class ChatMessage:
    """A single chat message."""
    role: str      # "human" or "assistant"
    content: str
    sources: List[Dict[str, Any]] = field(default_factory=list)
    retrieved_chunks: int = 0


@dataclass  
class RAGResponse:
    """The complete response from the RAG chain."""
    answer: str
    sources: List[Dict[str, Any]] = field(default_factory=list)
    retrieved_chunks: int = 0
    error: Optional[str] = None


# -- Conversation Memory ---------------------------------------
class ConversationMemory:
    """
    Simple conversation memory that keeps the last N messages.
    
    Why limit? LLMs have context windows. Keeping too many
    messages wastes tokens and can confuse the model.
    """
    
    def __init__(self, max_messages: int = MEMORY_MAX_MESSAGES):
        self.max_messages = max_messages
        self.messages: List[ChatMessage] = []
    
    def add_human_message(self, content: str) -> None:
        self.messages.append(ChatMessage(role="human", content=content))
        self._trim()
    
    def add_ai_message(self, content: str) -> None:
        self.messages.append(ChatMessage(role="assistant", content=content))
        self._trim()
    
    def _trim(self) -> None:
        """Keep only the last max_messages messages."""
        if len(self.messages) > self.max_messages:
            self.messages = self.messages[-self.max_messages:]
    
    def get_langchain_messages(self) -> List:
        """Convert to LangChain message format."""
        lc_messages = []
        for msg in self.messages[:-1]:  # Exclude the latest (it's the current question)
            if msg.role == "human":
                lc_messages.append(HumanMessage(content=msg.content))
            else:
                lc_messages.append(AIMessage(content=msg.content))
        return lc_messages
    
    def get_history_string(self) -> str:
        """Format history as a readable string for the prompt."""
        if not self.messages:
            return "No previous conversation."
        
        history_parts = []
        for msg in self.messages[:-1]:  # Exclude current message
            role = "Human" if msg.role == "human" else "Assistant"
            history_parts.append(f"{role}: {msg.content}")
        
        return "\n".join(history_parts) if history_parts else "No previous conversation."
    
    def clear(self) -> None:
        """Reset conversation history."""
        self.messages = []
    
    def to_dict_list(self) -> List[Dict[str, str]]:
        """Serialize for API responses."""
        role_map = {"human": "user", "assistant": "assistant"}
        return [
            {
                "role": role_map.get(m.role, m.role),
                "content": m.content,
                "sources": m.sources,
                "retrieved_chunks": m.retrieved_chunks,
            }
            for m in self.messages
        ]
# -- LLM Initialization ----------------------------------------


def get_llm():
    # -- Cerebras ------------------------------------------------
    # Checked first, ahead of Groq - not a replacement for it, an
    # alternate provider with the same env-flag shape (USE_*_API + *_API_KEY)
    # so switching between them is a .env change, never a code change.
    # ChatCerebras (langchain_cerebras) is a thin BaseChatOpenAI subclass -
    # Cerebras's API is OpenAI-compatible - so any API-level failure here
    # raises openai.* exceptions, not groq.* ones. The malformed-tool-call
    # retry in router/chat_orchestrator.py is Groq-specific (a real,
    # confirmed Groq failure mode - see its own docstring); it's deliberately
    # NOT extended to guess at an equivalent Cerebras/gpt-oss failure shape
    # with no confirmed evidence one exists. A Cerebras-side error still
    # can't crash a chat turn - it just falls through to _run_agent's
    # generic exception handling and api.py's sanitized error response
    # instead of getting Groq's specific lower-temperature retry.
    if USE_CEREBRAS_API and CEREBRAS_API_KEY:
        try:
            from langchain_cerebras import ChatCerebras
            console.print(f"[cyan]Using Cerebras API -> {CEREBRAS_MODEL}[/cyan]")
            llm = ChatCerebras(
                model=CEREBRAS_MODEL,
                api_key=CEREBRAS_API_KEY,
                temperature=LLM_TEMPERATURE,
                max_tokens=LLM_MAX_TOKENS,
            )
            console.print(f"[green][OK] Cerebras ready -> {CEREBRAS_MODEL}[/green]")
            return llm
        except ImportError:
            console.print("[red][ERR] Run: pip install langchain-cerebras[/red]")
        except Exception as e:
            console.print(f"[red][ERR] Cerebras failed: {e}[/red]")

    # -- Groq --------------------------------------------------
    if USE_GROQ_API and GROQ_API_KEY:
        try:
            from langchain_groq import ChatGroq
            console.print(f"[cyan]Using Groq API -> {GROQ_MODEL}[/cyan]")
            llm = ChatGroq(
                model=GROQ_MODEL,
                api_key=GROQ_API_KEY,
                temperature=LLM_TEMPERATURE,
                max_tokens=LLM_MAX_TOKENS,
            )
            console.print(f"[green][OK] Groq ready -> {GROQ_MODEL}[/green]")
            return llm
        except ImportError:
            console.print("[red][ERR] Run: pip install langchain-groq[/red]")
        except Exception as e:
            console.print(f"[red][ERR] Groq failed: {e}[/red]")

    # -- Ollama fallback ---------------------------------------
    console.print(f"[yellow]Falling back to Ollama -> {LLM_MODEL}[/yellow]")
    return ChatOllama(
        model=LLM_MODEL,
        base_url=OLLAMA_BASE_URL,
        temperature=LLM_TEMPERATURE,
        num_predict=LLM_MAX_TOKENS,
    )


# -- RAG Chain -------------------------------------------------
class RAGChain:
    """
    The complete RAG pipeline.
    """

    def __init__(self):
        self.llm = None
        self.retriever = None
        self._initialized = False

    def initialize(self) -> bool:
        try:
            console.print("[cyan]Initializing RAG chain...[/cyan]")
            self.llm = get_llm()
            self.retriever = get_retriever()
            if self.retriever is None:
                console.print("[yellow][!] No documents indexed yet.[/yellow]")
            else:
                console.print("  [green][OK] Retriever loaded[/green]")
            self._initialized = True
            console.print("[green][OK] RAG chain ready![/green]")
            return True
        except Exception as e:
            console.print(f"[red][ERR] Initialization failed: {e}[/red]")
            return False

    def reload_retriever(self):
        """Force retriever reload after ingestion."""
        self.retriever = get_retriever()
        if self.retriever:
            console.print("[green][OK] Retriever reloaded successfully[/green]")

    def _retrieve_context(self, question: str):
        if self.retriever is None:
            return [], "No documents have been indexed yet."
        try:
            docs = self.retriever.invoke(question)
            context = format_retrieved_docs(docs)
            return docs, context
        except Exception as e:
            console.print(f"[yellow]Retrieval warning: {e}[/yellow]")
            return [], f"Retrieval error: {e}"

    def _build_prompt(self, question: str, context: str, chat_history: str) -> str:
        # .format() crashes if documents contain { } characters (JSON, code, etc.)
        # Escape them first before substitution
        safe_context      = context.replace("{", "{{").replace("}", "}}")
        safe_chat_history = chat_history.replace("{", "{{").replace("}", "}}")
        safe_question     = question.replace("{", "{{").replace("}", "}}")
        return RAG_SYSTEM_PROMPT.format(
            context=safe_context,
            chat_history=safe_chat_history,
            question=safe_question,
        )

    def _extract_sources(self, docs):
        sources = []
        seen_sources = set()
        for doc in docs:
            source_file = doc.metadata.get("source_file", "Unknown")
            if source_file not in seen_sources:
                seen_sources.add(source_file)
                source_info = {
                    "file": source_file,
                    "file_type": doc.metadata.get("file_type", "unknown"),
                }
                if "page" in doc.metadata:
                    source_info["page"] = doc.metadata["page"] + 1
                sources.append(source_info)
        return sources

    # -- Answer generation (called by chat_orchestrator.py's _legacy_handle) --
    def answer_general(self, question: str, memory: ConversationMemory) -> RAGResponse:
        """Small talk / identity questions - no retrieval, lighter prompt."""
        if not self._initialized:
            self.initialize()

        from config import GENERAL_SYSTEM_PROMPT
        chat_history = memory.get_history_string()

        safe_history  = chat_history.replace("{", "{{").replace("}", "}}")
        safe_question = question.replace("{", "{{").replace("}", "}}")

        prompt = GENERAL_SYSTEM_PROMPT.format(
            chat_history=safe_history,
            question=safe_question,
        )

        try:
            response = self.llm.invoke(prompt)
            answer = response.content if hasattr(response, "content") else str(response)
            result = RAGResponse(answer=answer)
        except Exception as e:
            result = RAGResponse(answer="", error=str(e))

        memory.add_human_message(question)
        memory.add_ai_message(result.answer)
        return result

    def answer_from_documents(self, question: str, memory: ConversationMemory) -> RAGResponse:
        """Retrieval + grounded generation against the indexed company documents."""
        if not self._initialized:
            self.initialize()

        try:
            docs, context = self._retrieve_context(question)
            chat_history = memory.get_history_string()
            prompt = self._build_prompt(question, context, chat_history)

            res = self.llm.invoke(prompt)
            answer = res.content if hasattr(res, "content") else str(res)

            memory.add_human_message(question)
            memory.add_ai_message(answer)
            memory.messages[-1].retrieved_chunks = len(docs)

            return RAGResponse(
                answer=answer,
                sources=[],
                retrieved_chunks=len(docs)
            )

        except Exception as e:
            raw_error = str(e)
            console.print(f"[red][ERR] RAG error: {raw_error}[/red]")

            # User-friendly error messages
            if "429" in raw_error or "quota" in raw_error.lower():
                user_msg = "[!] Groq rate limit hit. Please wait 60 seconds and try again."
            elif "invalid" in raw_error.lower() and "key" in raw_error.lower():
                user_msg = "[!] Groq API key is invalid. Check your .env"
            elif "blocked" in raw_error.lower():
                user_msg = "[!] This message was blocked by safety filters. Please rephrase."
            else:
                user_msg = f"[!] Error: {raw_error}"

            return RAGResponse(answer=user_msg, error=raw_error)

    def chat(self, question: str, memory: ConversationMemory) -> RAGResponse:
        """
        Legacy 2-way router (general vs RAG) - kept only for the standalone
        CLI tool at the bottom of this file (`python rag_chain.py`).
        api.py does NOT call this; its real routing is router/chat_orchestrator.py's
        _run_agent, a real tool-calling agent that also handles employee-
        personal-data questions and writes (via mcp_server/tools.py), not
        just the general-vs-document split this method makes.
        """
        if not self._initialized:
            self.initialize()

        console.print(
            "[cyan]-> General query - skipping retrieval[/cyan]"
            if is_general_query(question) else
            "[cyan]-> Document query - running RAG[/cyan]"
        )
        if is_general_query(question):
            return self.answer_general(question, memory)
        return self.answer_from_documents(question, memory)


# -- Global RAG Chain Instance -----------------------------
_rag_chain = None

def get_rag_chain() -> RAGChain:
    global _rag_chain
    if _rag_chain is None:
        _rag_chain = RAGChain()
    return _rag_chain


# -- CLI Chat Interface ----------------------------------------

if __name__ == "__main__":
    chain = get_rag_chain()
    chain.initialize()
    memory = ConversationMemory()
    
    console.print("\n[bold green]Zensark RAG Chat Active[/bold green]")
    console.print("[dim]Type 'exit' to quit[/dim]\n")
    
    while True:
        try:
            query = console.input("[bold blue]User:[/bold blue] ")
            if query.lower() in ["exit", "quit", "q"]:
                break
            
            if not query.strip():
                continue
                
            with console.status("[cyan]Thinking...[/cyan]"):
                response = chain.chat(query, memory)
            
            console.print(f"\n[bold magenta]Assistant:[/bold blue] {response.answer}")
            
            if response.sources:
                console.print("\n[dim]Sources:[/dim]")
                for s in response.sources:
                    page = f" (p.{s['page']})" if 'page' in s else ""
                    console.print(f"  * {s['file']}{page}")
            console.print("-" * 50)
            
        except KeyboardInterrupt:
            break
        except Exception as e:
            console.print(f"[red]Error: {e}[/red]")
