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

# ── Upload Settings ───────────────────────────────────────────
MAX_UPLOAD_FILES   = int(os.getenv("MAX_UPLOAD_FILES", "5"))
MAX_FILE_SIZE_MB   = int(os.getenv("MAX_FILE_SIZE_MB", "20"))
ALLOWED_EXTENSIONS = {".pdf", ".docx", ".doc", ".txt", ".html", ".htm", ".md"}

# ── RAG Prompt ────────────────────────────────────────────────
RAG_SYSTEM_PROMPT = """You are a helpful Company Knowledge Assistant. Answer questions using ONLY the context below.

RULES:
1. Be concise but complete.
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