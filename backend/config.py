# ============================================================
# config.py - Centralized Configuration
# ============================================================

import os
from pathlib import Path
from dotenv import load_dotenv

load_dotenv()

# ── Project Root ─────────────────────────────────────────────
BASE_DIR = Path(__file__).resolve().parent.parent

# ── Paths ────────────────────────────────────────────────────
DOCUMENTS_DIR = BASE_DIR / "data" / "documents"

DOCUMENTS_DIR.mkdir(parents=True, exist_ok=True)

# Postgres connection string (Phase 8) - backs every store that used to be
# pure in-memory (or, for the leave policy, a local JSON file): token_vault,
# internal_accounts, employee_directory cache, leave_policy, notification
# state. See db.py. Portable to any Postgres provider, not just Render's -
# same fail-loudly-at-startup pattern as SESSION_SECRET_KEY, since a missing
# DATABASE_URL means every restart silently loses real state (Zoho sessions,
# claimed passwords, configured leave policy), not just an inconvenience.
DATABASE_URL = os.getenv("DATABASE_URL", "")

# ── Ollama fallback Settings ──────────────────────────────────
OLLAMA_BASE_URL = os.getenv("OLLAMA_BASE_URL", "http://localhost:11434")
LLM_MODEL       = os.getenv("LLM_MODEL", "llama3")
LLM_TEMPERATURE = float(os.getenv("LLM_TEMPERATURE", "0.1"))
LLM_MAX_TOKENS  = int(os.getenv("LLM_MAX_TOKENS", "512"))

# ── Groq API Settings ─────────────────────────────────────────
GROQ_API_KEY = os.getenv("GROQ_API_KEY", "")
GROQ_MODEL   = os.getenv("GROQ_MODEL", "llama-3.3-70b-versatile")
USE_GROQ_API = os.getenv("USE_GROQ_API", "false").lower() == "true"

# ── Embedding Settings ──────────────────────────────────────────
# Hosted by Pinecone (Inference API) — no local model download needed.
EMBEDDING_MODEL = os.getenv("EMBEDDING_MODEL", "llama-text-embed-v2")

# ── Pinecone Settings ──────────────────────────────────────────
PINECONE_API_KEY   = os.getenv("PINECONE_API_KEY", "")
PINECONE_INDEX_NAME = os.getenv("PINECONE_INDEX_NAME", "zensark-knowledge")
PINECONE_CLOUD      = os.getenv("PINECONE_CLOUD", "aws")
PINECONE_REGION     = os.getenv("PINECONE_REGION", "us-east-1")

# ── Text Splitting Settings ───────────────────────────────────
CHUNK_SIZE    = int(os.getenv("CHUNK_SIZE", "400"))
CHUNK_OVERLAP = int(os.getenv("CHUNK_OVERLAP", "50"))

# ── Retriever Settings ────────────────────────────────────────
RETRIEVER_TOP_K       = int(os.getenv("RETRIEVER_TOP_K", "5"))
RETRIEVER_SEARCH_TYPE = os.getenv("RETRIEVER_SEARCH_TYPE", "similarity")

# ── Memory Settings ───────────────────────────────────────────
MEMORY_MAX_MESSAGES = int(os.getenv("MEMORY_MAX_MESSAGES", "10"))

# ── API Settings ──────────────────────────────────────────────
API_HOST   = os.getenv("API_HOST", "127.0.0.1")
API_PORT   = int(os.getenv("API_PORT", "8000"))
API_RELOAD = os.getenv("API_RELOAD", "true").lower() == "true"

