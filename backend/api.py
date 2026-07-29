# ============================================================
# api.py - FastAPI Backend  (UPGRADED v2)
#
# Endpoints:
#   POST /chat              - RAG chat (non-streaming)
#   POST /chat/stream       - RAG chat (SSE streaming)
#   POST /upload-documents  - NEW: multi-format file upload + ingest
#   POST /ingest            - Legacy: save files + background ingest
#   GET  /status            - Health check + vector store stats
#   GET  /history/{id}      - Conversation history
#   POST /clear/{id}        - Clear conversation history
#   DELETE /documents       - Reset vector store
#   POST /new-session       - Create new chat session
#
# Run: uvicorn backend.api:app --reload --port 8000
# ============================================================

import sys
import uuid
import asyncio
import mimetypes

# Minimal Docker base images can lack a full /etc/mime.types, so Python's
# mimetypes module falls back to a generic type for .css/.js - browsers
# then refuse to apply them (stylesheet loads as 200 OK but has no effect).
mimetypes.add_type("text/css", ".css")
mimetypes.add_type("application/javascript", ".js")
import tempfile
from pathlib import Path
from typing import Dict, List, Optional
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, UploadFile, File, Form, BackgroundTasks, Depends
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, StreamingResponse
from pydantic import BaseModel, Field
from rich.console import Console

import json

sys.path.append(str(Path(__file__).parent))
from config import (
    DOCUMENTS_DIR, LLM_MODEL, EMBEDDING_MODEL,
    MAX_UPLOAD_FILES, MAX_FILE_SIZE_MB, ALLOWED_EXTENSIONS,
    USE_GROQ_API, GROQ_API_KEY, GROQ_MODEL,
    USE_CEREBRAS_API, CEREBRAS_API_KEY, CEREBRAS_MODEL,
    FRONTEND_URL, DIRECTORY_SYNC_INTERVAL_MINUTES,
)
from rag_chain import get_rag_chain, ConversationMemory
from retriever import get_vectorstore_stats, reload_vectorstore
from ingest import run_ingestion
from document_processor import (
    extract_text_from_bytes,
    is_allowed_extension,
    MAX_UPLOAD_FILES as DP_MAX_FILES,
)
from auth.router import router as auth_router
from auth.dependencies import CurrentUser, get_current_user, require_admin
from mcp_server.router import router as mcp_router
from hr.router import router as hr_router
from router.chat_orchestrator import handle_chat_request

console = Console()

# -- In-memory session storage ---------------------------------
# Keyed by "{zuid}:{client_session_id}", not the raw client-supplied id —
# see ADD §6/§11: conversation memory is scoped to the authenticated
# employee so one session id can never read another employee's history.
sessions: Dict[str, ConversationMemory] = {}


def _scoped_key(user: CurrentUser, session_id: str) -> str:
    return f"{user.zuid}:{session_id}"


def get_or_create_session(user: CurrentUser, session_id: str) -> ConversationMemory:
    key = _scoped_key(user, session_id)
    if key not in sessions:
        sessions[key] = ConversationMemory()
    return sessions[key]


# -- Internal login: background directory resync ----------------
_directory_sync_task: Optional[asyncio.Task] = None


async def _directory_sync_loop() -> None:
    """Keeps the employee directory (auth/directory.py) from going stale
    without a redeploy - see its module docstring for why this exists
    instead of a one-time startup sync.

    Runs whenever the admin connection is configured, not just when
    ENABLE_INTERNAL_LOGIN is on (Phase 7): the HR dashboard's Directory
    page, admin analytics, and the "who's out"/approval-queue employee-name
    lookups all read from this same cached directory now, independent of
    which login method is enabled. Harmless to start even with no admin
    connection configured - AdminConnectionError is caught below and it
    just keeps retrying on schedule."""
    from auth.admin_connection import AdminConnectionError
    from auth.directory import employee_directory

    while True:
        try:
            await employee_directory.sync()
        except AdminConnectionError as exc:
            console.print(f"[yellow][directory] Sync skipped: {exc}[/yellow]")
        except Exception as exc:
            console.print(f"[red][directory] Sync failed: {exc}[/red]")
        await asyncio.sleep(DIRECTORY_SYNC_INTERVAL_MINUTES * 60)


