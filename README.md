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
   - [HR Portal (Dashboard)](#hr-portal-dashboard)
7. [Environment Variables](#environment-variables)
8. [Getting Started: Full Setup Guide](#getting-started-full-setup-guide)
9. [Running Tests](#running-tests)
10. [API Reference](#api-reference)
11. [Roles & Authorization](#roles--authorization)
12. [Deployment](#deployment)
13. [Known Limitations & Security Notes](#known-limitations--security-notes)

---

## Overview

Zensark AI Assistant combines five things behind one chat interface — plus a full HR dashboard alongside it:

- **RAG over company documents** — upload internal documents (policies, handbooks, guides); employees ask natural-language questions and get answers grounded in that content.
- **Zoho OAuth 2.0 authentication** — every user signs in with their real Zoho account. This app never sees or stores a password.
- **Optional internal (chatbot-only) login** — an alternative to the Zoho redirect: employees sign in with their Zoho email plus a separate, chatbot-owned password. Backed by one org-wide admin Zoho connection instead of a per-employee OAuth token — see [How It Works](#how-it-works) and [Known Limitations](#known-limitations--security-notes) before enabling it.
- **A Zoho People MCP server** — tools (`get_leave_balance`, `get_employee_profile`, `get_reporting_manager`, `get_holiday_calendar`, `get_my_leave_requests`, `get_my_attendance`, plus self-service writes: `apply_leave_via_chat`, `cancel_leave_via_chat`, `regularize_attendance_via_chat`) that act only on the signed-in employee's own data, plus admin/HR-only org-wide tools (`get_org_leave_summary`, `list_team_roster`, `list_pending_leave_requests`, `get_org_leave_calendar`, `get_hr_analytics_summary`, `approve_leave_via_chat`, `reject_leave_via_chat`). Identity is always resolved server-side from the session — never from anything the client sends.
- **A real tool-calling agent** — Groq's `llama-3.3-70b-versatile`, given the tool list this session is authorized for, decides from actual language understanding whether to answer directly, search company documents, or call one or more HR tools — including now performing multi-field writes (apply for leave, submit a regularization) directly from a natural-language request. No keyword patterns to maintain, no fixed intent list to fall outside of.
- **An HR portal (dashboard)** — a full set of routed pages alongside chat: leave balance with an EL/entitlement accrual projection, leave application/cancellation, a holiday & team calendar, a searchable org directory, attendance history + regularization requests, a self-service profile page, and a computed (not pushed) notification feed. Admins additionally get an approvals queue (with bulk approve/reject and CSV export), an analytics dashboard (headcount, leave trends), a leave-policy settings page, and an audit log. A command palette (`Ctrl`/`Cmd`+`K`) jumps to any page or action. See [HR Portal](#hr-portal-dashboard) below.
- **Real persistence** — sessions' Zoho tokens, internal-login accounts, the employee directory cache, the leave policy, and notification state are all backed by Postgres, not just in-memory/local-file state — the app survives a redeploy without employees needing to re-authenticate or admins needing to reconfigure anything.

**Backend**: FastAPI (Python). **Frontend**: React + Vite + TypeScript, served by the same backend container (same-origin deployment). **Vector store**: Pinecone. **Database**: Postgres (via `asyncpg`, no ORM). **LLM**: Groq (`llama-3.3-70b-versatile`), with an optional local Ollama fallback. The whole thing ships as a single Docker image, deployable in one step via [`render.yaml`](#deployment).

## Key Features

- **Multi-format document upload**: PDF, DOCX, DOC (partial), TXT, MD, HTML/HTM.
- **Sentence-aware chunking**: spaCy's rule-based sentence boundary detection, so chunks don't cut mid-sentence.
- **Semantic retrieval**: similarity or MMR search against Pinecone, top-k configurable.
- **Conversational memory**: per-employee, per-session (scoped by `zuid:session_id` so one employee can never read another's history).
- **Zoho OAuth 2.0 login**: backend-issued signed JWT session cookie, separate from Zoho's own tokens; Zoho refresh/access tokens are Fernet-encrypted and kept server-side only.
- **Backend-owned RBAC**: an `ADMIN_EMAILS` allowlist resolved server-side gates document management — never trusted from the client.
- **Zoho People MCP tools**: leave balance, employee profile, reporting manager, apply/cancel leave, regularize attendance — each self-scoped to the caller only; plus admin/HR-only org leave summary and team roster tools, role-gated at the point every tool actually executes (`mcp_server/server.py`'s `call_tool`), not just in what's offered to the model.
- **Optional internal login**: chatbot-owned email/password accounts (never the employee's real Zoho password), claimed once against a Zoho-synced employee directory, backed by a single encrypted org-wide admin Zoho connection.
- **Real agentic tool-calling**: the model itself decides which tool(s) a message needs and composes the reply from the real result — a deliberate tradeoff of the earlier "LLM never sees employee data" guarantee for genuine natural-language understanding (see [How It Works](#answering-a-question-real-agent-tool-calling)). Tool errors are sanitized before the model ever sees them, so a raw system error can never be repeated back to the user.
- **Streaming responses**: `/chat/stream` reveals the answer as Server-Sent Events for a real-time typing effect, regardless of which engine produced it.
- **Graceful "not found" handling**: if nothing relevant is in the knowledge base, the assistant responds warmly and points the user to `info@zensark.com`.
- **Structured agent logs**: which tools were called, iteration count, and latency logged per turn — never the question text, the answer, or any tool result value.
- **Admin controls**: real, backend-enforced (upload documents, reset the knowledge base) — not a client-side gate.
- **HR dashboard**: a persistent nav rail alongside chat leading to Dashboard, Leave, Calendar, Directory, and Attendance pages (plus Approvals, Analytics, and Policy Settings for admins) — all backed by typed REST endpoints under `/hr/*`, not just chat Q&A.
- **Leave application workflow**: employees apply for and cancel leave requests from the Leave page; HR/admins get a real approval queue (approve/reject with an optional comment).
- **Manager-scoped approvals**: a direct reporting manager (per Zoho's `Reporting_To` field, synced into the employee directory) can also approve/reject their own reports' leave requests — from the dashboard or by chatting with the bot — without needing the global admin role. Global admins keep their existing org-wide approve-anything capability alongside it; a manager can only ever act on their own team, enforced server-side on every request, not just hidden in the UI.
- **Configurable accrual/entitlement policy**: admins set each leave type's annual entitlement and accrual frequency (monthly/quarterly/yearly) in the Policy Settings page — this is what powers "how many sick leaves do I get" and "how long until my next EL" everywhere (chat and dashboard alike), since Zoho's own balance report doesn't expose entitlement/accrual data directly.
- **Computed notification feed**: no push infrastructure — `GET /hr/notifications` computes leave-status changes, upcoming holidays, and upcoming birthdays/work-anniversaries fresh on every call, polled by the UI's notification bell.
- **HR analytics**: headcount by department and leave-days-booked-by-type, charted for admins, exportable to CSV.
- **Chat-driven approve/reject**: an admin or a direct manager can approve/reject a specific pending leave request by name in natural language ("approve Ada's leave request") — the agent extracts the employee name (and leave type, if needed to disambiguate) and matches it against the pending-requests list *they're allowed to see*, never guessed if ambiguous, and never crossing into another team's requests. Audit-logged the same as the dashboard's buttons.
- **Admin audit log**: every approve/reject/policy change — from the dashboard or from chat, by an admin or a manager — is recorded with who, what, and when, visible on its own page.
- **Bulk actions & CSV export**: select multiple pending leave requests to approve/reject at once; export analytics and the directory to CSV.
- **Real natural-language understanding**: since the agent understands the message itself rather than matching substrings, phrasing that used to fall through to "I'm not sure what you're asking" (e.g. "take 1 leave for me", "what can this assistant do?") is now understood the same as any more expected phrasing would be — there's no fixed list of recognized phrases to keep expanding.
- **Command palette**: `Ctrl`/`Cmd`+`K` from anywhere in the app to jump to any page or common action.
- **Employee self-service profile**: employees can update their own mobile number and emergency contact directly (writes to Zoho People); everything else on the profile (designation, department, salary, manager, status) stays admin/HR-controlled.
- **Real persistence via Postgres**: no ORM, idempotent schema bootstrap at startup (`backend/db.py`) — see [How It Works](#hr-portal-dashboard) for the cache-aside design (reads stay in-memory-fast; writes go through the database).
- **Zoho connection health page**: an admin-only dashboard page (`/admin/zoho-health`) that checks whether the shared admin Zoho connection can currently mint an access token, shows the scopes this app is configured to request, and surfaces the most recent Zoho API error from either door into Zoho (chat or the dashboard) — the fastest way to tell a real outage apart from the known OAuth-scope gap below, without needing to read server logs.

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
│                    encrypted Token Vault (Zoho tokens, Postgres-      │
│                    backed cache-aside) + optional internal login      │
│                    (accounts.py, directory.py, admin_connection.py)  │
│                                                                       │
│  /chat, /chat/stream                                                  │
│      → router/chat_orchestrator.py  - real tool-calling agent loop   │
│           → Groq llama-3.3-70b-versatile, bound to this session's    │
│             authorized tools (ChatGroq.bind_tools)                   │
│           → mcp_server/server.py   executes any tool call, re-checks │
│             required_role, sanitizes errors before the model sees    │
│             them, then calls one of:                                 │
│                 ├─ rag_chain.py's retriever  → Pinecone search        │
│                 └─ mcp_server/tools.py       → Zoho People API        │
│           → router/observability.py  (tools called, latency, no PII) │
│                                                                       │
│  /upload-documents, /documents   document_processor.py + ingest.py   │
│                                    (admin-only, RBAC-gated)           │
│                                                                       │
│  /hr/*  hr/router.py  - the dashboard's REST API, reuses the SAME     │
│         handler functions as the MCP tools above (no parallel logic) │
│           ├─ leave balance/requests/apply/cancel, holidays,          │
│           │   directory, attendance/regularize, profile, notifications│
│           ├─ admin/*: approvals, leave calendar, analytics,          │
│           │   leave-policy CRUD, audit log (hr/audit.py)             │
│           └─ hr/notifications.py - computed-on-read, no scheduler     │
│                                                                       │
│  db.py  Postgres pool + schema bootstrap - backs token_vault,        │
│         internal accounts, directory cache, leave_policy,            │
│         notification state, audit_log (cache-aside: reads stay       │
│         in-memory-fast, writes go through the database)              │
│                                                                       │
│  Also serves the built frontend (frontend_dist/) at "/"              │
└───────┬───────────────────┬────────────────────────┬───────────┬─────┘
        │                   │                        │           │
        ▼                   ▼                        ▼           ▼
┌────────────────┐  ┌────────────────────┐  ┌──────────────────────┐ ┌──────────┐
│  Groq API        │  │  Pinecone (cloud)   │  │  Zoho (Accounts API   │ │ Postgres │
│  (LLM)           │  │  vector index        │  │  + People API)        │ │ (Render  │
│  or Ollama        │  │  "zensark-knowledge"│  └──────────────────────┘ │ or other)│
│  (local fallback)  │  └────────────────────┘                          └──────────┘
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
- `asyncpg` — Postgres driver, no ORM (`backend/db.py`) — a handful of simple tables, idempotent `CREATE TABLE IF NOT EXISTS` DDL run at startup instead of a migration framework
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
- `react-hook-form` + `zod` + `@hookform/resolvers` — HR portal form validation (leave application, attendance regularization, leave-policy settings)
- `recharts` — HR analytics charts (headcount by department, leave days booked by type)
- `cmdk` — the command palette (`Ctrl`/`Cmd`+`K`)
- Vitest + Testing Library — unit tests

**Infra**
- Postgres — persistence for the Token Vault, internal-login accounts, employee directory cache, leave policy, notification state, and audit log
- Docker (multi-stage build: Node stage builds the frontend, Python stage runs the backend and serves it)
- `render.yaml` — a Render Blueprint provisioning the web service + a Postgres database in one step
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
│   ├── db.py                      # Phase 8: Postgres pool + idempotent schema bootstrap
│   ├── auth/                      # Phase 2: Zoho OAuth + sessions + RBAC
│   │   ├── oauth.py                 # Zoho OAuth client (authorize/token/userinfo, DC-aware)
│   │   ├── session.py               # JWT session cookie + OAuth state cookie
│   │   ├── token_vault.py           # Fernet-encrypted, Postgres-backed Zoho token storage
│   │   ├── roles.py                 # resolve_role(email) - backend-owned ADMIN_EMAILS allowlist
│   │   ├── dependencies.py          # get_current_user / require_admin FastAPI dependencies
│   │   ├── admin_connection.py      # Phase 6: single encrypted org-wide Zoho connection (no DB
│   │   │                            #   needed - re-derives from the durable refresh-token env var)
│   │   ├── directory.py             # Phase 6: cached employee directory, Postgres-backed, synced via admin_connection
│   │   ├── accounts.py              # Phase 6: bcrypt-hashed internal-login accounts, Postgres-backed
│   │   └── router.py                # /auth/login, /callback, /logout, /me, /config, /internal/*
│   ├── mcp_server/                # Phase 3/7/8/10: Zoho People MCP-shaped tool server
│   │   ├── zoho_people_client.py    # Zoho People API wrapper (leave/forms/profile/org-wide +
│   │   │                            #   holidays/attendance/apply-approve-reject/profile-update writes)
│   │   ├── identity.py              # Resolves a valid Zoho access token for the session (per-user
│   │   │                            #   token, or the shared admin connection for internal-login)
│   │   ├── tools.py                  # ToolSpec registry (name/description/input_schema/handler/
│   │   │                            #   required_role) - self-service + write tools, admin/approver-
│   │   │                            #   gated org tools and approve/reject-via-chat handlers
│   │   ├── server.py                 # call_tool(tool_name, user, args) - enforces required_role,
│   │   │                            #   sanitizes errors before they can reach the agent's LLM
│   │   └── router.py                 # /mcp/tools/{tool_name}, admin-only /mcp/debug/*
│   ├── router/                    # Phase 10: the real agent + supporting pieces
│   │   ├── chat_orchestrator.py       # The tool-calling agent loop (ChatGroq.bind_tools) - the one
│   │   │                            #   function api.py calls for chat
│   │   └── observability.py           # One structured log line per agent turn (tools called,
│   │                                  #   iterations, latency - never question/answer/tool data)
│   ├── hr/                        # Phase 7/8: the HR dashboard's REST API
│   │   ├── router.py                 # /hr/* endpoints - reuses mcp_server/tools.py handlers directly,
│   │   │                            #   no parallel business logic
│   │   ├── leave_policy.py            # Postgres-backed accrual/entitlement policy + projection math
│   │   ├── notifications.py           # Computed-on-read notification feed (no background scheduler)
│   │   └── audit.py                   # Admin action audit trail (dashboard AND chat-driven actions)
│   ├── tests/                     # pytest suite (157 tests): agent loop, auth gate, internal login, hr/*
│   └── __init__.py
├── frontend/
│   ├── src/
│   │   ├── App.tsx                # Router root (wouter), providers, admin-route guard, mounts CommandPalette
│   │   ├── main.tsx                # React entry point
│   │   ├── pages/ChatPage.tsx      # Main chat screen, gates on auth state (SignInGate)
│   │   ├── pages/{Dashboard,Leave,Calendar,Directory,Attendance,Profile}Page.tsx
│   │   │                          # Employee-facing HR portal pages
│   │   ├── pages/{Approvals,Analytics,PolicySettings,AuditLog,ZohoHealth}Page.tsx
│   │   │                          # Admin-only HR portal pages (route-guarded in App.tsx)
│   │   ├── pages/not-found.tsx     # 404 page
│   │   ├── components/             # ChatMessage, Sidebar, UserSidebar, AppShell (HR portal nav
│   │   │                           #   rail + auth gate), NotificationBell, CommandPalette (Ctrl/Cmd+K),
│   │   │                           #   ui/ (shadcn components, incl. command.tsx, checkbox.tsx)
│   │   ├── hooks/                  # use-auth, use-chat, use-session, use-system, use-api-config,
│   │   │                           #   use-toast, use-mobile, use-leave, use-holidays, use-directory,
│   │   │                           #   use-attendance, use-notifications, use-admin-hr, use-leave-policy,
│   │   │                           #   use-profile, use-audit-log, use-zoho-health
│   │   ├── lib/csv.ts               # Client-side CSV export helper (Analytics, Directory pages)
│   │   └── index.css               # Design tokens (CSS variables), Tailwind import
│   ├── public/images/              # Static assets Vite copies as-is (logo, avatar)
│   ├── index.html                  # HTML shell, favicon, Google Fonts preconnect
│   └── vite.config.ts              # Vite + Tailwind + React plugin config
├── data/documents/                 # Uploaded source documents land here (transient - see note below)
├── Dockerfile                      # Multi-stage build: frontend (Node) -> backend (Python)
├── render.yaml                      # Phase 8: Render Blueprint - web service + Postgres, one-step deploy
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
5. The backend issues its own signed JWT session cookie (sliding renewal, `SESSION_TTL_MINUTES`). Zoho's own access/refresh tokens are Fernet-encrypted and stored server-side only, in a Token Vault keyed by ZUID — cache-aside over Postgres as of Phase 8 (an in-memory cache for fast reads, hydrated from and written through to the database, so a restart doesn't force re-authentication).
6. Every protected endpoint requires a valid session (`Depends(get_current_user)`); admin-only endpoints additionally require the admin role (`Depends(require_admin)`).

### Internal login (optional alternative to the Zoho redirect)

Disabled by default (`ENABLE_INTERNAL_LOGIN=false`). When enabled:

1. A background task syncs the full employee roster from Zoho People into a cached directory (`auth/directory.py`, cache-aside over Postgres as of Phase 8), using one privileged, org-wide Zoho connection set up once by an admin (`auth/admin_connection.py` — see `docs/ZOHO_ADMIN_TOKEN_SETUP.md`), re-synced on a timer (`DIRECTORY_SYNC_INTERVAL_MINUTES`).
2. First time, an employee "claims" their account: `POST /auth/internal/claim` with their Zoho email + a **new password they set inside the app**. This is deliberately **not** their real Zoho password — Zoho's OAuth API has no endpoint to validate that against, and prompting for a corporate password on a third-party page is a phishing pattern. The email must already exist in the synced directory, or the claim is rejected.
3. From then on, `POST /auth/internal/login` with that email/password issues the same signed JWT session cookie the Zoho-OAuth path issues — the rest of the app (chat, MCP tools, RBAC) doesn't know or care which login path was used, except for one thing:
4. MCP tool calls for an internal-login session use the shared admin connection instead of a personal Zoho token (there isn't one), scoped to that employee's own cached directory record — never another employee's, and never picked by anything the client sends.
5. `GET /auth/config` tells the frontend whether to show the email/password option at all; the Zoho OAuth button is always available regardless.

### Answering a question (real agent, tool-calling)

Phases 1-9 used a hybrid: a rule layer matched common phrasings for free, an LLM classified the long tail into a fixed intent enum, a registry resolved that to exactly one destination, and a fixed template rendered the result into a sentence — deliberately so the LLM never saw raw employee data. That traded real language understanding for a hard privacy guarantee, and it showed: phrasing the rule layer hadn't anticipated ("what can *this assistant* do?", "take 1 leave for me") fell through to "I'm not sure what you're asking."

The current design (`router/chat_orchestrator.py`) makes the opposite, explicit tradeoff: **a real tool-calling agent** decides what to do from actual understanding of the message, and composes the reply directly from tool results — no keyword patterns to maintain, no fixed intent list to fall outside of. That means real employee data (leave balances, names, dates) now reaches the model. This was a deliberate choice the project owner opted into, not a silent default.

1. `POST /chat` or `/chat/stream` receives a question + session ID, already authenticated.
2. `chat_orchestrator.py` builds the tool list this specific session is authorized for (self-service tools for everyone; org-wide reports for admins; approve/reject and the team's pending queue for admins *or* a direct reporting manager — see [Roles & Authorization](#roles--authorization)) plus one document-search tool, and gives the model (Groq's `llama-3.3-70b-versatile` via LangChain's tool-calling, `ChatGroq.bind_tools()`) the conversation and asks it to respond.
3. If the model calls a tool, `mcp_server/server.py::call_tool` executes it — re-checking `required_role` at this boundary regardless of what was offered (defense in depth), resolving the caller's own Zoho access token (Token Vault for Zoho-OAuth, the shared admin connection for internal login), and running the handler. IDOR-prevention is unchanged from every earlier phase: the model can supply *what* to act on (dates, a leave type, an employee name to match against a list it's already allowed to see) but never *whose* data to touch — that's always resolved from the session.
4. Tool errors are sanitized *before* the model ever sees them — a raw Zoho/HTTP exception is logged server-side but the model only gets a clean, generic message, so it can never repeat an internal system name or a raw error blob back to the user. The system prompt separately instructs it to state failures honestly rather than claim an action succeeded.
5. The tool's result is fed back to the model, which composes the final reply — including calling more than one tool for a genuinely compound question ("what's my leave balance and who's my manager?") in a single turn, something the old fixed-intent design couldn't do at all.
6. A hard cap (`MAX_TOOL_ITERATIONS`) forces a final text-only reply if the model tries to loop indefinitely.
7. `observability.py` logs one line per turn: which tools were called, iteration count, latency, status — never the question text, the answer, or any tool result value.
8. The answer streams back to the UI token-by-token (`/chat/stream`, revealed word-by-word regardless of source) or as a single response (`/chat`) - unchanged from earlier phases, since the agent still returns one finished answer per turn, not real token-level streaming.

`ENABLE_INTELLIGENT_ROUTING=false` is still a rollback valve: it bypasses the agent entirely for a plain RAG/general-chat split with no tool access at all, same role this flag has always played.

### HR Portal (Dashboard)

The chat's MCP tools and the dashboard's `/hr/*` REST endpoints (`hr/router.py`) are two doors into the *same* handler functions in `mcp_server/tools.py` — no duplicated business logic. A few design points worth knowing:

- **Chat can now write, not just answer.** Earlier phases kept chat strictly read-only (plus one narrow approve/reject exception) because the old fixed-intent design couldn't reliably extract several free-form fields from text. The real agent (see [How It Works](#answering-a-question-real-agent-tool-calling)) can: apply for leave, cancel a pending request, and submit an attendance regularization, all by understanding a normal sentence ("I need Thursday and Friday off for a family thing" → resolves dates, asks for the leave type if it's not clear, submits). A submitted request is still just **Pending** — it needs the same manager/HR approval as one submitted from the dashboard, chat doesn't skip that step. The dashboard forms (`react-hook-form` + `zod`) remain the other door into the same handler functions, for anyone who'd rather fill in a form. An admin or a direct reporting manager can also approve/reject a specific pending request by naming the employee in chat.
- **The accrual/entitlement policy, along with everything else that used to be in-memory-only, now persists to Postgres** (`backend/db.py`) instead of a local JSON file or pure in-memory dicts — Render's disk is ephemeral by default, so the Phase 7 JSON-file approach didn't actually survive a redeploy. Reads stay synchronous against each store's in-memory cache (hydrated from the database once at startup); only writes are `async` and go through Postgres. See [Known Limitations](#known-limitations--security-notes) for the Render free-tier Postgres caveat.
- **Approvals are admin-role-based OR direct-manager-based.** `Depends(require_approver)` (`auth/dependencies.py`) admits the existing `ADMIN_EMAILS` allowlist *or* anyone the synced directory's `Reporting_To`/`manager_email` field names as someone else's manager — resolved live against the directory cache, never a static role baked into the session. A manager's view and actions (`mcp_server/tools.py`'s `_scope_leave_requests_to_caller`/`_authorize_leave_action`) are narrowed to their own reports at both the list and the per-record level, so a forged request id can't reach outside their team; a global admin is unaffected and still sees/acts on everything.
- **Notifications are computed on read, not pushed** (`hr/notifications.py`) — no background scheduler exists in this app. `GET /hr/notifications` recomputes, on every call: leave-status changes (diffed against a small Postgres-backed last-seen cache), upcoming holidays, upcoming birthdays/work-anniversaries (from the already-synced employee directory), and — for anyone who can approve — a pending-approvals count scoped to what they can act on. The notification bell in the UI polls this endpoint.
- **The employee directory now syncs regardless of `ENABLE_INTERNAL_LOGIN`** (previously it only synced when internal login was on) — the Directory page, HR analytics, and the employee-name lookups on the Approvals/Team-Calendar pages all read from this same cache now, independent of which login method is enabled.
- **Chat action: approve/reject leave.** The agent extracts an `employee_name` (and, if needed, a `leave_type` and/or `date` hint) from the message and `mcp_server/tools.py`'s `_match_pending_requests` matches it against the live pending-requests list this specific caller is allowed to see. For a manager, that list is pre-scoped to their own reports, so naming someone outside their team simply never matches — never a cross-team action. If it can't narrow to exactly one request, the tool returns "ambiguous"/"no_match" and the agent asks for clarification rather than guessing.
- **Every approve/reject/cancel/policy action is audited** (`hr/audit.py`) — from the dashboard or chat, by an admin, a manager, or the employee themselves — recorded with actor, action, target, and a detail blob (including which chat message triggered a chat-driven action, and the actor's role), visible on the Audit Log page.
- **Every write endpoint checks record ownership, not just role.** A path parameter like a leave request's `record_id` is never trusted at face value — cancelling your own leave re-checks it's actually one of your own requests (`_authorize_own_leave_cancellation`), and a manager approving/rejecting re-checks the request belongs to one of their own reports (`_authorize_leave_action`), both re-verified server-side on every call regardless of what the UI would normally show that session.
- **Employee self-service profile editing is intentionally narrow** (`PUT /hr/profile`) — only mobile number and emergency contact. Designation, department, salary, employment status, and reporting manager stay admin/HR-controlled in Zoho directly.
- **Several Zoho People API calls used here are unconfirmed against a live org** — see [Known Limitations](#known-limitations--security-notes). Check `/admin/zoho-health` in the dashboard for the shared connection's current status and the most recent Zoho API error.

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
| `DATABASE_URL` | _(empty, required)_ | Postgres connection string — backs the Token Vault, internal-login accounts, employee directory cache, leave policy, notification state, and audit log (`backend/db.py`). **The app refuses to start without one**, same fail-loudly pattern as `SESSION_SECRET_KEY`. Portable to any Postgres provider, not just Render's. |
| `API_HOST` | `127.0.0.1` | Host the FastAPI server binds to. |
| `API_PORT` | `8000` | Port the FastAPI server binds to (Render injects its own `PORT` at runtime instead). |
| `API_RELOAD` | `true` | Auto-reload on code changes (local dev only). |
| `MAX_UPLOAD_FILES` | `5` | Max files per upload request. |
| `MAX_FILE_SIZE_MB` | `20` | Max size per uploaded file. |
| `ZOHO_CLIENT_ID` / `ZOHO_CLIENT_SECRET` | _(empty)_ | From your app registration at [api-console.zoho.com](https://api-console.zoho.com). **Secret.** |
| `ZOHO_REDIRECT_URI` | `http://localhost:8000/auth/callback` | Must exactly match the redirect URI registered in the API console. |
| `ZOHO_ACCOUNTS_BASE_URL` | `https://accounts.zoho.com` | Your org's Zoho data center (`.in` / `.eu` / `.com.cn` / `.jp`, etc.). |
| `ZOHO_SCOPES` | `AaaServer.profile.READ,ZOHOPEOPLE.leave.READ,ZOHOPEOPLE.employee.READ,ZOHOPEOPLE.forms.READ,ZOHOPEOPLE.leave.CREATE,ZOHOPEOPLE.attendance.CREATE` | OAuth scopes requested at login. The last two (`.CREATE`) back the leave-apply/cancel and attendance-regularization writes — best-effort scope names, double-check them in the Zoho API Console. The admin Self Client (`docs/ZOHO_ADMIN_TOKEN_SETUP.md`) needs the same scopes re-authorized, not just this env var. |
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

## Getting Started: Full Setup Guide

This section assumes **no prior experience** — if you've never run a project like this before, start here and follow every step in order. It takes about 30–45 minutes the first time, almost all of it just creating free accounts. Nothing here needs to be paid.

Before you start, know this: this app talks to four outside services — an AI provider (Groq), a search database (Pinecone), a regular database (Postgres), and a Zoho account (for signing in). That's real setup, not a shortcut you're missing — but every step below tells you exactly where to click and what to copy.

> **Two words you'll see a lot:**
> - **API key** — a long, secret code a service gives you so this app can use it on your behalf, like a password just for this program. Never share it or paste it into a public place.
> - **`.env` file** — a plain text file this app reads on startup, holding all your API keys and settings in one place. It's already excluded from Git (see `.gitignore`) so you won't accidentally publish your secrets.

### Step 1 — Install the tools

Install these three, in order, then restart your terminal so it picks up the new commands:

| Tool | Get it from | What it's for |
|---|---|---|
| **Git** | [git-scm.com](https://git-scm.com/downloads) | Downloads this project's code to your computer |
| **Python 3.11** | [python.org/downloads](https://www.python.org/downloads/) | Runs the backend (the server that does all the thinking) |
| **Node.js 18 or newer (LTS)** | [nodejs.org](https://nodejs.org/) | Runs the frontend (the chat webpage you see) |

**On Windows**, when the Python installer opens, tick **"Add python.exe to PATH"** before clicking Install — this is the single most common setup mistake.

Confirm each one installed correctly by opening a terminal (PowerShell) and running:

```bash
git --version
python --version
node --version
npm --version
```

Each should print a version number. If any command says "not recognized," close and reopen your terminal first; if it still fails, reinstall that tool.

### Step 2 — Download the project

```bash
git clone https://github.com/Jyotiraditya-03/zensark-chatbot.git
cd zensark-chatbot
```

Everything from here on assumes your terminal is sitting inside this `zensark-chatbot` folder.

### Step 3 — Create your free accounts and collect your keys

Open each site below, sign up (all have free tiers), and copy the value into a scratch note — you'll paste all of these into one file in Step 4.

**1. Groq — the AI brain that writes the chat answers**
- Go to [console.groq.com](https://console.groq.com/), sign up, open **API Keys** in the left menu, click **Create API Key**, and copy it immediately (you can't view it again later, only regenerate).

**2. Pinecone — the search database that finds relevant document text**
- Go to [app.pinecone.io](https://app.pinecone.io/), sign up, open **API Keys**, and copy the default key.

**3. Postgres — the regular database that stores logins, leave policy, etc.**
- The app refuses to start without one, so this isn't optional. Easiest path for a first run: a free hosted database from a provider like [neon.com](https://neon.com/) or [supabase.com](https://supabase.com/) — sign up, create a new project, and it will show you a ready-made **connection string** that looks like `postgresql://user:password@host/dbname`. Copy that whole string.
- Already have Docker installed? You can run one instead of signing up for anything: `docker run --name zensark-pg -e POSTGRES_PASSWORD=devpass -p 5432:5432 -d postgres`, then your connection string is `postgresql://postgres:devpass@localhost:5432/postgres`.

**4. Zoho — how you'll sign in to the app itself**
- If you don't already have a Zoho account, create a free one at [zoho.com](https://www.zoho.com/).
- Go to [api-console.zoho.com](https://api-console.zoho.com/), sign in, and click **Add Client** → **Server-based Applications**.
- Fill in: Client Name — anything, e.g. `Zensark Local`; Homepage URL — `http://localhost:8000`; Authorized Redirect URI — `http://localhost:8000/auth/callback` **exactly**, no trailing slash.
- Click **Create**, then copy the **Client ID** and **Client Secret** it shows you.

### Step 4 — Create and fill in your `.env` file

Copy the template:

```bash
copy .env.example .env          # Windows
# cp .env.example .env          # macOS/Linux
```

Open the new `.env` file in any text editor (Notepad, VS Code, whatever you have) and fill in the values you collected above. Everything else in the file can stay at its default — you only need to touch these:

| Set this to | The value |
|---|---|
| `DATABASE_URL` | Your Postgres connection string from Step 3 |
| `USE_GROQ_API` | `true` |
| `GROQ_API_KEY` | Your Groq key from Step 3 |
| `PINECONE_API_KEY` | Your Pinecone key from Step 3 |
| `ZOHO_CLIENT_ID` | Your Zoho Client ID from Step 3 |
| `ZOHO_CLIENT_SECRET` | Your Zoho Client Secret from Step 3 |
| `ADMIN_EMAILS` | The email address of the Zoho account you'll sign in with — this makes *you* the admin, so you can see the upload-documents/HR-admin screens |
| `SESSION_COOKIE_SECURE` | `false` — **required for this to work on your own machine.** This app defaults to a "secure" cookie meant for a real `https://` website; your local site runs on plain `http://`, and browsers silently refuse that cookie, which shows up as being unable to stay logged in. Setting this to `false` is only for local development — never do this on a real deployment. |

Leave every other line in `.env` as it already is — those are working defaults for a first run. (The full reference for every setting, if you're curious, is the [Environment Variables](#environment-variables) table above.)

### Step 5 — Generate your two secret keys

The app also needs two random secret keys of its own (not from any website) — one to sign your login session, one to encrypt stored Zoho tokens. Run these two commands and paste each result into the matching line in `.env`:

```bash
python -c "import secrets; print(secrets.token_urlsafe(32))"
# paste the output after SESSION_SECRET_KEY=

python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
# paste the output after TOKEN_ENCRYPTION_KEY=
```

(These commands need the packages installed in Step 6 first for the second one to work — if it errors right now, come back to it after Step 6.)

### Step 6 — Install and start the backend

Still in the `zensark-chatbot` folder:

```bash
python -m venv .venv
.venv\Scripts\activate          # Windows
# source .venv/bin/activate     # macOS/Linux
pip install -r requirements.txt
uvicorn backend.api:app --reload --port 8000
```

`python -m venv .venv` creates an isolated folder just for this project's Python packages, so they don't clash with anything else on your machine — you'll see `(.venv)` appear at the start of your terminal prompt once it's active, and you need to re-run the `activate` line every time you open a new terminal for this project.

**You'll know it worked** when the terminal settles on a line like `Uvicorn running on http://127.0.0.1:8000`. Leave this terminal open and running — it's your server. Visit `http://localhost:8000/status` in a browser; a page of JSON text (not an error) confirms the backend is alive. Interactive API docs are at `http://localhost:8000/docs`.

### Step 7 — Install and start the frontend

Open a **second, new terminal window** (leave the backend one running) and:

```bash
cd zensark-chatbot/frontend
npm install
npm run dev
```

**You'll know it worked** when the terminal prints a URL, typically `http://localhost:5173`. Leave this terminal open too — it's your website.

### Step 8 — Try it out

1. Open `http://localhost:5173` in your browser.
2. Click sign in, choose Zoho, and log in with the same Zoho account whose email you put in `ADMIN_EMAILS`. You'll be sent to Zoho's own consent screen, then bounced back here, signed in.
3. Because that email is in `ADMIN_EMAILS`, you'll see the admin/upload controls. Upload a small PDF or `.txt` file with some text in it.
4. In the chat box, ask a question about something in that file. The assistant should answer using its content.
5. If you ask something HR-related (e.g. "what's my leave balance") and it says something went wrong — that's expected on a personal Zoho account that isn't a real employee in a company's Zoho People setup; it's a documented limitation (see [Known Limitations & Security Notes](#known-limitations--security-notes)), not something broken in your setup. Document Q&A and general chat work regardless.

That's a fully working local copy: frontend on `:5173`, backend on `:8000`, real AI answers, real search, real login.

### Stopping and restarting later

Press `Ctrl+C` in both terminals to stop. Next time, you don't need to repeat any account setup — just:

```bash
# terminal 1, from the project root
.venv\Scripts\activate
uvicorn backend.api:app --reload --port 8000

# terminal 2
cd frontend
npm run dev
```

### Optional: loading documents from the command line instead of the UI

```bash
python backend/ingest.py --docs-dir data/documents
# add --reset to wipe and rebuild the Pinecone index from scratch
```

### Troubleshooting

| Problem | Likely cause | Fix |
|---|---|---|
| `'python'`/`'git'`/`'node'` is not recognized | The tool isn't on your PATH yet | Close and reopen your terminal; on Windows, reinstall and tick "Add to PATH" |
| `ModuleNotFoundError` when starting the backend | The virtual environment isn't active, or dependencies weren't installed | Run `.venv\Scripts\activate` first, then `pip install -r requirements.txt` again |
| Backend exits immediately, mentioning `SESSION_SECRET_KEY` or `TOKEN_ENCRYPTION_KEY` | One of the two secret keys is blank in `.env` | Redo Step 5 and make sure the value is actually pasted after the `=` with no quotes |
| Backend exits immediately, mentioning `DATABASE_URL` | Postgres connection string is missing, wrong, or the database is unreachable | Re-check the exact string from Step 3; if using hosted Postgres, confirm the project is active |
| Zoho shows "Invalid Redirect URI" when you click sign in | The URI registered in the Zoho API Console doesn't exactly match `ZOHO_REDIRECT_URI` | Both must be exactly `http://localhost:8000/auth/callback` — check for a stray trailing slash or `https` vs `http` |
| Sign-in seems to succeed but you land back on the sign-in page in a loop | `SESSION_COOKIE_SECURE` is still `true` while running on plain `http://` | Set `SESSION_COOKIE_SECURE=false` in `.env` and restart the backend |
| `Port 8000 already in use` (or 5173) | Something else is already running on that port, often a previous run you forgot to stop | Close the other process, or start on a different port (`--port 8001`) — if you change the backend port, also update `ZOHO_REDIRECT_URI` here and in the Zoho console to match |
| Frontend loads, but every action fails / looks like a network error | The backend terminal isn't running anymore | Check terminal 1 is still open and `http://localhost:8000/status` loads |
| Chat answers HR questions with a generic error | Expected for a personal Zoho account with no real Zoho People record — see Step 8.5 above | Not a bug; general chat and document Q&A are unaffected |

Still stuck? The [Environment Variables](#environment-variables) table above documents every setting this app reads, and [Known Limitations & Security Notes](#known-limitations--security-notes) lists the rough edges that are expected, not accidental.

## Running Tests

```bash
pip install -r requirements-dev.txt
pytest
```

157 tests under `backend/tests/`, covering:

- **The agent loop** (`test_chat_orchestrator.py`): the real LLM call is mocked (a fake `bind_tools().ainvoke()`), proving control flow rather than model behavior - a tool call gets executed and its result fed back for a final reply; an employee's session is never even offered admin-only tools while an admin's is; `search_company_documents` populates `sources`/`retrieved_chunks`; hitting the tool-call iteration cap forces a final text-only reply instead of looping forever; a failed turn never gets recorded into conversation memory; `ENABLE_INTELLIGENT_ROUTING=false` bypasses the agent entirely; a hallucinated/malformed tool name (one the agent was never actually offered) is recovered from instead of crashing the turn; a Groq malformed-tool-call error is retried and, if every retry is exhausted, degrades gracefully instead of surfacing raw.
- **Tool authorization and IDOR-prevention** (`test_tools.py`): every write tool's own-erecno resolution, the admin-vs-manager pending-request scoping (`_scope_leave_requests_to_caller`/`_authorize_leave_action`/`_authorize_own_leave_cancellation` - a manager only ever sees or acts on their own reports and an employee only ever their own requests, at both the list and per-record level), lenient date/time parsing (`_parse_date_lenient`/`_parse_time_lenient` - an unpadded year-first date or a 12-hour clock time normalizes correctly instead of silently misparsing), the `apply_leave_via_chat`/`cancel_leave_via_chat`/`regularize_attendance_via_chat` handlers' field validation, and that every tool's `required_role` is set correctly.
- **Integration checks** (`test_auth_gate.py`, `test_hr_router.py`, `test_api_chat.py`): every protected endpoint 401s against the real app without a session (including every `/hr/*` endpoint); the manager-vs-admin dashboard scoping end-to-end via `TestClient`; a regression test that cancelling someone else's leave via the dashboard 403s instead of succeeding; the Zoho connection health endpoint's configured/alive/broken states; and that an uncaught agent error never reaches `/chat`/`/chat/stream` as raw exception text.
- **Phase 6's internal login** (`test_internal_auth.py`, `test_accounts.py`, `test_directory.py`): account claim/verify/password hashing, the employee directory sync (including `direct_reports`/`is_manager`), the admin connection's token caching/refresh, and the `/auth/internal/*` endpoints end-to-end.
- **Phase 7/8's leave policy and database-backed stores** (`test_leave_policy.py`, `test_audit.py`, `test_admin_connection.py`, `test_identity.py`, `test_zoho_people_client.py`): accrual math (monthly/quarterly/yearly), write-through + hydrate for every Postgres-backed store (faked via a shared `conftest.py` fixture so the suite runs without a real database), the audit log, and the last-Zoho-error tracker that powers the connection health endpoint.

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
| `GET` | `/hr/profile` | Own profile (employee ID, name, department, designation, status, join date, location). |
| `PUT` | `/hr/profile` | Update `mobile`, `emergency_contact_name`, and/or `emergency_contact_number` — the only self-service-editable fields. |
| `GET` | `/hr/leave/balance` | Own leave balance, joined with the configured accrual/entitlement policy. |
| `GET` | `/hr/leave/requests` | Own leave application history/status. |
| `POST` | `/hr/leave/apply` | Submit a new leave request (`leave_type`, `from_date`, `to_date`, `day_type`, `reason`). |
| `POST` | `/hr/leave/{record_id}/cancel` | Cancel a pending leave request — 403s if `record_id` isn't one of the caller's own requests. |
| `GET` | `/hr/holidays` | This year's company holiday calendar. |
| `GET` | `/hr/directory` | Org directory (name/email/department/designation/location) — open to any signed-in employee. |
| `GET` | `/hr/attendance` | Own attendance history for the last 30 days. |
| `POST` | `/hr/attendance/regularize` | Submit an attendance-regularization request. |
| `GET` | `/hr/notifications` | Computed-on-read notification feed (leave-status changes, upcoming holidays/birthdays/anniversaries, + a pending-approval count for anyone who can approve). |
| `POST` | `/hr/notifications/{notification_id}/ack` | Dismiss a notification. |
| `GET` | `/hr/admin/leave-requests?status=` | Admin, or a direct reporting manager. Leave requests by status (defaults to `pending`; `all` for everything) — a manager sees only their own reports'. |
| `POST` | `/hr/admin/leave-requests/{record_id}/approve` | Admin, or the request's own reporting manager. Approve a leave request. |
| `POST` | `/hr/admin/leave-requests/{record_id}/reject` | Admin, or the request's own reporting manager. Reject a leave request, with an optional comment. |
| `GET` | `/hr/admin/leave-calendar?from=&to=` | Admin only. Who's on approved leave in a date range (defaults to the next 14 days). |
| `GET` | `/hr/admin/analytics` | Admin only. Headcount by department + org-wide leave summary. |
| `GET` | `/hr/admin/leave-policy` | Admin only. The configured accrual/entitlement policy, with the computed next-accrual projection per leave type. |
| `PUT` | `/hr/admin/leave-policy` | Admin only. Create/update a leave type's policy (`leave_type`, `annual_entitlement`, `accrual_frequency`, `accrual_anchor_day`). |
| `DELETE` | `/hr/admin/leave-policy/{leave_type}` | Admin only. Remove a leave type's policy. |
| `GET` | `/hr/admin/audit-log` | Admin only. Recent admin actions (approve/reject/policy changes, dashboard or chat-driven) — who, what, when. |
| `GET` | `/hr/admin/zoho-connection-health` | Admin only. Whether the shared admin Zoho connection can currently mint an access token, the scopes it's configured to request, and the most recent Zoho API error from either door into Zoho. |

## Roles & Authorization

Every user authenticates via real Zoho OAuth 2.0, or — if `ENABLE_INTERNAL_LOGIN` is on — a chatbot-owned email/password tied to a Zoho-synced directory email (never the employee's real Zoho password; see [How It Works](#how-it-works)). Role is resolved **entirely server-side**, from `ADMIN_EMAILS` (an env-var allowlist of Zoho account emails) — the same `resolve_role()` call regardless of which login path was used:

- **`employee`** (default for anyone who completes login): full chat access — company documents (RAG) and their own Zoho People data (MCP) — plus the HR portal's employee-facing pages (Dashboard, Leave, Calendar, Directory, Attendance). No document-management access, no admin/HR org-wide reports or portal pages.
- **`admin`**: everything an employee can do, plus uploading/resetting the knowledge base, the `/mcp/debug/*` diagnostics, admin/HR-only chat questions (org leave summary, team roster, pending approvals, org leave calendar, HR analytics), the HR portal's Approvals/Analytics/Policy Settings pages, and triggering a directory resync.

Separately from that static `role` string, **"approver" is a dynamic check** (`auth/dependencies.py`'s `is_approver`) rather than a third role tier: true for an `admin`, or for *any* `employee` the synced directory currently lists as someone else's `Reporting_To` — re-derived from the live directory cache on every request, not baked into the session at login. An approver can list, approve, and reject leave requests (dashboard or chat) — but a non-admin approver's view and actions are always narrowed to their own direct reports (`mcp_server/tools.py`'s `_scope_leave_requests_to_caller`/`_authorize_leave_action`), enforced server-side even if a request id for someone else's report is guessed or forged. Nothing else an admin can do (analytics, policy, audit log, directory resync) opens up to a non-admin approver.

Admin/HR-only tools are gated twice: `chat_orchestrator.py` never even offers a tool the session isn't authorized for to the agent's model, and `mcp_server/server.py`'s `call_tool` re-checks `required_role` at execution time regardless (defense in depth against a forged/unexpected tool call) — either way the underlying Zoho call never runs for an unauthorized session.

See [Known Limitations](#known-limitations--security-notes) for real, currently-open gaps in this model.

## Deployment

This project deploys to **Render** (Docker-based web service). The `render.yaml` Blueprint is the recommended path — it provisions everything in one pass instead of clicking through service creation manually:

1. Push this repo to GitHub (already done — `https://github.com/Jyotiraditya-03/zensark-chatbot`) and connect that GitHub account to your Render account if you haven't already (Render → Account Settings → GitHub).
2. Render dashboard → **New** → **Blueprint** → select the `zensark-chatbot` repo. Render reads `render.yaml` at the repo root and shows you what it's about to create: a `zensark-mcp` web service (the same multi-stage `Dockerfile` used for local Docker builds — Node stage builds the frontend, Python stage serves both from one container) and a `zensark-db` free Postgres instance, with `DATABASE_URL` wired between them automatically.
3. Click **Apply**. Render builds the image and provisions the database — first build takes a few minutes (installing `torch`/`sentence-transformers` isn't instant).
4. Once the service exists, open its **Environment** tab and fill in the `sync: false` secrets `render.yaml` declared but deliberately left blank (Blueprints never auto-fill secrets): `SESSION_SECRET_KEY`, `TOKEN_ENCRYPTION_KEY`, `GROQ_API_KEY`, `PINECONE_API_KEY`, `ZOHO_CLIENT_ID`/`ZOHO_CLIENT_SECRET`, `ADMIN_EMAILS`, `ZOHO_ADMIN_REFRESH_TOKEN`, `ZOHO_ADMIN_CLIENT_ID`/`ZOHO_ADMIN_CLIENT_SECRET` — see the Environment Variables table above for what each one is and how to generate the two secret keys. Copy them from your local `.env`; don't regenerate `SESSION_SECRET_KEY`/`TOKEN_ENCRYPTION_KEY` fresh unless you're fine invalidating every existing session/stored token.
5. Render assigns a public URL (`https://zensark-mcp-xxxx.onrender.com` or your own custom domain). Set `FRONTEND_URL` and `ZOHO_REDIRECT_URI` to that exact URL (`ZOHO_REDIRECT_URI` = `<that URL>/auth/callback`) — these can't be known in advance, which is why they're also `sync: false`. Save, which triggers a redeploy with the new values live.
6. In Zoho's API Console, update the registered redirect URI for this app to match that same production URL — Zoho rejects an OAuth callback to any URI that isn't exactly what's registered.
7. Visit the deployed URL and confirm login works end-to-end (`/status` for a bare health check first, if login isn't ready yet).

Render's free Postgres tier expires after 30 days (goes read-only, then is deleted) unless upgraded to a paid plan — fine for trying this out, not for anything meant to keep running unattended; see [Known Limitations](#known-limitations--security-notes).

Previously deployed to Hugging Face Spaces; moved off after Hugging Face restricted free-tier hosting to Gradio/Streamlit SDKs, making Docker Spaces (which this app needs) a paid-only feature.

## Known Limitations & Security Notes

- **No check that a logging-in account actually belongs to Zensark.** Any Zoho account that completes the OAuth consent screen gets the `employee` role and full chat access (including RAG over company documents) — `resolve_role()` only decides *admin vs. employee*, not *is this person allowed here at all*. In practice, MCP tool calls fail for accounts that aren't actually provisioned in Zensark's Zoho People org (Zoho's own API returns errors for those), but that's an incidental side effect, not an enforced check — and it does nothing to restrict RAG/general chat access. A real fix would check the account's email domain (or an explicit allowlist) at `/auth/callback`, before a session is ever issued.
- **Sessions themselves are still stateless JWTs** (no server-side session store, nothing to persist) — signing out and back in after a restart is a non-issue for sessions specifically. The Token Vault, internal-login accounts, the employee directory cache, the leave policy, and notification state are now Postgres-backed (Phase 8) instead of in-memory/JSON-file, precisely so a restart/redeploy doesn't lose them anymore.
- **Conversation memory is still in-memory**, keyed per `(zuid, session_id)` — not persisted, and not shared if you ever scale to multiple backend instances. This one was deliberately left out of the Phase 8 migration (chat history isn't considered durable state worth a database round-trip on every message).
- **Render's free Postgres tier expires after 30 days** (goes read-only, then is deleted) unless upgraded to a paid plan. Fine for trying this out; not for anything meant to keep running unattended — the app itself doesn't warn you as this approaches, Render's own dashboard does.
- **Bulk approve/reject in the Approvals page is N individual API calls, not an atomic batch.** Each selected request is approved/rejected independently (`Promise.allSettled`); a partial failure (some succeed, some don't) is surfaced via toast, not rolled back. Fine for this app's scale and stakes, just not transactional.
- **The chat approve/reject action's name-matching is best-effort, not exact.** `approve_leave`/`reject_leave` match on a token from the employee's name appearing in the message, narrowed further by leave type and then by date if given — two pending requests that still share all three (same name match, same leave type, same date) correctly come back as "ambiguous" rather than silently picking one, but this means chat can't resolve every case the dashboard's explicit buttons always can. Use the dashboard when in doubt.
- **Approve/reject leave and attendance regularization are still best-effort, unconfirmed Zoho endpoints.** `apply_leave`, `cancel_leave_request`, `get_holidays`, and `get_leave_types` were re-verified against Zoho's own published API docs after their original guessed endpoints all 404'd against a real org (they were wrong the same way, guessing a dedicated action name that didn't exist) - see `zoho_people_client.py`'s module docstring and each function's own docstring for exactly what was confirmed. `approve_leave_request`/`reject_leave_request` and `submit_attendance_regularization` are still guesses (real search effort didn't turn up documented endpoints for them) - smoke-test these specifically before relying on them, and check `GET /mcp/debug/forms` / `/mcp/debug/form-fields` first if a call 404s.
- **Every Zoho write needs the admin Self Client re-authorized with write scopes, confirmed live.** The first real attempt to apply for leave failed with Zoho error `7218 "Invalid OAuth Scope"` - the admin connection's refresh token (which `mcp_server/identity.py` uses for every tool call, not the caller's own identity) predated the `.leave.CREATE`/`.attendance.CREATE`/`.forms.UPDATE` scopes being added. Critically, editing `ZOHO_SCOPES` in `.env` does **not** fix this - a Zoho refresh token's granted scopes are fixed at issuance and can't be widened by a later refresh call; only generating a brand-new refresh token does. This is the one thing in this list that genuinely can't be fixed from inside this codebase - it needs your own action in the Zoho API Console. See the **Troubleshooting** section added to `docs/ZOHO_ADMIN_TOKEN_SETUP.md` for the exact steps, and check `/admin/zoho-health` in the dashboard afterward to confirm the connection is alive and see the most recent Zoho API error if a write still fails. Until that's done, every write tool (apply/cancel leave, approve/reject, regularize attendance, update profile) will fail the same way - reads are unaffected.
- **Groq's Llama tool-calling occasionally malforms its own function-call tag** (a stochastic sampling slip Groq's own docs acknowledge, not specific to this app) - `chat_orchestrator.py`'s `_ainvoke_with_tool_call_retry` catches exactly that failure shape (`groq.BadRequestError` with code `tool_use_failed`) and retries up to 3 attempts with temperature nudged toward 0, matching Groq's own documented mitigation. Any other error (context length, a real schema problem) is never retried and surfaces immediately. If all 3 attempts still fail, the turn degrades gracefully to a plain "could you rephrase that" reply instead of a raw error reaching the user. Separately, because Groq's tool-calling is prompt-based text parsing rather than grammar-constrained decoding, the model isn't strictly guaranteed to only ever name a tool it was actually offered — a hallucinated/malformed tool name is caught and fed back to the agent as an ordinary tool failure (`"That action isn't available right now."`) instead of crashing the turn, so the conversation can still recover.
- **Employee data now reaches Groq's API, by deliberate choice.** The agent (Phase 10) composes replies directly from tool results — leave balances, names, dates, and anything else a tool returns are sent to Groq as part of the conversation, reversing the earlier phases' explicit "the LLM never sees raw employee data" guarantee (fixed templates rendered results instead). This tradeoff was made explicitly for real natural-language understanding, not by accident - if that data-handling profile isn't acceptable for your org/compliance requirements, `ENABLE_INTELLIGENT_ROUTING=false` reverts to the old plain RAG/general-chat split with no tool access and no employee data ever reaching the LLM, at the cost of losing HR chat capability entirely.
- **No way yet for an admin/manager to apply for leave or attendance regularization *on behalf of* another employee via chat.** `apply_leave_via_chat`/`regularize_attendance_via_chat` are self-service only (IDOR-prevention: they always resolve the caller's own erecno, never an employee name the agent might extract) - asking "book leave for `<someone else>`" will attempt to book it for the *caller's own* account instead, which is surprising if not obviously wrong. The system prompt doesn't currently warn the model away from attempting this either. A real fix would need a deliberate new admin-only tool with its own authorization scoping (mirroring `approve_leave_via_chat`'s own-team restriction for a manager), not just reusing the self-service one.
- **A manager is only ever whoever Zoho's `Reporting_To` field says right now.** There's no separate approval-delegation feature (a manager going on leave themselves can't hand off their queue to someone else) and no multi-level chain (a skip-level manager can't approve if the direct one is unavailable) — only `ADMIN_EMAILS` accounts can act as that kind of org-wide fallback today.
- **Zoho People's own native approval workflow (if the org has one configured) isn't something this app's writes participate in as distinct identities.** Every Zoho API call this app makes — whether triggered by an admin, a manager, or an employee applying — goes through one shared admin/service connection (`auth/admin_connection.py`), never an individual's own Zoho login (a regular per-employee token gets rejected by Zoho People's Forms API even for self-scoped calls — see `mcp_server/identity.py`'s docstring). So while applying for leave does go through Zoho's real `applyLeave` action ([zoho_people_client.py](backend/mcp_server/zoho_people_client.py)), and Zoho may separately email/notify a manager per its own org configuration, this app's own approve/reject authorization (who's allowed to click approve) is enforced entirely in this codebase against the synced directory — not by Zoho recognizing the specific human behind the request.
- **The accrual/entitlement policy is admin-configured, not Zoho data** — an admin has to configure each leave type's annual entitlement and accrual schedule once via the Policy Settings page; it isn't inferred from anything in Zoho People. A leave type with no configured policy still shows its live Zoho balance, just without the entitlement/accrual projection. (Now Postgres-backed as of Phase 8, not a JSON file — see above.)
- **Notifications are computed on read, not pushed.** No email/Slack delivery exists; the only surface is the in-app notification bell, polled by the frontend. The read/acknowledge state is now Postgres-backed (Phase 8), so it survives a restart, but there's still no push mechanism — a user only sees a new notification the next time the bell polls.
- **Low-confidence-retrieval handling isn't implemented.** The router doesn't currently look at Pinecone similarity scores to decide when a RAG match is too weak to trust; `retriever.py` would need to surface scores first. Flagged as a fast-follow.
- **No rate limiting or per-user quotas** on `/chat` or `/upload-documents` — anyone with a valid session can consume your Groq/Pinecone/Zoho quota.
- **Legacy `.doc` (pre-2007 binary Word format) is not supported** — only `.docx`.
- **`/ingest` is a legacy endpoint**, kept for backward compatibility; new integrations should use `/upload-documents`.
- The Zoho People leave-balance report endpoint does **not** self-scope for Admin-role callers by default (confirmed empirically against a real org) — `get_leave_balance` works around this with an explicit `employee=[erecno]` filter. See the comment in `mcp_server/zoho_people_client.py` for the full story.
- **The admin Zoho connection is a single high-value credential.** If `ENABLE_INTERNAL_LOGIN` is on, every internal-login session's MCP calls go through one shared, encrypted, org-wide admin token (`auth/admin_connection.py`) rather than a personal one — compromising it means broader exposure than compromising any one employee's own token. Treat `ZOHO_ADMIN_REFRESH_TOKEN` with the same care as `TOKEN_ENCRYPTION_KEY`/`SESSION_SECRET_KEY`, and see `docs/ZOHO_ADMIN_TOKEN_SETUP.md` for how to rotate it. Note this token also needs re-authorizing with the write scopes (`ZOHOPEOPLE.leave.CREATE`/`.attendance.CREATE`) added for Phase 7/8's write features.
- **The employee directory can be briefly stale.** It re-syncs on `DIRECTORY_SYNC_INTERVAL_MINUTES` (default hourly), not on every request — a very recent hire/departure in Zoho People may not be reflected in internal-login claim eligibility or admin/HR org reports until the next sync (or `POST /auth/internal/sync-directory`).