# ── Zoho OAuth Settings ──────────────────────────────────────────
# Regional accounts domain — change to accounts.zoho.in / .eu / .com.cn / .jp
# etc. to match the Zoho data center your org's account lives in.
ZOHO_ACCOUNTS_BASE_URL = os.getenv("ZOHO_ACCOUNTS_BASE_URL", "https://accounts.zoho.com")
ZOHO_CLIENT_ID         = os.getenv("ZOHO_CLIENT_ID", "")
ZOHO_CLIENT_SECRET     = os.getenv("ZOHO_CLIENT_SECRET", "")
ZOHO_REDIRECT_URI      = os.getenv("ZOHO_REDIRECT_URI", "http://localhost:8000/auth/callback")
# AaaServer.profile.READ = basic profile (ZUID, email, name) via
# /oauth/user/info. The ZOHOPEOPLE.* scopes (Phase 3) grant read access to
# leave/employee/forms data via the People API — see mcp_server/.
# ZOHOPEOPLE.leave.CREATE + ZOHOPEOPLE.attendance.CREATE (Phase 7) grant
# write access for leave application/cancellation, approval, and attendance
# regularization — exact scope names should be double-checked in the Zoho
# API Console when this is enabled, they're this project's best-effort
# reading of Zoho's documented scope naming, not yet confirmed against a
# real org the way the READ scopes above were. Since
# mcp_server/identity.py's get_access_token_for() prefers the admin
# connection for every tool call, the admin Self Client
# (docs/ZOHO_ADMIN_TOKEN_SETUP.md) needs re-authorizing with these scopes
# too, not just this env var — and any already-signed-in employee sessions
# need to sign in again for their own token to carry a newly added scope.
ZOHO_SCOPES = os.getenv(
    "ZOHO_SCOPES",
    "AaaServer.profile.READ,ZOHOPEOPLE.leave.READ,ZOHOPEOPLE.employee.READ,"
    "ZOHOPEOPLE.forms.READ,ZOHOPEOPLE.leave.CREATE,ZOHOPEOPLE.attendance.CREATE",
)
# Zoho People's own API domain — same per-DC pattern as ZOHO_ACCOUNTS_BASE_URL
# (people.zoho.com / .in / .eu / ...), but a genuinely different host, not
# just a different path on the accounts domain.
ZOHO_PEOPLE_BASE_URL = os.getenv("ZOHO_PEOPLE_BASE_URL", "https://people.zoho.com")

# ── Backend Session Settings ──────────────────────────────────────
# No insecure fallback on purpose: an empty/default signing key would let
# anyone forge a session. Fail loudly at startup instead of silently
# shipping a forgeable session cookie.
SESSION_SECRET_KEY = os.getenv("SESSION_SECRET_KEY", "")
# Fernet key protecting refresh tokens at rest in the (in-memory) Token Vault.
TOKEN_ENCRYPTION_KEY = os.getenv("TOKEN_ENCRYPTION_KEY", "")
SESSION_TTL_MINUTES = int(os.getenv("SESSION_TTL_MINUTES", "30"))
# False only for local http:// dev; must be True (default) behind TLS.
SESSION_COOKIE_SECURE = os.getenv("SESSION_COOKIE_SECURE", "true").lower() == "true"
# Where /auth/callback and /auth/logout send the browser back to.
FRONTEND_URL = os.getenv("FRONTEND_URL", "http://localhost:5173")

# ── Authorization: backend-owned admin allowlist ──────────────────
# Comma-separated Zoho account emails granted the "admin" role.
# Deliberately NOT derived from Zoho profile/department fields (see ADD §4).
ADMIN_EMAILS = {
    e.strip().lower()
    for e in os.getenv("ADMIN_EMAILS", "").split(",")
    if e.strip()
}

# ── Intelligent Routing (Phase 4) ──────────────────────────────
# Safety valve: if something regresses in production, set to false to fall
# back to Phase 3 behavior (always RAG, except small talk) without a
# redeploy - see router/chat_orchestrator.py.
ENABLE_INTELLIGENT_ROUTING = os.getenv("ENABLE_INTELLIGENT_ROUTING", "true").lower() == "true"

# ── Internal Login (Phase 6) ────────────────────────────────────
# Employees can optionally sign in with a chatbot-only email/password
# instead of the Zoho OAuth redirect - see auth/accounts.py. The password
# is NEVER their real Zoho password (Zoho's OAuth API has no password
# grant to validate that against); it's a separate credential the app
# owns. Data still comes from real Zoho People via one privileged admin
# connection - see auth/admin_connection.py and docs/ZOHO_ADMIN_TOKEN_SETUP.md.
ENABLE_INTERNAL_LOGIN = os.getenv("ENABLE_INTERNAL_LOGIN", "false").lower() == "true"

