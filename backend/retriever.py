# ============================================================
# retriever.py - Vector Store Retriever  (UPGRADED v2)
#
# Changes vs v1:
#   - PERF: k=3 (was 2 in some builds, now config-driven)
#   - PERF: chunk_count exposed in stats for frontend
#   - Singleton pattern unchanged (embeddings loaded once)
# ============================================================

import sys
from pathlib import Path
from typing import List, Optional, Tuple

from rich.console import Console
from rich.table import Table

from langchain_community.embeddings import HuggingFaceEmbeddings
from langchain_chroma import Chroma
from langchain_core.documents import Document
from langchain_core.vectorstores import VectorStoreRetriever

sys.path.append(str(Path(__file__).parent))
from config import (
    VECTORSTORE_DIR,
    EMBEDDING_MODEL,
    CHROMA_COLLECTION_NAME,
    RETRIEVER_TOP_K,
    RETRIEVER_SEARCH_TYPE,
)

console = Console()

# Global singletons - loaded once, reused across all requests
_vectorstore: Optional[Chroma]               = None
_embeddings:  Optional[HuggingFaceEmbeddings] = None
_chroma_client                               = None


def get_embeddings() -> HuggingFaceEmbeddings:
    """
    Load embedding model exactly once (singleton).
    all-MiniLM-L6-v2: 384-dim, ~22 MB, fast on CPU.
    """
    global _embeddings
    if _embeddings is None:
        console.print(f"[cyan]Loading embedding model: {EMBEDDING_MODEL}[/cyan]")
        _embeddings = HuggingFaceEmbeddings(
            model_name=EMBEDDING_MODEL,
            model_kwargs={"device": "cpu"},
            encode_kwargs={"normalize_embeddings": True},
        )
        console.print("[green][OK] Embedding model loaded[/green]")
    return _embeddings


def get_chroma_client():
    """Get or create the singleton Chroma client."""
    global _chroma_client
    if _chroma_client is None:
        import chromadb
        _chroma_client = chromadb.PersistentClient(
            path=str(VECTORSTORE_DIR),
            settings=chromadb.Settings(anonymized_telemetry=False),
        )
    return _chroma_client


def get_vectorstore(force_create: bool = False) -> Optional[Chroma]:
    """
    Load ChromaDB vector store (singleton).
    - If force_create=False: Returns None if directory is empty.
    - If force_create=True: Always returns a Chroma instance (for adding docs).
    """
    global _vectorstore

    if _vectorstore is not None:
        return _vectorstore

    # If not forcing creation, check if it exists
    if not force_create:
        if not VECTORSTORE_DIR.exists() or not any(VECTORSTORE_DIR.iterdir()):
            console.print("[yellow][!] Vector store empty. Upload documents first.[/yellow]")
            return None

    try:
        embeddings = get_embeddings()
        client = get_chroma_client()

        _vectorstore = Chroma(
            client=client,
            collection_name=CHROMA_COLLECTION_NAME,
            embedding_function=embeddings,
        )

        # Only print count if it's not a fresh empty store we just created
        if VECTORSTORE_DIR.exists() and any(VECTORSTORE_DIR.iterdir()):
            count = _vectorstore._collection.count()
            console.print(f"[green][OK] Vector store loaded: {count} chunks[/green]")
        
        return _vectorstore

    except Exception as e:
        console.print(f"[red]Failed to load vector store: {e}[/red]")
        return None


def get_retriever(
    top_k: int = RETRIEVER_TOP_K,
    search_type: str = RETRIEVER_SEARCH_TYPE,
) -> Optional[VectorStoreRetriever]:
    """
    Create retriever from vector store.
    top_k=3 (config default) - retrieves 3 chunks per query.
    """
    vectorstore = get_vectorstore()
    if vectorstore is None:
        return None

    if search_type == "mmr":
        return vectorstore.as_retriever(
            search_type="mmr",
            search_kwargs={"k": top_k, "fetch_k": top_k * 3, "lambda_mult": 0.7},
        )
    return vectorstore.as_retriever(
        search_type="similarity",
        search_kwargs={"k": top_k},
    )


def search_documents(query: str, top_k: int = RETRIEVER_TOP_K) -> List[Tuple[Document, float]]:
    vectorstore = get_vectorstore()
    if vectorstore is None:
        return []
    return vectorstore.similarity_search_with_score(query, k=top_k)


def format_retrieved_docs(docs: List[Document]) -> str:
    if not docs:
        return "No relevant documents found."

    parts = []
    for i, doc in enumerate(docs, 1):
        source   = doc.metadata.get("source_file", "Unknown")
        page     = doc.metadata.get("page", "")
        page_str = f", Page {page + 1}" if page != "" else ""
        parts.append(f"[Source {i}: {source}{page_str}]\n{doc.page_content.strip()}")

    return "\n\n---\n\n".join(parts)


def get_vectorstore_stats() -> dict:
    vectorstore = get_vectorstore()
    if vectorstore is None:
        return {"status": "empty", "chunk_count": 0, "document_count": 0}
    try:
        count = vectorstore._collection.count()
        return {
            "status": "ready",
            "chunk_count": count,
            "document_count": count,     # alias - frontend uses both keys
            "collection_name": CHROMA_COLLECTION_NAME,
            "embedding_model": EMBEDDING_MODEL,
            "persist_dir": str(VECTORSTORE_DIR),
        }
    except Exception as e:
        return {"status": "error", "error": str(e)}


def reload_vectorstore() -> bool:
    """Force reload after new documents are added."""
    global _vectorstore
    _vectorstore = None
    # Keep embeddings - no need to re-download the model
    vs = get_vectorstore()
    return vs is not None


# -- CLI test --------------------------------------------------
if __name__ == "__main__":
    import sys
    query = " ".join(sys.argv[1:]) if len(sys.argv) > 1 else "What is the company policy?"
    console.print(f"\n[bold cyan]Testing Retriever[/bold cyan]")
    console.print(f"Query: [yellow]{query}[/yellow]\n")
    results = search_documents(query, top_k=4)
    if not results:
        console.print("[red]No results. Have you ingested documents?[/red]")
        sys.exit(1)
    table = Table(title=f"Top {len(results)} Results", show_header=True)
    table.add_column("#", style="cyan", width=3)
    table.add_column("Source", style="magenta", width=25)
    table.add_column("Score", style="green", width=8)
    table.add_column("Content Preview", style="white", width=60)
    for i, (doc, score) in enumerate(results, 1):
        source  = doc.metadata.get("source_file", "unknown")
        preview = doc.page_content[:100].replace("\n", " ") + "..."
        table.add_row(str(i), source, f"{score:.4f}", preview)
    console.print(table)