# -- Startup / Shutdown ----------------------------------------
@asynccontextmanager
async def lifespan(app: FastAPI):
    global _directory_sync_task
    console.print("[cyan]Starting Zensark AI Assistant API v2...[/cyan]")

    # Phase 8: the database pool + schema must exist before any store's
    # hydrate() runs - see db.py's module docstring for the cache-aside
    # design (reads stay sync against each module's in-memory cache; this
    # is what fills that cache from Postgres at startup).
    import db
    from auth.accounts import internal_accounts
    from auth.directory import employee_directory
    from auth.token_vault import token_vault
    from hr import notifications as notif
    from hr.leave_policy import leave_policy_store

    await db.init_pool()
    await token_vault.hydrate()
    await internal_accounts.hydrate()
    await employee_directory.hydrate()
    await leave_policy_store.hydrate()
    await notif.hydrate()

    chain = get_rag_chain()
    chain.initialize()

    # Best-effort: don't block/crash startup if the admin connection isn't
    # configured yet (see docs/ZOHO_ADMIN_TOKEN_SETUP.md) - the loop below
    # keeps retrying on its own schedule. Always started now (not just when
    # ENABLE_INTERNAL_LOGIN is on) - see _directory_sync_loop's docstring.
    _directory_sync_task = asyncio.create_task(_directory_sync_loop())

    console.print("[green][OK] API ready![/green]")
    yield
    console.print("[yellow]Shutting down...[/yellow]")
    if _directory_sync_task is not None:
        _directory_sync_task.cancel()
    await db.close_pool()
    from mcp_server.zoho_people_client import aclose_http_client
    await aclose_http_client()


# -- FastAPI App -----------------------------------------------
app = FastAPI(
    title="Zensark AI Assistant API",
    description="RAG-powered company knowledge chatbot - v2 with multi-format upload",
    version="2.0.0",
    lifespan=lifespan,
)

# Cookie-based auth requires allow_credentials=True, which in turn requires
# explicit origins (a "*" wildcard origin is rejected by browsers once
# credentials are involved) — so deployed *.hf.space / *.onrender.com
# origins go through allow_origin_regex instead of a literal wildcard.
app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:5173",   # local dev (Vite)
        FRONTEND_URL,
    ],
    allow_origin_regex=r"https://.*\.(hf\.space|onrender\.com)",
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=["*"],
)

app.include_router(auth_router)
app.include_router(mcp_router)
app.include_router(hr_router)


# -- Pydantic Models -------------------------------------------
class ChatRequest(BaseModel):
    question: str = Field(..., min_length=1, max_length=2000)
    session_id: str = Field(default="default")

    class Config:
        json_schema_extra = {
            "example": {
                "question": "What is our company's vacation policy?",
                "session_id": "user-123",
            }
        }


class SourceInfo(BaseModel):
    file: str
    file_type: Optional[str] = None
    page: Optional[int] = None


class ChatResponse(BaseModel):
    answer: str
    sources: List[SourceInfo] = []
    session_id: str
    retrieved_chunks: int = 0
    error: Optional[str] = None


class StatusResponse(BaseModel):
    status: str
    llm_model: str
    embedding_model: str
    vector_store: dict
    active_sessions: int


class IngestResponse(BaseModel):
    success: bool
    message: str
    files_processed: int = 0


class UploadDocumentsResponse(BaseModel):
    """Response for POST /upload-documents"""
    success: bool
    message: str
    files_processed: int = 0
    files_failed: List[str] = []
    chunks_added: int = 0


# -- Health ----------------------------------------------------
# No route at "/" - it's left free for the catch-all below to serve
# the frontend's index.html there instead.

@app.get("/status", response_model=StatusResponse, tags=["Health"])
async def get_status():
    vs_stats = get_vectorstore_stats()
    # Same provider priority as rag_chain.get_llm(): Cerebras, then Groq,
    # then the Ollama fallback (LLM_MODEL) - this used to only check Groq
    # vs. Ollama, so it kept reporting the old model name after Cerebras
    # was added as an alternate provider (a real reported bug: the UI's
    # System Status panel showed "llama-3.3-70b-versatile" while the
    # backend logs confirmed Cerebras's gpt-oss-120b was what actually
    # answered every message).
    if USE_CEREBRAS_API and CEREBRAS_API_KEY:
        active_llm = CEREBRAS_MODEL
    elif USE_GROQ_API and GROQ_API_KEY:
        active_llm = GROQ_MODEL
    else:
        active_llm = LLM_MODEL
    return StatusResponse(
        status="ready" if vs_stats["status"] == "ready" else "degraded",
        llm_model=active_llm,
        embedding_model=EMBEDDING_MODEL,
        vector_store=vs_stats,
        active_sessions=len(sessions),
    )


