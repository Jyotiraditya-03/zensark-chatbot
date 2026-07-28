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
8. [Local Development](#local-development)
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
- **A Zoho People MCP server** — tools (`get_leave_balance`, `get_employee_profile`, `get_reporting_manager`, `get_holiday_calendar`, `get_my_leave_requests`, `get_my_attendance`) that return only the signed-in employee's own data, plus admin/HR-only org-wide tools (`get_org_leave_summary`, `list_team_roster`, `list_pending_leave_requests`, `get_org_leave_calendar`, `get_hr_analytics_summary`). Identity is always resolved server-side from the session — never from anything the client sends.
- **Intelligent request routing** — a hybrid rule-based + LLM classifier decides, per question, whether it belongs to company documents, the employee's own Zoho data, an admin/HR-only report, or general chit-chat, and sends it to exactly one of those automatically.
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
- **Zoho People MCP tools**: leave balance, employee profile, reporting manager — each self-scoped to the caller only; plus admin/HR-only org leave summary and team roster tools, role-gated by the intent registry before dispatch ever runs.
- **Optional internal login**: chatbot-owned email/password accounts (never the employee's real Zoho password), claimed once against a Zoho-synced employee directory, backed by a single encrypted org-wide admin Zoho connection.
- **Intelligent routing**: rule layer resolves common phrasings for free (zero LLM calls); a constrained, temperature-0 LLM classification call handles the long tail; anything it can't confidently classify is never guessed — the user is asked to clarify or split a compound question instead.
- **Streaming responses**: `/chat/stream` reveals the answer as Server-Sent Events for a real-time typing effect, regardless of which engine produced it.
- **Templated MCP answers**: employee data is rendered into a sentence by a fixed template, not a second LLM call — faster, and the LLM never touches raw employee data.
- **Graceful "not found" handling**: if nothing relevant is in the knowledge base, the assistant responds warmly and points the user to `info@zensark.com`.
- **Structured routing logs**: intent, destination, classification method, and per-stage latency logged per request — never the question text, the answer, or any employee data.
- **Admin controls**: real, backend-enforced (upload documents, reset the knowledge base) — not a client-side gate.
- **HR dashboard**: a persistent nav rail alongside chat leading to Dashboard, Leave, Calendar, Directory, and Attendance pages (plus Approvals, Analytics, and Policy Settings for admins) — all backed by typed REST endpoints under `/hr/*`, not just chat Q&A.
- **Leave application workflow**: employees apply for and cancel leave requests from the Leave page; HR/admins get a real approval queue (approve/reject with an optional comment).
- **Configurable accrual/entitlement policy**: admins set each leave type's annual entitlement and accrual frequency (monthly/quarterly/yearly) in the Policy Settings page — this is what powers "how many sick leaves do I get" and "how long until my next EL" everywhere (chat and dashboard alike), since Zoho's own balance report doesn't expose entitlement/accrual data directly.
- **Computed notification feed**: no push infrastructure — `GET /hr/notifications` computes leave-status changes, upcoming holidays, and upcoming birthdays/work-anniversaries fresh on every call, polled by the UI's notification bell.
- **HR analytics**: headcount by department and leave-days-booked-by-type, charted for admins, exportable to CSV.
- **Admin chat write action**: unlike every other chat intent (read-only), an admin can approve/reject a specific pending leave request by name in natural language ("approve Ada's leave request") — resolved by matching the pending-requests list, never guessed if ambiguous. Audit-logged the same as the dashboard's buttons.
- **Admin audit log**: every approve/reject/policy change — from the dashboard or from chat — is recorded with who, what, and when, visible on its own page.
- **Bulk actions & CSV export**: select multiple pending leave requests to approve/reject at once; export analytics and the directory to CSV.
- **Command palette**: `Ctrl`/`Cmd`+`K` from anywhere in the app to jump to any page or common action.
- **Employee self-service profile**: employees can update their own mobile number and emergency contact directly (writes to Zoho People); everything else on the profile (designation, department, salary, manager, status) stays admin/HR-controlled.
- **Real persistence via Postgres**: no ORM, idempotent schema bootstrap at startup (`backend/db.py`) — see [How It Works](#hr-portal-dashboard) for the cache-aside design (reads stay in-memory-fast; writes go through the database).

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
│   ├── mcp_server/                # Phase 3/7/8: Zoho People MCP-shaped tool server
│   │   ├── zoho_people_client.py    # Zoho People API wrapper (leave/forms/profile/org-wide +
│   │   │                            #   holidays/attendance/apply-approve-reject/profile-update writes)
│   │   ├── identity.py              # Resolves a valid Zoho access token for the session (per-user
│   │   │                            #   token, or the shared admin connection for internal-login)
│   │   ├── tools.py                  # ToolSpec registry (own-data + admin/HR-only org tools +
│   │   │                            #   Phase 8's admin approve/reject-via-chat handlers)
│   │   ├── server.py                 # call_tool(tool_name, user) dispatcher
│   │   └── router.py                 # /mcp/tools/{tool_name}, admin-only /mcp/debug/*
│   ├── router/                    # Phase 4/5/7/8: intelligent request routing
│   │   ├── intents.py                # Intent enum + the intent -> destination registry
│   │   ├── intent_classifier.py       # Rule layer + constrained LLM fallback
│   │   ├── routing_engine.py          # Pure intent -> destination lookup
│   │   ├── dispatcher.py              # Calls RAG or MCP, catches failures; sets the ContextVar
│   │   │                            #   admin chat-actions read (see mcp_server/tools.py)
│   │   ├── response_formatter.py      # Structured results -> user-facing sentences
│   │   ├── observability.py           # One structured log line per routed request
│   │   └── chat_orchestrator.py       # The one function api.py calls for chat
│   ├── hr/                        # Phase 7/8: the HR dashboard's REST API
│   │   ├── router.py                 # /hr/* endpoints - reuses mcp_server/tools.py handlers directly,
│   │   │                            #   no parallel business logic
│   │   ├── leave_policy.py            # Postgres-backed accrual/entitlement policy + projection math
│   │   ├── notifications.py           # Computed-on-read notification feed (no background scheduler)
│   │   └── audit.py                   # Admin action audit trail (dashboard AND chat-driven actions)
│   ├── tests/                     # pytest suite (163 tests): router package, auth gate, internal login, hr/*
│   └── __init__.py
├── frontend/
│   ├── src/
│   │   ├── App.tsx                # Router root (wouter), providers, admin-route guard, mounts CommandPalette
│   │   ├── main.tsx                # React entry point
│   │   ├── pages/ChatPage.tsx      # Main chat screen, gates on auth state (SignInGate)
│   │   ├── pages/{Dashboard,Leave,Calendar,Directory,Attendance,Profile}Page.tsx
│   │   │                          # Employee-facing HR portal pages
│   │   ├── pages/{Approvals,Analytics,PolicySettings,AuditLog}Page.tsx
│   │   │                          # Admin-only HR portal pages (route-guarded in App.tsx)
│   │   ├── pages/not-found.tsx     # 404 page
│   │   ├── components/             # ChatMessage, Sidebar, UserSidebar, AppShell (HR portal nav
│   │   │                           #   rail + auth gate), NotificationBell, CommandPalette (Ctrl/Cmd+K),
│   │   │                           #   ui/ (shadcn components, incl. command.tsx, checkbox.tsx)
│   │   ├── hooks/                  # use-auth, use-chat, use-session, use-system, use-api-config,
│   │   │                           #   use-toast, use-mobile, use-leave, use-holidays, use-directory,
│   │   │                           #   use-attendance, use-notifications, use-admin-hr, use-leave-policy,
│   │   │                           #   use-profile, use-audit-log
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

### Answering a question (the routing layer)

1. `POST /chat` or `/chat/stream` receives a question + session ID, already authenticated.
2. `chat_orchestrator.py` classifies the question: a rule layer resolves common phrasings for free — greetings, "how many leaves do I have," "what is the *X* policy," etc. Anything it can't confidently match falls back to a single constrained, temperature-0 LLM classification call, restricted to a fixed set of intent names.
3. A compound question (asking for two different things) or an unrecognized one is caught here — the user is asked to rephrase or split it, never silently guessed or defaulted to RAG.
4. `routing_engine.py` resolves the classified intent to exactly one destination through a registry: general chat, RAG, or a specific MCP tool. Some tools (the admin/HR-only org reports) carry a `required_role` — `dispatcher.py` checks the caller's role against it *before* the tool ever runs, so a non-admin session never even reaches `mcp_server`.
5. `dispatcher.py` calls that destination — `rag_chain.py` (Pinecone retrieval + Groq generation) or `mcp_server/server.py` (resolves the caller's own Zoho access token — from the Token Vault for a Zoho-OAuth session, or the shared admin connection for an internal-login session — and calls the tool; no employee identifier ever passed in, identity comes only from the session).
6. MCP results are rendered into a sentence by a fixed template (`response_formatter.py`), not a second LLM call.
7. `observability.py` logs one line per request: intent, destination, classification method, per-stage latency, status — never the question text, the answer, or any employee data.
8. The answer streams back to the UI token-by-token (`/chat/stream`, revealed word-by-word regardless of source) or as a single response (`/chat`).

### HR Portal (Dashboard)

The chat's MCP tools and the dashboard's `/hr/*` REST endpoints (`hr/router.py`) are two doors into the *same* handler functions in `mcp_server/tools.py` — no duplicated business logic. A few design points worth knowing:

- **Chat is read-only for employees; admins get one narrow write action.** `dispatcher.py` normally only ever calls a tool with zero arguments (see [How It Works](#answering-a-question-the-routing-layer) above) — multi-field writes (apply leave, submit a regularization) don't fit that shape, so they're dashboard forms posting to typed `/hr/*` endpoints instead, validated with `react-hook-form` + `zod`. The one exception: an admin can say "approve Ada's leave request" or "reject the leave request for..." in chat, and it resolves and acts on the matching pending request — see the [admin chat action](#admin-chat-action-approvereject-leave) note below. Chat can still *answer* leave/attendance questions (balance, accrual, "is my leave approved") for everyone — it just doesn't let employees *submit* things.
- **The accrual/entitlement policy, along with everything else that used to be in-memory-only, now persists to Postgres** (`backend/db.py`) instead of a local JSON file or pure in-memory dicts — Render's disk is ephemeral by default, so the Phase 7 JSON-file approach didn't actually survive a redeploy. Reads stay synchronous against each store's in-memory cache (hydrated from the database once at startup); only writes are `async` and go through Postgres. See [Known Limitations](#known-limitations--security-notes) for the Render free-tier Postgres caveat.
- **Approvals are admin-role-based**, reusing the existing `ADMIN_EMAILS` allowlist (`Depends(require_admin)`) — not a per-reporting-manager workflow. A manager-scoped approval queue would need a third role tier and matching against `Reporting_To`, which is a bigger change than what's built today.
- **Notifications are computed on read, not pushed** (`hr/notifications.py`) — no background scheduler exists in this app. `GET /hr/notifications` recomputes, on every call: leave-status changes (diffed against a small Postgres-backed last-seen cache), upcoming holidays, upcoming birthdays/work-anniversaries (from the already-synced employee directory), and — for admins — a pending-approvals count. The notification bell in the UI polls this endpoint.
- **The employee directory now syncs regardless of `ENABLE_INTERNAL_LOGIN`** (previously it only synced when internal login was on) — the Directory page, HR analytics, and the employee-name lookups on the Approvals/Team-Calendar pages all read from this same cache now, independent of which login method is enabled.
- **Admin chat action: approve/reject leave.** Unlike every other chat intent, `admin_approve_leave`/`admin_reject_leave` resolve *which* pending request the message means by matching an employee-name token from the message against the live pending-requests list (`mcp_server/tools.py`'s `_match_pending_requests` — narrowed further by leave type or a record id if one name matches multiple requests), entirely rule-based, no extra LLM call. If it can't narrow to exactly one request, it asks for clarification rather than guessing. This is a deliberately narrow exception to "chat never takes arguments" — tractable here because the only thing being extracted is *which* request, not several free-form fields like a new leave application would need.
- **Every admin action is audited** (`hr/audit.py`) — approve/reject (from the dashboard or chat) and leave-policy changes are recorded with actor, action, target, and a detail blob (including which chat message triggered a chat-driven action), visible on the Audit Log page.
- **Employee self-service profile editing is intentionally narrow** (`PUT /hr/profile`) — only mobile number and emergency contact. Designation, department, salary, employment status, and reporting manager stay admin/HR-controlled in Zoho directly.
- **Several Zoho People API calls used here are unconfirmed against a live org** — see [Known Limitations](#known-limitations--security-notes).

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
# also set DATABASE_URL to a real Postgres instance - the app won't start
# without one (Phase 8). Any local Postgres works, e.g. via Docker:
#   docker run --name zensark-pg -e POSTGRES_PASSWORD=devpass -p 5432:5432 -d postgres
#   DATABASE_URL=postgresql://postgres:devpass@localhost:5432/postgres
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

163 tests under `backend/tests/`: the rule-based classifier (table-driven, every example phrasing, including the admin/HR org-report, Phase 7, and Phase 8 admin-chat-action intents), the LLM fallback (mocked — malformed output, out-of-enum output, and call failures all resolve safely to `Unknown`), routing registry resolution, response formatting (including that no internal system name ever leaks into a user-facing string), the dispatcher (including that MCP is only ever called with a tool name and the server-side user object, never anything derived from the question, and that `required_role` denies a non-matching role *before* the tool is ever invoked), the orchestrator's compound/unknown short-circuits and rollback flag, an integration check that every protected endpoint 401s against the real app without a session (including every `/hr/*` endpoint), Phase 6's internal login (account claim/verify/password hashing, the employee directory sync, the admin connection's token caching/refresh, and the `/auth/internal/*` endpoints end-to-end via `TestClient`), Phase 7's leave-policy accrual math (monthly/quarterly/yearly) and tool handlers (accrual projection attachment, holiday calendar, my-leave-requests, my-attendance, pending approvals, org leave calendar, HR analytics), and Phase 8's database-backed stores (write-through + hydrate, all faked via a shared `conftest.py` fixture so the suite runs without a real Postgres), the admin chat approve/reject-leave entity resolution (`_match_pending_requests` — by name, narrowed by leave type, never guessing when still ambiguous), the audit log, and the profile-update endpoint.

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
| `POST` | `/hr/leave/{record_id}/cancel` | Cancel a pending leave request. |
| `GET` | `/hr/holidays` | This year's company holiday calendar. |
| `GET` | `/hr/directory` | Org directory (name/email/department/designation/location) — open to any signed-in employee. |
| `GET` | `/hr/attendance` | Own attendance history for the last 30 days. |
| `POST` | `/hr/attendance/regularize` | Submit an attendance-regularization request. |
| `GET` | `/hr/notifications` | Computed-on-read notification feed (leave-status changes, upcoming holidays/birthdays/anniversaries, + pending-approval count for admins). |
| `POST` | `/hr/notifications/{notification_id}/ack` | Dismiss a notification. |
| `GET` | `/hr/admin/leave-requests?status=` | Admin only. Leave requests by status (defaults to `pending`; `all` for everything). |
| `POST` | `/hr/admin/leave-requests/{record_id}/approve` | Admin only. Approve a leave request. |
| `POST` | `/hr/admin/leave-requests/{record_id}/reject` | Admin only. Reject a leave request, with an optional comment. |
| `GET` | `/hr/admin/leave-calendar?from=&to=` | Admin only. Who's on approved leave in a date range (defaults to the next 14 days). |
| `GET` | `/hr/admin/analytics` | Admin only. Headcount by department + org-wide leave summary. |
| `GET` | `/hr/admin/leave-policy` | Admin only. The configured accrual/entitlement policy, with the computed next-accrual projection per leave type. |
| `PUT` | `/hr/admin/leave-policy` | Admin only. Create/update a leave type's policy (`leave_type`, `annual_entitlement`, `accrual_frequency`, `accrual_anchor_day`). |
| `DELETE` | `/hr/admin/leave-policy/{leave_type}` | Admin only. Remove a leave type's policy. |
| `GET` | `/hr/admin/audit-log` | Admin only. Recent admin actions (approve/reject/policy changes, dashboard or chat-driven) — who, what, when. |

## Roles & Authorization

Every user authenticates via real Zoho OAuth 2.0, or — if `ENABLE_INTERNAL_LOGIN` is on — a chatbot-owned email/password tied to a Zoho-synced directory email (never the employee's real Zoho password; see [How It Works](#how-it-works)). Role is resolved **entirely server-side**, from `ADMIN_EMAILS` (an env-var allowlist of Zoho account emails) — the same `resolve_role()` call regardless of which login path was used:

- **`employee`** (default for anyone who completes login): full chat access — company documents (RAG) and their own Zoho People data (MCP) — plus the HR portal's employee-facing pages (Dashboard, Leave, Calendar, Directory, Attendance). No document-management access, no admin/HR org-wide reports or portal pages.
- **`admin`**: everything an employee can do, plus uploading/resetting the knowledge base, the `/mcp/debug/*` diagnostics, admin/HR-only chat questions (org leave summary, team roster, pending approvals, org leave calendar, HR analytics), the HR portal's Approvals/Analytics/Policy Settings pages, and triggering a directory resync.

Admin/HR-only intents are gated at the routing layer (`RouteTarget.required_role`, checked in `dispatcher.py`) — a non-admin session gets a plain "not available to your account" reply, and the underlying MCP tool is never invoked at all.

See [Known Limitations](#known-limitations--security-notes) for real, currently-open gaps in this model.

## Deployment

This project deploys to **Render** (Docker-based web service), two ways:

**One-step, via the Blueprint** (`render.yaml`, Phase 8): in the Render dashboard, "New" → "Blueprint", point it at this repo. It provisions the web service (same `Dockerfile` as below) *and* a Postgres database, wiring `DATABASE_URL` between them automatically. Secrets (`SESSION_SECRET_KEY`, `TOKEN_ENCRYPTION_KEY`, Groq/Pinecone/Zoho credentials, etc.) are deliberately **not** filled in by the Blueprint — set each one once in the dashboard afterward (see the comments in `render.yaml` and the Environment Variables table above). Render's free Postgres tier expires after 30 days unless upgraded — see [Known Limitations](#known-limitations--security-notes).

**Manual, via the existing `render` remote**:
1. `git push render main` — pushes to a dedicated remote (separate from `origin`/GitHub).
2. Render auto-builds the same multi-stage `Dockerfile` used for local Docker builds (Node stage builds the frontend, Python stage installs backend dependencies and serves both from one container) and redeploys.
3. Environment variables/secrets (including `DATABASE_URL`, pointed at a Postgres instance provisioned separately) are set directly in the Render dashboard — never committed anywhere.

Previously deployed to Hugging Face Spaces; moved off after Hugging Face restricted free-tier hosting to Gradio/Streamlit SDKs, making Docker Spaces (which this app needs) a paid-only feature.

## Known Limitations & Security Notes

- **No check that a logging-in account actually belongs to Zensark.** Any Zoho account that completes the OAuth consent screen gets the `employee` role and full chat access (including RAG over company documents) — `resolve_role()` only decides *admin vs. employee*, not *is this person allowed here at all*. In practice, MCP tool calls fail for accounts that aren't actually provisioned in Zensark's Zoho People org (Zoho's own API returns errors for those), but that's an incidental side effect, not an enforced check — and it does nothing to restrict RAG/general chat access. A real fix would check the account's email domain (or an explicit allowlist) at `/auth/callback`, before a session is ever issued.
- **Sessions themselves are still stateless JWTs** (no server-side session store, nothing to persist) — signing out and back in after a restart is a non-issue for sessions specifically. The Token Vault, internal-login accounts, the employee directory cache, the leave policy, and notification state are now Postgres-backed (Phase 8) instead of in-memory/JSON-file, precisely so a restart/redeploy doesn't lose them anymore.
- **Conversation memory is still in-memory**, keyed per `(zuid, session_id)` — not persisted, and not shared if you ever scale to multiple backend instances. This one was deliberately left out of the Phase 8 migration (chat history isn't considered durable state worth a database round-trip on every message).
- **Render's free Postgres tier expires after 30 days** (goes read-only, then is deleted) unless upgraded to a paid plan. Fine for trying this out; not for anything meant to keep running unattended — the app itself doesn't warn you as this approaches, Render's own dashboard does.
- **Bulk approve/reject in the Approvals page is N individual API calls, not an atomic batch.** Each selected request is approved/rejected independently (`Promise.allSettled`); a partial failure (some succeed, some don't) is surfaced via toast, not rolled back. Fine for this app's scale and stakes, just not transactional.
- **The admin chat action's name-matching is best-effort, not exact.** `admin_approve_leave`/`admin_reject_leave` match on a token from the employee's name appearing in the message — two pending requests from employees who happen to share a first name, with no other distinguishing detail in the message, would correctly come back as "ambiguous" rather than silently picking one, but this means chat can't resolve some cases the dashboard's explicit buttons always can. Use the dashboard when in doubt.
- **Several Phase 7/8 Zoho People API calls are unconfirmed against a live org.** Every function in `zoho_people_client.py` predating Phase 7 was empirically verified against a real org first (see the module docstring). The leave-apply/cancel/approve/reject, holiday-calendar, attendance-regularization, and (Phase 8) profile-update functions are built against Zoho's documented API shape and the same defensive response-parsing pattern, but haven't had that same empirical pass — smoke-test them against a real employee before relying on them in production, and check `GET /mcp/debug/forms` / `/mcp/debug/form-fields` (already in this app) first if a call 404s or comes back with an unexpected shape. Reads built on the already-proven Forms API (own/pending leave requests, attendance history) carry much less of this risk than the writes.
- **Leave approvals (dashboard and chat alike) are admin-role-based, not manager-based.** Any account in `ADMIN_EMAILS` can approve/reject any employee's leave request — there's no reporting-manager-scoped approval queue. Building one would need a third role tier and matching against the `Reporting_To` field.
- **The accrual/entitlement policy is admin-configured, not Zoho data** — an admin has to configure each leave type's annual entitlement and accrual schedule once via the Policy Settings page; it isn't inferred from anything in Zoho People. A leave type with no configured policy still shows its live Zoho balance, just without the entitlement/accrual projection. (Now Postgres-backed as of Phase 8, not a JSON file — see above.)
- **Notifications are computed on read, not pushed.** No email/Slack delivery exists; the only surface is the in-app notification bell, polled by the frontend. The read/acknowledge state is now Postgres-backed (Phase 8), so it survives a restart, but there's still no push mechanism — a user only sees a new notification the next time the bell polls.
- **Low-confidence-retrieval handling isn't implemented.** The router doesn't currently look at Pinecone similarity scores to decide when a RAG match is too weak to trust; `retriever.py` would need to surface scores first. Flagged as a fast-follow.
- **No rate limiting or per-user quotas** on `/chat` or `/upload-documents` — anyone with a valid session can consume your Groq/Pinecone/Zoho quota.
- **Legacy `.doc` (pre-2007 binary Word format) is not supported** — only `.docx`.
- **`/ingest` is a legacy endpoint**, kept for backward compatibility; new integrations should use `/upload-documents`.
- The Zoho People leave-balance report endpoint does **not** self-scope for Admin-role callers by default (confirmed empirically against a real org) — `get_leave_balance` works around this with an explicit `employee=[erecno]` filter. See the comment in `mcp_server/zoho_people_client.py` for the full story.
- **The admin Zoho connection is a single high-value credential.** If `ENABLE_INTERNAL_LOGIN` is on, every internal-login session's MCP calls go through one shared, encrypted, org-wide admin token (`auth/admin_connection.py`) rather than a personal one — compromising it means broader exposure than compromising any one employee's own token. Treat `ZOHO_ADMIN_REFRESH_TOKEN` with the same care as `TOKEN_ENCRYPTION_KEY`/`SESSION_SECRET_KEY`, and see `docs/ZOHO_ADMIN_TOKEN_SETUP.md` for how to rotate it. Note this token also needs re-authorizing with the write scopes (`ZOHOPEOPLE.leave.CREATE`/`.attendance.CREATE`) added for Phase 7/8's write features.
- **The employee directory can be briefly stale.** It re-syncs on `DIRECTORY_SYNC_INTERVAL_MINUTES` (default hourly), not on every request — a very recent hire/departure in Zoho People may not be reflected in internal-login claim eligibility or admin/HR org reports until the next sync (or `POST /auth/internal/sync-directory`).
