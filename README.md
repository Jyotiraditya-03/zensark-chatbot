---
title: Zensark AI Assistant
emoji: 🤖
colorFrom: blue
colorTo: purple
sdk: docker
app_port: 7860
pinned: false
---

# Zensark AI Assistant

A company knowledge assistant powered by RAG (Retrieval-Augmented Generation). Upload internal documents (policies, handbooks, guides) and employees can ask natural-language questions and get answers grounded in that content — with source citations, conversation memory, and a graceful fallback to general chit-chat for non-document questions.

Live deployment: Hugging Face Space `Kakinadakiran85643/Zensark_AI_Assistant`, auto-synced from this repo's `main` branch via GitHub Actions.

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
9. [API Reference](#api-reference)
10. [Admin Access](#admin-access)
11. [Deployment](#deployment)
12. [Known Limitations & Security Notes](#known-limitations--security-notes)

---

## Overview

Zensark AI Assistant is a full-stack RAG chatbot:

- **Backend**: FastAPI (Python) serving a REST API, running the retrieval + LLM pipeline.
- **Frontend**: React + Vite + TypeScript single-page app, served by the same backend container (same-origin deployment — no separate frontend host needed).
- **Vector store**: Pinecone (serverless, cloud-hosted) — stores document embeddings persistently, independent of the app container's lifecycle.
- **LLM**: Groq API (`llama-3.3-70b-versatile` by default) for fast, low-latency generation, with an optional local Ollama fallback.
- **Embeddings**: `llama-text-embed-v2` (1024-dim), hosted by Pinecone's Inference API — no local model download.

The whole thing ships as a single Docker image (frontend built and baked in, backend serves both the API and the static frontend files), which is what runs on Hugging Face Spaces.

## Key Features

- **Multi-format document upload**: PDF, DOCX, DOC (partial), TXT, MD, HTML/HTM.
- **Sentence-aware chunking**: uses spaCy's rule-based sentence boundary detection (not naive character splitting), so chunks don't cut mid-sentence.
- **Semantic retrieval**: similarity or MMR (maximal marginal relevance) search against Pinecone, top-k configurable.
- **Conversational memory**: keeps the last N messages per session so follow-up questions have context.
- **Smart query routing**: greetings/small talk ("hi", "thanks", "who are you") are answered directly without running retrieval, saving latency and avoiding irrelevant document search.
- **Streaming responses**: `/chat/stream` sends the answer as Server-Sent Events, word by word, for a real-time typing effect in the UI.
- **Source citations**: every RAG answer returns which file(s) (and page, for PDFs) the answer was drawn from.
- **Graceful "not found" handling**: if nothing relevant is in the knowledge base, the assistant responds warmly (not a blunt "I don't know") and points the user to `info@zensark.com` for further help.
- **Admin controls**: a simple role-gated panel (see [Admin Access](#admin-access)) for uploading documents and resetting the knowledge base, separate from the plain chat view regular users see.
- **Dynamic suggested questions**: generates 3 example questions based on whatever's currently indexed, to help users get started.

## Architecture

```
┌─────────────────────────┐
│   Browser (React SPA)   │
│  - Chat UI               │
│  - Admin panel           │
└───────────┬──────────────┘
            │  same-origin HTTP (relative paths, no CORS needed in prod)
┌───────────▼──────────────────────────────────────────────┐
│                 FastAPI backend (single container)         │
│                                                              │
│  /chat, /chat/stream    → RAGChain (rag_chain.py)           │
│  /upload-documents       → document_processor.py            │
│                              → ingest.py (spaCy chunking)    │
│  /status, /documents     → retriever.py                     │
│                                                              │
│  Also serves the built frontend (frontend_dist/) at "/"     │
└───────┬───────────────────────────────────┬─────────────────┘
        │                                   │
        ▼                                   ▼
┌───────────────┐                   ┌───────────────────┐
│  Groq API      │                   │  Pinecone (cloud)  │
│  (LLM)         │                   │  vector index      │
│  or Ollama      │                   │  "zensark-knowledge"│
│  (local fallback)│                 └───────────────────┘
└───────────────┘
```

## Tech Stack

**Backend** (`backend/`, Python 3.11)
- FastAPI + Uvicorn — web framework/server
- LangChain (`langchain`, `langchain-community`, `langchain-groq`, `langchain-ollama`, `langchain-pinecone`) — LLM/retriever orchestration
- Pinecone (`pinecone` client) — vector database, also hosts the embedding model (Inference API)
- spaCy — sentence-aware text chunking
- PyMuPDF (`pymupdf`), `python-docx`, `beautifulsoup4` — document text extraction
- Pydantic — request/response validation
- Rich — colored console logging

**Frontend** (`frontend/`, React 18 + TypeScript)
- Vite 6 — build tool/dev server
- Tailwind CSS v4 (via `@tailwindcss/vite` plugin) — styling
- shadcn/ui + Radix UI primitives — component library (only a subset is actually used; see below)
- Wouter — lightweight client-side routing
- TanStack Query — server-state/data fetching
- `react-markdown` + `remark-gfm` — renders AI responses (which may contain markdown) safely
- Vitest + Testing Library — unit tests

**Infra**
- Docker (multi-stage build: Node stage builds the frontend, Python stage runs the backend and serves it)
- GitHub Actions — auto-syncs `main` to the Hugging Face Space on every push
- Hugging Face Spaces — hosting (Docker SDK, free `cpu-basic` tier, public visibility)

## Project Structure

```
zensark-ai-assistant/
├── backend/
│   ├── api.py                # FastAPI app: all HTTP endpoints
│   ├── config.py             # Centralized settings, loaded from env vars
│   ├── rag_chain.py          # RAG pipeline: retrieval + prompt building + LLM call + query routing
│   ├── retriever.py          # Pinecone vector store access (singleton client/embeddings)
│   ├── ingest.py             # Document -> spaCy chunks -> Pinecone pipeline
│   ├── document_processor.py # Per-file-type text extraction (PDF/DOCX/TXT/HTML/MD)
│   └── __init__.py
├── frontend/
│   ├── src/
│   │   ├── App.tsx           # Router root (wouter), providers (React Query, Tooltip, Toaster)
│   │   ├── main.tsx          # React entry point
│   │   ├── pages/ChatPage.tsx    # Main chat screen
│   │   ├── pages/not-found.tsx   # 404 page
│   │   ├── components/       # ChatMessage, Sidebar, UserSidebar, AdminLoginModal, ui/ (shadcn components)
│   │   ├── hooks/            # use-chat, use-session, use-role, use-system, use-api-config, use-toast, use-mobile
│   │   ├── utils/auth.ts     # Role/localStorage helper notes
│   │   └── index.css         # Design tokens (CSS variables), Tailwind import, custom component classes
│   ├── public/images/        # Static assets Vite copies as-is (logo, avatar)
│   ├── index.html            # HTML shell, favicon, Google Fonts preconnect
│   └── vite.config.ts        # Vite + Tailwind + React plugin config
├── data/documents/           # Uploaded source documents land here (transient - see note below)
├── Dockerfile                # Multi-stage build: frontend (Node) -> backend (Python), serves both
├── requirements.txt          # Backend Python dependencies
├── .github/workflows/sync-to-hf.yml  # Auto-deploy to Hugging Face on push to main
├── .env.example              # Template for local-dev environment variables
└── README.md                 # This file
```

> **Note on `data/documents/`**: this holds the raw uploaded files temporarily during processing. It is **not** the source of truth for what the chatbot knows — that's Pinecone. On Hugging Face Spaces, this local folder does not persist across container restarts, but that's fine because the actual embeddings already live in Pinecone by the time a restart happens.

## How It Works

### Ingestion (uploading a document)

1. A file is uploaded via `POST /upload-documents` (or the Admin panel in the UI).
2. `document_processor.py` extracts plain text based on file type (PyMuPDF for PDF, python-docx for DOCX, BeautifulSoup for HTML, direct read for TXT/MD).
3. `ingest.py`'s `split_documents()` runs the text through a blank spaCy pipeline with just a rule-based sentencizer (no heavy language model download — fast, lightweight), grouping whole sentences into chunks up to `CHUNK_SIZE` characters, carrying the trailing `CHUNK_OVERLAP` characters of context into the next chunk.
4. Each chunk is embedded using `llama-text-embed-v2` (via Pinecone's Inference API) and upserted into the Pinecone index (auto-created on first use if it doesn't exist, dimension 1024, cosine similarity, AWS serverless).

### Answering a question

1. `POST /chat` or `/chat/stream` receives a question + session ID.
2. `rag_chain.py` first checks if it's general chit-chat (greeting, thanks, "who are you", etc. — pattern-matched in `_is_general_query`). If so, it skips retrieval entirely and answers directly via the LLM using `GENERAL_SYSTEM_PROMPT`.
3. Otherwise, it retrieves the top-k most similar chunks from Pinecone (`RETRIEVER_TOP_K`, similarity or MMR search), formats them as context, and builds a prompt (`RAG_SYSTEM_PROMPT`) combining that context, the conversation history, and the question.
4. The prompt goes to Groq's `llama-3.3-70b-versatile` (or Ollama locally, if Groq isn't configured). The answer streams back to the UI token-by-token (`/chat/stream`) or as a single response (`/chat`).
5. Source file names (and page numbers, for PDFs) are extracted from the retrieved chunks' metadata and returned alongside the answer.

## Environment Variables

Copy `.env.example` to `.env` for local development. **On the deployed Hugging Face Space, these are set as Space "Variables and secrets" instead — editing `.env.example` has no effect on the live app.**

| Variable | Default | Purpose |
|---|---|---|
| `USE_GROQ_API` | `false` | Set `true` to use Groq as the LLM (recommended). If `false` or the key is missing, falls back to Ollama. |
| `GROQ_API_KEY` | _(empty)_ | Your Groq API key. **Secret — never commit a real value.** |
| `GROQ_MODEL` | `llama-3.3-70b-versatile` | Groq model name. |
| `OLLAMA_BASE_URL` | `http://localhost:11434` | Ollama server URL, used only if Groq isn't active. |
| `LLM_MODEL` | `llama3` | Ollama model name (fallback path). |
| `LLM_TEMPERATURE` | `0.1` | Sampling temperature for the LLM. |
| `LLM_MAX_TOKENS` | `512` | Max tokens per response. |
| `EMBEDDING_MODEL` | `llama-text-embed-v2` | Pinecone-hosted embedding model (via Inference API, uses `PINECONE_API_KEY`). |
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
| `API_PORT` | `8000` | Port the FastAPI server binds to (Hugging Face Spaces expects `7860` — set via Dockerfile, not this var). |
| `API_RELOAD` | `true` | Auto-reload on code changes (local dev only — should be `false`/unset in production). |
| `MAX_UPLOAD_FILES` | `5` | Max files per upload request. |
| `MAX_FILE_SIZE_MB` | `20` | Max size per uploaded file. |

## Local Development

### Backend

```bash
cd zensark-ai-assistant
python -m venv .venv
.venv\Scripts\activate          # Windows
# source .venv/bin/activate     # macOS/Linux
pip install -r requirements.txt
copy .env.example .env          # Windows: copy, macOS/Linux: cp
# edit .env with your real GROQ_API_KEY and PINECONE_API_KEY
uvicorn backend.api:app --reload --port 8000
```

API docs (Swagger UI) available at `http://localhost:8000/docs` once running.

### Frontend

```bash
cd zensark-ai-assistant/frontend
npm install
npm run dev
```

Runs on `http://localhost:5173` by default, proxying API calls to the backend (same-origin in production; in dev, configure the API base URL via `use-api-config.ts`/env as needed).

### Ingesting documents via CLI (without the API)

```bash
python backend/ingest.py --docs-dir data/documents
# add --reset to wipe and rebuild the Pinecone index from scratch
```

## API Reference

All endpoints are served from the same origin as the frontend in production.

| Method | Path | Description |
|---|---|---|
| `GET` | `/status` | Health check + vector store stats (chunk count, embedding model, etc.) |
| `POST` | `/upload-documents` | Upload 1-5 files, extract + chunk + embed + store in Pinecone. `append=true/false` to add vs. replace the knowledge base. |
| `POST` | `/ingest` | Legacy endpoint: saves files and runs ingestion as a background task. Prefer `/upload-documents` for new integrations. |
| `GET` | `/documents` | List files currently in the local documents folder. |
| `DELETE` | `/documents` | Clear all vectors from Pinecone and delete local document files (full reset). |
| `POST` | `/chat` | Ask a question, get a full answer back (non-streaming). |
| `POST` | `/chat/stream` | Same as `/chat`, but streamed as Server-Sent Events (token by token). |
| `GET` | `/history/{session_id}` | Get a session's conversation history. |
| `POST` | `/clear/{session_id}` | Clear a session's conversation history (keeps the session alive). |
| `POST` | `/new-session` | Create a new session ID. |
| `GET` | `/suggestions` | Get 3 dynamically-generated example questions based on indexed content. |

## Admin Access

The frontend has two roles, stored in `localStorage`:

- **`user`** (default): plain chat interface, no document management.
- **`admin`**: unlocks the Admin panel (upload documents, reset knowledge base).

Login is via a simple hardcoded check in `frontend/src/hooks/use-role.ts` (`ADMIN_ID` / `ADMIN_PASS`). See [Known Limitations](#known-limitations--security-notes) below — **this is client-side only and not a real authentication system.**

## Deployment

This project deploys to **Hugging Face Spaces** (Docker SDK) automatically:

1. Push to `main` on GitHub (or manually trigger the workflow).
2. `.github/workflows/sync-to-hf.yml` builds a single squashed commit of the repo (avoiding old large-file history) and force-pushes it directly to the Space's git remote — deliberately not using the `huggingface/hub-sync` action, which hit a billing-related `402` bug on repeated runs.
3. Hugging Face builds the `Dockerfile` (multi-stage: builds the frontend, then installs the CPU-only build of PyTorch explicitly to keep the image small/fast, then installs the rest of the Python dependencies).
4. The container starts, FastAPI serves both the API and the built frontend from the same origin (port `7860`, per Hugging Face's convention), and the Space's own secrets (`GROQ_API_KEY`, `PINECONE_API_KEY`, etc.) are injected as environment variables at runtime.

The Space must be **public** on the free tier — private Docker/Gradio Spaces on `cpu-basic` require a paid Hugging Face PRO subscription. Secrets stay hidden regardless of visibility.

## Known Limitations & Security Notes

- **Admin login is not real authentication.** Credentials are hardcoded in the frontend source (`use-role.ts`) and checked entirely client-side — anyone who reads the shipped JS bundle can find them, and there's no server-side enforcement stopping someone from calling `/upload-documents` or `DELETE /documents` directly without logging in. Treat this as a basic UI gate, not a security boundary. If real access control matters, this needs a proper server-side auth layer.
- **Conversation memory is in-process and non-persistent.** Sessions live in a plain Python dict (`sessions` in `api.py`) — they're lost on every restart/redeploy, and won't be shared if you ever scale to multiple backend instances.
- **No rate limiting or per-user quotas** on `/chat` or `/upload-documents` — anyone with the URL can consume your Groq/Pinecone quota.
- **Legacy `.doc` (pre-2007 binary Word format) is not supported** — only `.docx`. Uploading a `.doc` file returns a clear error asking for `.docx`.
- **`/ingest` is a legacy endpoint** kept for backward compatibility; new integrations should use `/upload-documents`.