# -- Upload Documents (NEW v2 endpoint) -----------------------

@app.post("/upload-documents", response_model=UploadDocumentsResponse, tags=["Documents"])
async def upload_documents(
    files: List[UploadFile] = File(...),
    append: bool = Form(default=True),
    admin: CurrentUser = Depends(require_admin),
):
    """
    Upload and ingest multiple documents in one request.

    Supported formats: PDF, DOCX, TXT, HTML, MD
    Max files per request: 5 (configurable via MAX_UPLOAD_FILES)
    Max file size: 20 MB per file

    - append=true  -> add to existing knowledge base
    - append=false -> replace existing knowledge base
    """
    # -- Validation --------------------------------------------

    if not files:
        raise HTTPException(status_code=400, detail="No files provided.")

    # File count limit
    if len(files) > MAX_UPLOAD_FILES:
        raise HTTPException(
            status_code=400,
            detail=f"Too many files. Maximum {MAX_UPLOAD_FILES} files per upload. "
                   f"You sent {len(files)}.",
        )

    from langchain_core.documents import Document
    from ingest import split_documents

    processed_files: List[str] = []
    failed_files: List[str] = []
    all_chunks: List[Document] = []

    for upload_file in files:
        fname = upload_file.filename or "unknown"

        # -- Extension check -----------------------------------
        if not is_allowed_extension(fname):
            suffix = Path(fname).suffix.lower()
            failed_files.append(
                f"{fname} (unsupported type '{suffix}'; "
                f"allowed: {', '.join(sorted(ALLOWED_EXTENSIONS))})"
            )
            continue

        # -- Size check ----------------------------------------
        file_bytes = await upload_file.read()
        size_mb = len(file_bytes) / (1024 * 1024)
        if size_mb > MAX_FILE_SIZE_MB:
            failed_files.append(
                f"{fname} ({size_mb:.1f} MB exceeds {MAX_FILE_SIZE_MB} MB limit)"
            )
            continue

        # -- Text extraction -----------------------------------
        try:
            text, file_type = extract_text_from_bytes(file_bytes, fname)
            
            # -- SAVE FILE TO DISK (NEW: Ensuring files appear in data/documents) --
            dest_path = DOCUMENTS_DIR / fname
            with open(dest_path, "wb") as f:
                f.write(file_bytes)
                
        except (ValueError, RuntimeError) as exc:
            failed_files.append(f"{fname} (extraction error: {exc})")
            console.print(f"  [yellow][!] Skipped {fname}: {exc}[/yellow]")
            continue

        if not text.strip():
            failed_files.append(f"{fname} (empty document - no text extracted)")
            continue

        # -- Chunk ---------------------------------------------
        raw_doc = Document(
            page_content=text,
            metadata={
                "source_file": fname,
                "file_type": file_type,
            },
        )
        chunks = split_documents([raw_doc])

        all_chunks.extend(chunks)
        processed_files.append(fname)
        console.print(
            f"  [green][OK][/green] {fname} -> {len(chunks)} chunks ({file_type})"
        )

    # -- Nothing to embed -------------------------------------
    if not all_chunks:
        raise HTTPException(
            status_code=422,
            detail={
                "message": "No valid content could be extracted.",
                "failed": failed_files,
            },
        )

    # -- Embed + store in Pinecone ------------------------------
    try:
        from retriever import get_vectorstore, clear_vectorstore

        if not append:
            clear_vectorstore()

        vectorstore = get_vectorstore(force_create=True)
        if vectorstore is None:
            raise RuntimeError("Could not initialize vector store")

        vectorstore.add_documents(all_chunks)
        console.print(f"[green][OK] Stored {len(all_chunks)} chunks in Pinecone[/green]")

        # Reload retriever so next chat uses new docs
        chain = get_rag_chain()
        chain.reload_retriever()

    except Exception as exc:
        console.print(f"[red]Embedding/storage error: {exc}[/red]")
        raise HTTPException(
            status_code=500,
            detail=f"Embedding failed: {exc}",
        )

    # -- Build response ----------------------------------------
    msg_parts = [f"Successfully processed {len(processed_files)} file(s), {len(all_chunks)} chunks added."]
    if failed_files:
        msg_parts.append(f"{len(failed_files)} file(s) skipped.")

    return UploadDocumentsResponse(
        success=True,
        message=" ".join(msg_parts),
        files_processed=len(processed_files),
        files_failed=failed_files,
        chunks_added=len(all_chunks),
    )


