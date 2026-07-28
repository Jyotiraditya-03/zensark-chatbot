# Zensark AI Assistant

An Enterprise AI Assistant: employees ask questions in a single chat interface, and the system automatically figures out whether the answer lives in company documents (RAG) or in the employee's own Zoho People data (MCP) — routed transparently, without the employee ever needing to know which.

Live deployment: **Render** — https://zensark-mcp.onrender.com, deployed from this repo's `main` branch via a dedicated `render` git remote (auto-builds on push; see [Deployment](#deployment)).

---

## Table of Contents

1. [Overview](#overview)
2. [Key Features](#key-features)
3. [Architecture](#architecture)
4. [Tech Stack](#tech-stack)
5. [Project Structure](#project-structure)
6. [How It Works](#how-it-works)
7. [Environment Variables](#environment-variables)
8. [Local Development](#local-development)
9. [Running Tests](#running-tests)
10. [API Reference](#api-reference)
11. [Roles & Authorization](#roles--authorization)
12. [Deployment](#deployment)
13. [Known Limitations & Security Notes](#known-limitations--security-notes)

---

## Overview

Zensark AI Assistant combines four things behind one chat interface:

- **RAG over company documents** — upload internal documents (policies, handbooks, guides); employees ask natural-language questions and get answers grounded in that content.
- **Zoho OAuth 2.0 authentication** — every user signs in with their real Zoho account. This app never sees or stores a password.
- **Optional internal (chatbot-only) login** — an alternative to the Zoho redirect: employees sign in with their Zoho email plus a separate, chatbot-owned password. Backed by one org-wide admin Zoho connection instead of a per-employee OAuth token — see [How It Works](#how-it-works) and [Known Limitations](#known-limitations--security-notes) before enabling it.
- **A Zoho People MCP server** — tools (`get_leave_balance`, `get_employee_profile`, `get_reporting_manager`) that return only the signed-in employee's own data, plus admin/HR-only org-wide tools (`get_org_leave_summary`, `list_team_roster`). Identity is always resolved server-side from the session — never from anything the client sends.
- **Intelligent request routing** — a hybrid rule-based + LLM classifier decides, per question, whether it belongs to company documents, the employee's own Zoho data, an admin/HR-only report, or general chit-chat, and sends it to exactly one of those automatically.

**Backend**: FastAPI (Python). **Frontend**: React + Vite + TypeScript, served by the same backend container (same-origin deployment). **Vector store**: Pinecone. **LLM**: Groq (`llama-3.3-70b-versatile`), with an optional local Ollama fallback. The whole thing ships as a single Docker image.

## Key Features

- **Multi-format document upload**: PDF, DOCX, DOC (partial), TXT, MD, HTML/HTM.
- **Sentence-aware chunking**: spaCy's rule-based sentence boundary detection, so chunks don't cut mid-sentence.
- **Semantic retrieval**: similarity or MMR search against Pinecone, top-k configurable.
- **Conversational memory**: per-employee, per-session (scoped by `zuid:session_id` so one employee can never read another's history).
- **Zoho OAuth 2.0 login**: backend-issued signed JWT session cookie, separate from Zoho's own tokens; Zoho refresh/access tokens are Fernet-encrypted and kept server-side only.
- **Backend-owned RBAC**: an `ADMIN_EMAILS` allowlist resolved server-side gates document management — never trusted from the client.
- **Zoho People MCP tools**: leave balance, employee profile, reporting manager — each self-scoped to the caller only; plus admin/HR-only org leave summary and team roster tools, role-gated by the intent registry before dispatch ever runs.
- **Optional internal login**: chatbot-owned email/password accounts (never the employee's real Zoho password), claimed once against a Zoho-synced employee directory, backed by a single encrypted org-wide admin Zoho connection.
- **Intelligent routing**: rule layer resolves common phrasings for free (zero LLM calls); a constrained, temperature-0 LLM classification call handles the long tail; anything it can't confidently classify is never guessed — the user is asked to clarify or split a compound question instead.
- **Streaming responses**: `/chat/stream` reveals the answer as Server-Sent Events for a real-time typing effect, regardless of which engine produced it.
- **Templated MCP answers**: employee data is rendered into a sentence by a fixed template, not a second LLM call — faster, and the LLM never touches raw employee data.
- **Graceful "not found" handling**: if nothing relevant is in the knowledge base, the assistant responds warmly and points the user to `info@zensark.com`.
- **Structured routing logs**: intent, destination, classification method, and per-stage latency logged per request — never the question text, the answer, or any employee data.
- **Admin controls**: real, backend-enforced (upload documents, reset the knowledge base) — not a client-side gate.

## Architecture

```
┌──────────────────────────┐
│   Browser (React SPA)     │
│  - Single chat interface  │
│  - Admin panel (if admin) │
└───────────┬────────────────┘
            │ same-origin HTTP, session cookie (zsk_session)
┌───────────▼───────────────────────────────────────────────────────┐
│                    FastAPI backend (single container)               │
│                                                                       │
│  auth/            Zoho OAuth login/callback/logout, JWT session,     │
│                    encrypted Token Vault (Zoho tokens, in-memory),   │
│                    + optional internal login (accounts.py,           │
│                    directory.py, admin_connection.py)                │
│                                                                       │
│  /chat, /chat/stream                                                  │
│      → router/chat_orchestrator.py                                   │
│           → router/intent_classifier.py   (rule layer, LLM fallback) │
│           → router/routing_engine.py      (intent → destination)     │
│           → router/dispatcher.py          calls exactly one of:      │
│                 ├─ rag_chain.py    → Pinecone + Groq                 │
│                 └─ mcp_server/     → Zoho People API (self-scoped)   │
│           → router/response_formatter.py  (templated, no 2nd LLM)    │
│           → router/observability.py       (structured routing logs)  │
│                                                                       │
│  /upload-documents, /documents   document_processor.py + ingest.py   │
│                                    (admin-only, RBAC-gated)           │
│                                                                       │
│  Also serves the built frontend (frontend_dist/) at "/"              │
└───────┬───────────────────┬────────────────────────┬─────────────────┘
        │                   │                        │
        ▼                   ▼                        ▼
┌────────────────┐  ┌────────────────────┐  ┌──────────────────────┐
│  Groq API        │  │  Pinecone (cloud)   │  │  Zoho (Accounts API   │
│  (LLM)           │  │  vector index        │  │  + People API)        │
│  or Ollama        │  │  "zensark-knowledge"│  └──────────────────────┘
│  (local fallback)  │  └────────────────────┘
└────────────────┘
```

## Tech Stack

**Backend** (`backend/`, Python 3.11)
- FastAPI + Uvicorn — web framework/server
- LangChain (`langchain`, `langchain-community`, `langchain-groq`, `langchain-ollama`, `langchain-pinecone`) — LLM/retriever orchestration
- Pinecone (`pinecone` client) — vector database, also hosts the embedding model (Inference API)
- spaCy — sentence-aware text chunking
- PyMuPDF (`pymupdf`), `python-docx`, `beautifulsoup4` — document text extraction
- `PyJWT` — signed backend session cookies
- `cryptography` (Fernet) — at-rest encryption for stored Zoho tokens (and the single admin Zoho connection, if internal login is enabled)
- `bcrypt` — password hashing for internal-login accounts (never Zoho's own password)
- `httpx` — Zoho API calls (a single shared `AsyncClient` reused across MCP calls)
- Pydantic — request/response validation
- Rich — colored console logging
- pytest + pytest-asyncio (dev-only, `requirements-dev.txt`) — the test suite under `backend/tests/`

**Frontend** (`frontend/`, React 18 + TypeScript)
- Vite 6 — build tool/dev server
- Tailwind CSS v4 (via `@tailwindcss/vite` plugin) — styling
- shadcn/ui + Radix UI primitives — component library (subset actually used)
- Wouter — lightweight client-side routing
- TanStack Query — server-state/data fetching
- `react-markdown` + `remark-gfm` + `remark-breaks` — renders AI responses safely, including single-newline line breaks
- Vitest + Testing Library — unit tests

**Infra**
- Docker (multi-stage build: Node stage builds the frontend, Python stage runs the backend and serves it)
- Render — hosting (Docker-based web service, auto-deploys on push to the `render` remote)

## Project Structure

```
Zensark_chatbot/
├── backend/
│   ├── api.py                    # FastAPI app: all HTTP endpoints, session storage
│   ├── config.py                 # Centralized settings, loaded from env vars
│   ├── rag_chain.py               # RAG pipeline: retrieval + prompt building + LLM call
│   ├── retriever.py               # Pinecone vector store access (singleton client/embeddings)
│   ├── ingest.py                  # Document -> spaCy chunks -> Pinecone pipeline
│   ├── document_processor.py      # Per-file-type text extraction (PDF/DOCX/TXT/HTML/MD)
│   ├── auth/                      # Phase 2: Zoho OAuth + sessions + RBAC
│   │   ├── oauth.py                 # Zoho OAuth client (authorize/token/userinfo, DC-aware)
│   │   ├── session.py               # JWT session cookie + OAuth state cookie
│   │   ├── token_vault.py           # Fernet-encrypted in-memory Zoho token storage
│   │   ├── roles.py                 # resolve_role(email) - backend-owned ADMIN_EMAILS allowlist
│   │   ├── dependencies.py          # get_current_user / require_admin FastAPI dependencies
│   │   ├── admin_connection.py      # Phase 6: single encrypted org-wide Zoho connection
│   │   ├── directory.py             # Phase 6: cached employee directory, synced via admin_connection
│   │   ├── accounts.py              # Phase 6: bcrypt-hashed internal-login accounts (email+password)
│   │   └── router.py                # /auth/login, /callback, /logout, /me, /config, /internal/*
│   ├── mcp_server/                # Phase 3: Zoho People MCP-shaped tool server
│   │   ├── zoho_people_client.py    # Thin Zoho People API wrapper (leave/forms/profile/org-wide)
│   │   ├── identity.py              # Resolves a valid Zoho access token for the session (per-user
│   │   │                            #   token, or the shared admin connection for internal-login)
│   │   ├── tools.py                  # ToolSpec registry (own-data + admin/HR-only org tools)
│   │   ├── server.py                 # call_tool(tool_name, user) dispatcher
│   │   └── router.py                 # /mcp/tools/{tool_name}, admin-only /mcp/debug/*
│   ├── router/                    # Phase 4/5: intelligent request routing
│   │   ├── intents.py                # Intent enum + the intent -> destination registry
│   │   ├── intent_classifier.py       # Rule layer + constrained LLM fallback
│   │   ├── routing_engine.py          # Pure intent -> destination lookup
│   │   ├── dispatcher.py              # Calls RAG or MCP, catches failures
│   │   ├── response_formatter.py      # Structured results -> user-facing sentences
│   │   ├── observability.py           # One structured log line per routed request
│   │   └── chat_orchestrator.py       # The one function api.py calls for chat
│   ├── tests/                     # pytest suite (80 tests): router package, auth gate, Phase 6 internal login
│   └── __init__.py
├── frontend/
│   ├── src/
│   │   ├── App.tsx                # Router root (wouter), providers
│   │   ├── main.tsx                # React entry point
│   │   ├── pages/ChatPage.tsx      # Main chat screen, gates on auth state (SignInGate)
│   │   ├── pages/not-found.tsx     # 404 page
│   │   ├── components/             # ChatMessage, Sidebar, UserSidebar, ui/ (shadcn components)
│   │   ├── hooks/                  # use-auth, use-chat, use-session, use-system,
│   │   │                           #   use-api-config, use-toast, use-mobile
│   │   └── index.css               # Design tokens (CSS variables), Tailwind import
│   ├── public/images/              # Static assets Vite copies as-is (logo, avatar)
│   ├── index.html                  # HTML shell, favicon, Google Fonts preconnect
│   └── vite.config.ts              # Vite + Tailwind + React plugin config
├── data/documents/                 # Uploaded source documents land here (transient - see note below)
├── Dockerfile                      # Multi-stage build: frontend (Node) -> backend (Python)
├── requirements.txt                 # Backend Python dependencies (production image)
├── requirements-dev.txt             # + pytest/pytest-asyncio, not installed in the prod image
├── pytest.ini                       # asyncio_mode, testpaths -> backend/tests
├── .env.example                     # Template for local-dev environment variables
├── docs/ZOHO_ADMIN_TOKEN_SETUP.md    # One-time setup: the admin connection behind internal login
└── README.md                        # This file
```

> **Note on `data/documents/`**: this holds the raw uploaded files temporarily during processing. It is **not** the source of truth for what the chatbot knows — that's Pinecone. This local folder does not persist across container restarts, but that's fine because the actual embeddings already live in Pinecone by the time a restart happens.

## How It Works

### Ingestion (uploading a document)

1. A file is uploaded via `POST /upload-documents` (admin only) or the Admin panel in the UI.
2. `document_processor.py` extracts plain text based on file type (PyMuPDF for PDF, python-docx for DOCX, BeautifulSoup for HTML, direct read for TXT/MD).
3. `ingest.py`'s `split_documents()` runs the text through a blank spaCy pipeline with just a rule-based sentencizer, grouping whole sentences into chunks up to `CHUNK_SIZE` characters, carrying `CHUNK_OVERLAP` characters of context into the next chunk.
4. Each chunk is embedded using `llama-text-embed-v2` (via Pinecone's Inference API) and upserted into the Pinecone index (auto-created on first use, dimension 1024, cosine similarity, AWS serverless).

### Authentication

1. The user clicks sign in → `GET /auth/login` redirects to Zoho's OAuth consent screen.
2. Zoho redirects back to `GET /auth/callback` with an authorization code (plus an `accounts-server` param telling us which Zoho data center the account actually lives on).
3. The backend exchanges the code for Zoho tokens and fetches the verified profile (ZUID, email, name) from Zoho Accounts.
4. `resolve_role(email)` checks the email against the `ADMIN_EMAILS` allowlist — `admin` if present, `employee` otherwise. This is the *only* thing that determines role; nothing from the client is ever trusted.
5. The backend issues its own signed JWT session cookie (sliding renewal, `SESSION_TTL_MINUTES`). Zoho's own access/refresh tokens are Fernet-encrypted and stored server-side only, in an in-memory Token Vault keyed by ZUID.
6. Every protected endpoint requires a valid session (`Depends(get_current_user)`); admin-only endpoints additionally require the admin role (`Depends(require_admin)`).

### Internal login (optional alternative to the Zoho redirect)

Disabled by default (`ENABLE_INTERNAL_LOGIN=false`). When enabled:

1. A background task syncs the full employee roster from Zoho People into an in-memory directory (`auth/directory.py`), using one privileged, org-wide Zoho connection set up once by an admin (`auth/admin_connection.py` — see `docs/ZOHO_ADMIN_TOKEN_SETUP.md`), re-synced on a timer (`DIRECTORY_SYNC_INTERVAL_MINUTES`).
2. First time, an employee "claims" their account: `POST /auth/internal/claim` with their Zoho email + a **new password they set inside the app**. This is deliberately **not** their real Zoho password — Zoho's OAuth API has no endpoint to validate that against, and prompting for a corporate password on a third-party page is a phishing pattern. The email must already exist in the synced directory, or the claim is rejected.
3. From then on, `POST /auth/internal/login` with that email/password issues the same signed JWT session cookie the Zoho-OAuth path issues — the rest of the app (chat, MCP tools, RBAC) doesn't know or care which login path was used, except for one thing:
4. MCP tool calls for an internal-login session use the shared admin connection instead of a personal Zoho token (there isn't one), scoped to that employee's own cached directory record — never another employee's, and never picked by anything the client sends.
5. `GET /auth/config` tells the frontend whether to show the email/password option at all; the Zoho OAuth button is always available regardless.

### Answering a question (the routing layer)

1. `POST /chat` or `/chat/stream` receives a question + session ID, already authenticated.
2. `chat_orchestrator.py` classifies the question: a rule layer resolves common phrasings for free — greetings, "how many leaves do I have," "what is the *X* policy," etc. Anything it can't confidently match falls back to a single constrained, temperature-0 LLM classification call, restricted to a fixed set of intent names.
3. A compound question (asking for two different things) or an unrecognized one is caught here — the user is asked to rephrase or split it, never silently guessed or defaulted to RAG.
4. `routing_engine.py` resolves the classified intent to exactly one destination through a registry: general chat, RAG, or a specific MCP tool. Some tools (the admin/HR-only org reports) carry a `required_role` — `dispatcher.py` checks the caller's role against it *before* the tool ever runs, so a non-admin session never even reaches `mcp_server`.
5. `dispatcher.py` calls that destination — `rag_chain.py` (Pinecone retrieval + Groq generation) or `mcp_server/server.py` (resolves the caller's own Zoho access token — from the Token Vault for a Zoho-OAuth session, or the shared admin connection for an internal-login session — and calls the tool; no employee identifier ever passed in, identity comes only from the session).
6. MCP results are rendered into a sentence by a fixed template (`response_formatter.py`), not a second LLM call.
7. `observability.py` logs one line per request: intent, destination, classification method, per-stage latency, status — never the question text, the answer, or any employee data.
8. The answer streams back to the UI token-by-token (`/chat/stream`, revealed word-by-word regardless of source) or as a single response (`/chat`).

## Environment Variables

Copy `.env.example` to `.env` for local development. **On Render, these are set as the service's environment variables instead — editing `.env.example` has no effect on the live app.**

| Variable | Default | Purpose |
|---|---|---|
| `USE_GROQ_API` | `false` | Set `true` to use Groq as the LLM (recommended). Falls back to Ollama if `false` or the key is missing. |
| `GROQ_API_KEY` | _(empty)_ | Your Groq API key. **Secret.** |
| `GROQ_MODEL` | `llama-3.3-70b-versatile` | Groq model name. |
| `OLLAMA_BASE_URL` | `http://localhost:11434` | Ollama server URL, used only if Groq isn't active. |
| `LLM_MODEL` | `llama3` | Ollama model name (fallback path). |
| `LLM_TEMPERATURE` | `0.1` | Sampling temperature for chat generation (the routing classifier always uses `0`, hardcoded). |
| `LLM_MAX_TOKENS` | `512` | Max tokens per chat response. |
| `EMBEDDING_MODEL` | `llama-text-embed-v2` | Pinecone-hosted embedding model. |
| `PINECONE_API_KEY` | _(empty)_ | Your Pinecone API key. **Secret.** |
| `PINECONE_INDEX_NAME` | `zensark-knowledge` | Pinecone index name (auto-created if missing). |
| `PINECONE_CLOUD` | `aws` | Cloud provider for Pinecone's serverless index spec. |
| `PINECONE_REGION` | `us-east-1` | Region for Pinecone's serverless index spec. |
| `CHUNK_SIZE` | `400` | Target characters per chunk during ingestion. |
| `CHUNK_OVERLAP` | `50` | Characters of overlap carried between consecutive chunks. |
| `RETRIEVER_TOP_K` | `5` | Number of chunks retrieved per query. |
| `RETRIEVER_SEARCH_TYPE` | `similarity` | `similarity` or `mmr`. |
| `MEMORY_MAX_MESSAGES` | `10` | Max messages kept per conversation session (in-memory, not persisted). |
| `API_HOST` | `127.0.0.1` | Host the FastAPI server binds to. |
| `API_PORT` | `8000` | Port the FastAPI server binds to (Render injects its own `PORT` at runtime instead). |
| `API_RELOAD` | `true` | Auto-reload on code changes (local dev only). |
| `MAX_UPLOAD_FILES` | `5` | Max files per upload request. |
| `MAX_FILE_SIZE_MB` | `20` | Max size per uploaded file. |
| `ZOHO_CLIENT_ID` / `ZOHO_CLIENT_SECRET` | _(empty)_ | From your app registration at [api-console.zoho.com](https://api-console.zoho.com). **Secret.** |
| `ZOHO_REDIRECT_URI` | `http://localhost:8000/auth/callback` | Must exactly match the redirect URI registered in the API console. |
| `ZOHO_ACCOUNTS_BASE_URL` | `https://accounts.zoho.com` | Your org's Zoho data center (`.in` / `.eu` / `.com.cn` / `.jp`, etc.). |
| `ZOHO_SCOPES` | `AaaServer.profile.READ,ZOHOPEOPLE.leave.READ,ZOHOPEOPLE.employee.READ,ZOHOPEOPLE.forms.READ` | OAuth scopes requested at login. |
| `ZOHO_PEOPLE_BASE_URL` | `https://people.zoho.com` | Zoho People's API domain — same per-DC pattern as accounts, but a different host. |
| `SESSION_SECRET_KEY` | _(empty, required)_ | Signs the backend's JWT session cookie. Generate: `python -c "import secrets; print(secrets.token_urlsafe(32))"`. **Secret — the app refuses to start without one.** |
| `TOKEN_ENCRYPTION_KEY` | _(empty, required)_ | Fernet key encrypting stored Zoho tokens at rest. Generate: `python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"`. **Secret.** |
| `SESSION_TTL_MINUTES` | `30` | Session cookie lifetime (sliding renewal on activity). |
| `SESSION_COOKIE_SECURE` | `true` | `false` only for local `http://` dev — must stay `true` behind TLS. |
| `FRONTEND_URL` | `http://localhost:5173` | Where `/auth/callback` and `/auth/logout` send the browser back to. |
| `ADMIN_EMAILS` | _(empty)_ | Comma-separated Zoho account emails granted the `admin` role. |
| `ENABLE_INTELLIGENT_ROUTING` | `true` | Rollback valve — set `false` to revert to always-RAG-except-small-talk behavior without a redeploy. |
| `ENABLE_INTERNAL_LOGIN` | `false` | Enables the chatbot-only email/password login alongside the Zoho OAuth redirect. See `docs/ZOHO_ADMIN_TOKEN_SETUP.md` before enabling. |
| `ZOHO_ADMIN_REFRESH_TOKEN` | _(empty)_ | The one-time admin/self-client refresh token backing internal login. **Secret.** |
| `ZOHO_ADMIN_ACCOUNTS_BASE_URL` | same as `ZOHO_ACCOUNTS_BASE_URL` | Accounts domain the admin token was issued from (only differs if that account is on another Zoho DC). |
| `INTERNAL_LOGIN_BCRYPT_ROUNDS` | `12` | bcrypt work factor for internal-login password hashes. |
| `DIRECTORY_SYNC_INTERVAL_MINUTES` | `60` | How often the employee directory re-syncs from Zoho People while internal login is enabled. |

## Local Development

### Backend

```bash
cd Zensark_chatbot
python -m venv .venv
.venv\Scripts\activate          # Windows
# source .venv/bin/activate     # macOS/Linux
pip install -r requirements.txt
copy .env.example .env          # Windows: copy, macOS/Linux: cp
# edit .env with your real GROQ_API_KEY, PINECONE_API_KEY, Zoho app credentials,
# and generate SESSION_SECRET_KEY / TOKEN_ENCRYPTION_KEY (commands above)
uvicorn backend.api:app --reload --port 8000
```

API docs (Swagger UI) available at `http://localhost:8000/docs` once running.

### Frontend

```bash
cd Zensark_chatbot/frontend
npm install
npm run dev
```

Runs on `http://localhost:5173` by default.

### Ingesting documents via CLI (without the API)

```bash
python backend/ingest.py --docs-dir data/documents
# add --reset to wipe and rebuild the Pinecone index from scratch
```

## Running Tests

```bash
pip install -r requirements-dev.txt
pytest
```

80 tests under `backend/tests/`: the rule-based classifier (table-driven, every example phrasing, including the admin/HR org-report intents), the LLM fallback (mocked — malformed output, out-of-enum output, and call failures all resolve safely to `Unknown`), routing registry resolution, response formatting (including that no internal system name ever leaks into a user-facing string), the dispatcher (including that MCP is only ever called with a tool name and the server-side user object, never anything derived from the question, and that `required_role` denies a non-matching role *before* the tool is ever invoked), the orchestrator's compound/unknown short-circuits and rollback flag, an integration check that every protected endpoint 401s against the real app without a session, and Phase 6's internal login (account claim/verify/password hashing, the employee directory sync, the admin connection's token caching/refresh, and the `/auth/internal/*` endpoints end-to-end via `TestClient`).

## API Reference

All endpoints are served from the same origin as the frontend in production.

| Method | Path | Description |
|---|---|---|
| `GET` | `/status` | Health check + vector store stats. |
| `GET` | `/auth/login` | Redirect to Zoho for authentication. |
| `GET` | `/auth/callback` | Zoho redirects back here with an authorization code. |
| `POST` | `/auth/logout` | Clear session + revoke stored Zoho tokens. |
| `GET` | `/auth/me` | Current session's identity (401 if signed out). |
| `GET` | `/auth/config` | Whether internal login is enabled (frontend uses this to decide what to show). |
| `POST` | `/auth/internal/claim` | First-time chatbot-only password setup for a directory-listed employee. 404 if `ENABLE_INTERNAL_LOGIN` is off. |
| `POST` | `/auth/internal/login` | Sign in with the internal email/password. 404 if `ENABLE_INTERNAL_LOGIN` is off. |
| `POST` | `/auth/internal/sync-directory` | Admin only. Force an immediate employee-directory resync. |
| `POST` | `/chat` | Ask a question — automatically routed to RAG, an MCP tool, or general chat. |
| `POST` | `/chat/stream` | Same, streamed as Server-Sent Events. |
| `GET` | `/history/{session_id}` | Get a session's conversation history. |
| `POST` | `/clear/{session_id}` | Clear a session's conversation history (keeps the session alive). |
| `POST` | `/new-session` | Create a new session ID. |
| `GET` | `/suggestions` | 3 dynamically-generated example questions based on indexed content. |
| `POST` | `/mcp/tools/{tool_name}` | Directly invoke one MCP tool for the signed-in employee (test surface — the chat UI itself reaches these automatically via routing). `get_org_leave_summary` / `list_team_roster` require the admin role. |
| `GET` | `/mcp/debug/forms`, `/mcp/debug/form-fields`, `/mcp/debug/employee-record` | Admin-only diagnostics for exploring real Zoho People form/field names. |
| `POST` | `/upload-documents` | Admin only. Upload 1-5 files, extract + chunk + embed + store in Pinecone. |
| `POST` | `/ingest` | Legacy endpoint: saves files and runs ingestion as a background task. Prefer `/upload-documents`. |
| `GET` | `/documents` | Admin only. List files currently in the local documents folder. |
| `DELETE` | `/documents` | Admin only. Clear all vectors from Pinecone and delete local document files. |

## Roles & Authorization

Every user authenticates via real Zoho OAuth 2.0, or — if `ENABLE_INTERNAL_LOGIN` is on — a chatbot-owned email/password tied to a Zoho-synced directory email (never the employee's real Zoho password; see [How It Works](#how-it-works)). Role is resolved **entirely server-side**, from `ADMIN_EMAILS` (an env-var allowlist of Zoho account emails) — the same `resolve_role()` call regardless of which login path was used:

- **`employee`** (default for anyone who completes login): full chat access — company documents (RAG) and their own Zoho People data (MCP). No document-management access, no admin/HR org-wide reports.
- **`admin`**: everything an employee can do, plus uploading/resetting the knowledge base, the `/mcp/debug/*` diagnostics, admin/HR-only chat questions (org leave summary, team roster), and triggering a directory resync.

Admin/HR-only intents are gated at the routing layer (`RouteTarget.required_role`, checked in `dispatcher.py`) — a non-admin session gets a plain "not available to your account" reply, and the underlying MCP tool is never invoked at all.

See [Known Limitations](#known-limitations--security-notes) for real, currently-open gaps in this model.

## Deployment

This project deploys to **Render** (Docker-based web service):

1. `git push render main` — pushes to a dedicated remote (separate from `origin`/GitHub).
2. Render auto-builds the same multi-stage `Dockerfile` used for local Docker builds (Node stage builds the frontend, Python stage installs backend dependencies and serves both from one container) and redeploys.
3. Environment variables/secrets are set directly in the Render dashboard — never committed anywhere.

Previously deployed to Hugging Face Spaces; moved off after Hugging Face restricted free-tier hosting to Gradio/Streamlit SDKs, making Docker Spaces (which this app needs) a paid-only feature.

## Known Limitations & Security Notes

- **No check that a logging-in account actually belongs to Zensark.** Any Zoho account that completes the OAuth consent screen gets the `employee` role and full chat access (including RAG over company documents) — `resolve_role()` only decides *admin vs. employee*, not *is this person allowed here at all*. In practice, MCP tool calls fail for accounts that aren't actually provisioned in Zensark's Zoho People org (Zoho's own API returns errors for those), but that's an incidental side effect, not an enforced check — and it does nothing to restrict RAG/general chat access. A real fix would check the account's email domain (or an explicit allowlist) at `/auth/callback`, before a session is ever issued.
- **Sessions and the Token Vault are in-memory.** Both are lost on every backend restart or redeploy — including Render's free-tier idle spin-down. Affected users simply need to sign in again; nothing is corrupted.
- **Conversation memory is also in-memory**, keyed per `(zuid, session_id)` — not persisted, and not shared if you ever scale to multiple backend instances.
- **Only 3 MCP tools exist today**: leave balance, employee profile, reporting manager. The classifier recognizes `attendance` and `holiday_calendar` intents but has no tool for them yet — those get a graceful "not available yet" reply rather than an error.
- **Low-confidence-retrieval handling isn't implemented.** The router doesn't currently look at Pinecone similarity scores to decide when a RAG match is too weak to trust; `retriever.py` would need to surface scores first. Flagged as a fast-follow.
- **No rate limiting or per-user quotas** on `/chat` or `/upload-documents` — anyone with a valid session can consume your Groq/Pinecone/Zoho quota.
- **Legacy `.doc` (pre-2007 binary Word format) is not supported** — only `.docx`.
- **`/ingest` is a legacy endpoint**, kept for backward compatibility; new integrations should use `/upload-documents`.
- The Zoho People leave-balance report endpoint does **not** self-scope for Admin-role callers by default (confirmed empirically against a real org) — `get_leave_balance` works around this with an explicit `employee=[erecno]` filter. See the comment in `mcp_server/zoho_people_client.py` for the full story.
- **Internal login accounts are in-memory too** (`auth/accounts.py`), same tradeoff as sessions/Token Vault above — a restart means employees claim their password again, not a data loss (their real Zoho account is untouched).
- **The admin Zoho connection is a single high-value credential.** If `ENABLE_INTERNAL_LOGIN` is on, every internal-login session's MCP calls go through one shared, encrypted, org-wide admin token (`auth/admin_connection.py`) rather than a personal one — compromising it means broader exposure than compromising any one employee's own token. Treat `ZOHO_ADMIN_REFRESH_TOKEN` with the same care as `TOKEN_ENCRYPTION_KEY`/`SESSION_SECRET_KEY`, and see `docs/ZOHO_ADMIN_TOKEN_SETUP.md` for how to rotate it.
- **The employee directory can be briefly stale.** It re-syncs on `DIRECTORY_SYNC_INTERVAL_MINUTES` (default hourly), not on every request — a very recent hire/departure in Zoho People may not be reflected in internal-login claim eligibility or admin/HR org reports until the next sync (or `POST /auth/internal/sync-directory`).