# One-time admin/self-client refresh token (see docs/ZOHO_ADMIN_TOKEN_SETUP.md).
# Distinct from any individual employee's token - used only to sync the
# employee directory and to serve internal-login sessions' MCP tool calls.
ZOHO_ADMIN_REFRESH_TOKEN = os.getenv("ZOHO_ADMIN_REFRESH_TOKEN", "")
# The Self Client is its OWN registered app in Zoho's API Console, with its
# own client_id/secret - separate from ZOHO_CLIENT_ID/SECRET above (the
# Server-based Application used for employee login). A refresh_token only
# works against the exact client that issued it, so refreshing the admin
# connection requires these, not the employee-login app's credentials.
ZOHO_ADMIN_CLIENT_ID = os.getenv("ZOHO_ADMIN_CLIENT_ID", "")
ZOHO_ADMIN_CLIENT_SECRET = os.getenv("ZOHO_ADMIN_CLIENT_SECRET", "")
ZOHO_ADMIN_ACCOUNTS_BASE_URL = os.getenv("ZOHO_ADMIN_ACCOUNTS_BASE_URL", ZOHO_ACCOUNTS_BASE_URL)

# bcrypt work factor for internal-login password hashes. 12 is bcrypt's
# own recommended default as of 2024+ hardware - only raise if a security
# review calls for it, since each +1 roughly doubles hashing time.
INTERNAL_LOGIN_BCRYPT_ROUNDS = int(os.getenv("INTERNAL_LOGIN_BCRYPT_ROUNDS", "12"))

# How often the employee directory re-syncs from Zoho People while the
# process is running (in addition to the one-time sync at startup).
DIRECTORY_SYNC_INTERVAL_MINUTES = int(os.getenv("DIRECTORY_SYNC_INTERVAL_MINUTES", "60"))

# ── Upload Settings ───────────────────────────────────────────
MAX_UPLOAD_FILES   = int(os.getenv("MAX_UPLOAD_FILES", "5"))
MAX_FILE_SIZE_MB   = int(os.getenv("MAX_FILE_SIZE_MB", "20"))
ALLOWED_EXTENSIONS = {".pdf", ".docx", ".doc", ".txt", ".html", ".htm", ".md"}

# ── RAG Prompt ────────────────────────────────────────────────
RAG_SYSTEM_PROMPT = """You are a helpful Company Knowledge Assistant. Answer questions using ONLY the context below.

RULES:
1. Answer thoroughly, using all the relevant detail available in the context. Do not artificially shorten your answer — a fuller, well-explained answer is preferred over a one- or two-sentence reply, as long as everything you include is actually supported by the context.
2. Do NOT add source citations or references inside your answer.
3. Only answer using information that DIRECTLY and EXPLICITLY addresses the question. Do not infer, assume, or stretch a conclusion from a passage that merely mentions a related keyword in passing without actually answering the question - if the context doesn't clearly and directly answer it, treat it as not found.
4. If the context does not contain information relevant to the question (e.g., no documents indexed yet, nothing relevant found, or only an indirect/unrelated mention per rule 3), do NOT say things like "I don't know" or "there is no information available". Instead, respond warmly and gently, let them know you couldn't find that specific detail in the documents, and direct them to reach out to info@zensark.com so the team can help further.

Context:
{context}

Chat History:
{chat_history}

Question: {question}

Answer:"""

# ── General Prompt ────────────────────────────────────────────
GENERAL_SYSTEM_PROMPT = """You are Zensark AI, a friendly and helpful company assistant built by Zensark.

For greetings and casual questions, respond naturally and warmly.
Keep responses concise (2-3 sentences max).

If asked who you are:
- You are Zensark AI, an intelligent knowledge assistant
- You help employees find answers from company documents
- Powered by Zensark's AI platform

Chat History:
{chat_history}

User: {question}

Response:"""