# -- Chat (non-streaming) --------------------------------------

def _safe_chat_error_message(raw_err: str, is_admin: bool = False) -> str:
    """Classifies an uncaught exception from the chat agent into a safe,
    generic client-facing message - never the raw text itself. Anything
    that reaches this point already escaped mcp_server/server.py's own
    sanitization boundary (a normal tool failure comes back as a clean
    {"error": ...} tool result the agent handles itself and never raises),
    so this is a genuinely unexpected crash - log the real text server-side
    (the caller already does), never repeat it to the client. Deliberately
    narrower than this used to be: a blanket "invalid" substring match would
    misclassify an unrelated error (e.g. Zoho's "Invalid OAuth Scope") as a
    bad Groq API key, pointing whoever reads it at the wrong fix entirely.

    is_admin gets a more actionable message for the "api key" case - telling
    a plain employee to "contact your administrator" is fine, but is
    actively confusing for a single self-hosting admin who has no one else
    to contact (a real report: "but I _AM_ the admin").

    Confirmed live (2026-07-29): Groq's free tier is a rolling PER-DAY token
    quota (not a short per-minute rate limit), and its own 429 error text
    says "tokens per day (TPD)" - "please wait a moment" would be actively
    misleading here (Groq itself reported a ~50 minute reset), so that case
    is distinguished from a genuine short-lived rate limit."""
    lowered = raw_err.lower()
    if "429" in raw_err or "quota" in lowered or "rate" in lowered:
        if "per day" in lowered or "tpd" in lowered:
            return "The AI service's daily usage limit has been reached. It resets on a rolling daily basis - please try again later."
        return "Rate limit hit - please wait a moment and try again."
    if "api key" in lowered:
        if is_admin:
            return "The AI service's API key looks invalid or expired - check GROQ_API_KEY in the backend's environment configuration."
        return "The AI service isn't configured correctly. Please contact your administrator."
    return "Something went wrong while processing that - please try again."


@app.post("/chat", response_model=ChatResponse, tags=["Chat"])
async def chat(request: ChatRequest, user: CurrentUser = Depends(get_current_user)):
    if not request.question.strip():
        raise HTTPException(status_code=400, detail="Question cannot be empty")

    memory = get_or_create_session(user, request.session_id)
    try:
        result = await handle_chat_request(user, request.question, memory)
    except Exception as exc:
        console.print(f"[red]Chat error: {exc}[/red]")
        raise HTTPException(status_code=502, detail=_safe_chat_error_message(str(exc), is_admin=user.role == "admin"))
    sources = [SourceInfo(**s) for s in result.sources]

    return ChatResponse(
        answer=result.answer,
        sources=sources,
        session_id=request.session_id,
        retrieved_chunks=result.retrieved_chunks,
    )


# -- Chat (SSE streaming) --------------------------------------

@app.post("/chat/stream", tags=["Chat"])
async def chat_stream(request: ChatRequest, user: CurrentUser = Depends(get_current_user)):
    """
    Streaming version - returns tokens as Server-Sent Events.
    Frontend reads them word-by-word for real-time UX.
    """
    if not request.question.strip():
        raise HTTPException(status_code=400, detail="Question cannot be empty")

    memory = get_or_create_session(user, request.session_id)

    async def generate():
        try:
            import asyncio

            # -- Classify, route, and dispatch (RAG / MCP / general) ----
            # Not real token-level streaming even before this change - the
            # answer was already generated in full, then revealed word by
            # word for the typing effect. Routing doesn't change that; it
            # just decides which engine produced the full answer.
            try:
                result = await handle_chat_request(user, request.question, memory)
            except Exception as e:
                clean_err = "".join(c if ord(c) < 128 else " " for c in str(e))
                console.print(f"[red]LLM error in stream: {clean_err}[/red]")
                yield f"data: {json.dumps({'error': _safe_chat_error_message(clean_err, is_admin=user.role == 'admin')})}\n\n"
                return

            full_answer = result.answer

            # -- Stream word by word -------------------------------
            words = full_answer.split(" ")
            for i, word in enumerate(words):
                token = word if i == 0 else " " + word
                yield f"data: {json.dumps({'token': token})}\n\n"
                await asyncio.sleep(0.01)

            yield f"data: {json.dumps({'done': True, 'retrieved_chunks': result.retrieved_chunks})}\n\n"

        except Exception as e:
            clean_err = "".join(c if ord(c) < 128 else " " for c in str(e))
            console.print(f"[red]Stream error: {clean_err}[/red]")
            yield f"data: {json.dumps({'error': _safe_chat_error_message(clean_err, is_admin=user.role == 'admin')})}\n\n"

    return StreamingResponse(
        generate(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
            "Access-Control-Allow-Origin": "*",
            "Access-Control-Allow-Headers": "*",
            "Access-Control-Allow-Methods": "POST, OPTIONS",
        },
    )


# -- History / Session -----------------------------------------

@app.get("/history/{session_id}", tags=["Chat"])
async def get_history(session_id: str, user: CurrentUser = Depends(get_current_user)):
    key = _scoped_key(user, session_id)
    if key not in sessions:
        return {"session_id": session_id, "history": [], "message_count": 0}
    memory = sessions[key]
    return {
        "session_id": session_id,
        "history": memory.to_dict_list(),
        "message_count": len(memory.messages),
    }


@app.post("/clear/{session_id}", tags=["Chat"])
async def clear_session(session_id: str, user: CurrentUser = Depends(get_current_user)):
    key = _scoped_key(user, session_id)
    if key in sessions:
        sessions[key].clear()
    return {"message": f"Session {session_id} cleared", "session_id": session_id}


@app.post("/new-session", tags=["Chat"])
async def create_session(user: CurrentUser = Depends(get_current_user)):
    session_id = str(uuid.uuid4())
    sessions[_scoped_key(user, session_id)] = ConversationMemory()
    return {"session_id": session_id}


# -- Legacy /ingest endpoint (kept for backward compatibility) -

@app.post("/ingest", response_model=IngestResponse, tags=["Documents"])
async def ingest_documents(
    background_tasks: BackgroundTasks,
    files: List[UploadFile] = File(...),
    reset: bool = Form(default=False),
    admin: CurrentUser = Depends(require_admin),
):
    """
    Legacy file-save-then-ingest endpoint.
    For new integrations prefer POST /upload-documents.
    """
    if not files:
        raise HTTPException(status_code=400, detail="No files provided")

    saved_files = []
    for upload_file in files:
        if upload_file.filename is None:
            continue
        suffix = Path(upload_file.filename).suffix.lower()
        if suffix not in {".pdf", ".txt", ".md", ".docx", ".html"}:
            continue
        dest_path = DOCUMENTS_DIR / upload_file.filename
        try:
            content = await upload_file.read()
            with open(dest_path, "wb") as f:
                f.write(content)
            saved_files.append(upload_file.filename)
        except Exception as e:
            console.print(f"[red]Failed to save {upload_file.filename}: {e}[/red]")

    if not saved_files:
        raise HTTPException(
            status_code=400,
            detail="No valid files saved. Supported formats: PDF, DOCX, TXT, MD, HTML",
        )

    def do_ingest():
        success = run_ingestion(reset=reset)
        if success:
            chain = get_rag_chain()
            chain.reload_retriever()

    background_tasks.add_task(do_ingest)

    return IngestResponse(
        success=True,
        message=f"Saved {len(saved_files)} files. Ingestion started in background. "
                f"Check /status to confirm completion.",
        files_processed=len(saved_files),
    )


@app.get("/documents", tags=["Documents"])
async def list_documents(admin: CurrentUser = Depends(require_admin)):
    """List all files currently in the documents folder."""
    files = []
    if DOCUMENTS_DIR.exists():
        for f in DOCUMENTS_DIR.iterdir():
            if f.is_file():
                files.append({
                    "name": f.name,
                    "size": f.stat().st_size,
                    "suffix": f.suffix.lower()
                })
    return {"files": files, "count": len(files)}


@app.get("/suggestions", tags=["Chat"])
async def get_suggestions(user: CurrentUser = Depends(get_current_user)):
    """Generate dynamic suggestions grounded in a random sample of indexed chunks."""
    import random
    from retriever import get_vectorstore

    vs = get_vectorstore()
    if vs is None:
        return {"suggestions": [
            "How do I upload documents?",
            "What can this assistant do?",
            "Tell me about Zensark"
        ]}

    try:
        # Pull a wider pool of chunks, then randomly pick 3 - so refreshing
        # this actually surfaces different questions instead of always the
        # same first few chunks the vector store happens to return.
        # Uses a generic non-empty query: Pinecone's hosted embedding API
        # rejects/mishandles an empty string, unlike a local model.
        pool = vs.similarity_search("company policy overview", k=20)
        if not pool:
            return {"suggestions": ["No documents indexed yet."]}

        sample = random.sample(pool, k=min(3, len(pool)))

        numbered_passages = "\n\n".join(
            f"Passage {i}:\n{doc.page_content}" for i, doc in enumerate(sample, 1)
        )
        prompt = f"""Below are {len(sample)} passages from a company's internal documents, each labeled "Passage N".

For EACH passage, write exactly one short, specific question that passage directly and explicitly answers. Use the same wording/terminology the passage itself uses, don't invent details that aren't in it.

Return ONLY the questions, one per line, in passage order, no numbering.

{numbered_passages}

Questions:"""

        chain = get_rag_chain()
        res = await asyncio.to_thread(chain.llm.invoke, prompt)
        content = res.content if hasattr(res, "content") else str(res)

        suggestions = [s.strip() for s in content.strip().split("\n") if s.strip()][:len(sample)]
        if len(suggestions) < 2:
            suggestions = ["What is in these documents?", "Summarize the main points", "What are the key takeaways?"]

        return {"suggestions": suggestions}
    except Exception as e:
        console.print(f"[red]Failed to generate suggestions: {e}[/red]")
        return {"suggestions": ["What is the main topic?", "Summarize the documents", "Key findings?"]}


# -- Reset vector store ----------------------------------------

@app.delete("/documents", tags=["Documents"])
async def reset_documents(admin: CurrentUser = Depends(require_admin)):
    from retriever import clear_vectorstore

    try:
        try:
            chain = get_rag_chain()
            chain.retriever = None
        except Exception:
            pass

        clear_vectorstore()

        if DOCUMENTS_DIR.exists():
            for f in DOCUMENTS_DIR.iterdir():
                if f.is_file():
                    try:
                        f.unlink()
                    except Exception as file_err:
                        console.print(f"[yellow]Could not delete {f.name}: {file_err}[/yellow]")

        console.print("[green][OK] Knowledge base reset successfully[/green]")
        return {"message": "Vector store and documents cleared successfully"}

    except Exception as e:
        console.print(f"[red]Reset failed: {e}[/red]")
        raise HTTPException(status_code=500, detail=f"Reset failed: {str(e)}")


# -- Serve built React frontend (single-container deployment) --
FRONTEND_DIST = Path(__file__).resolve().parent.parent / "frontend_dist"

if FRONTEND_DIST.exists():
    from fastapi.staticfiles import StaticFiles
    from fastapi.responses import FileResponse

    # Serve JS/CSS/images etc. under /assets
    app.mount(
        "/assets",
        StaticFiles(directory=FRONTEND_DIST / "assets"),
        name="frontend-assets",
    )

    @app.get("/{full_path:path}", include_in_schema=False)
    async def serve_frontend(full_path: str):
        """
        Catch-all so client-side routing (wouter) works on refresh/deep links.
        Registered last so it never shadows the API routes above.
        """
        candidate = FRONTEND_DIST / full_path
        if full_path and candidate.is_file():
            return FileResponse(candidate)
        return FileResponse(FRONTEND_DIST / "index.html")


# -- Run directly ----------------------------------------------
if __name__ == "__main__":
    import uvicorn
    from config import API_HOST, API_PORT, API_RELOAD

    console.print(f"[cyan]Starting API on http://{API_HOST}:{API_PORT}[/cyan]")
    console.print(f"[dim]API Docs: http://localhost:{API_PORT}/docs[/dim]")

    uvicorn.run(
        "api:app",
        host=API_HOST,
        port=API_PORT,
        reload=API_RELOAD,
        log_level="info",
    )
