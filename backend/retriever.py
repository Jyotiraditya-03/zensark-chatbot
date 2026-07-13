# ============================================================
# retriever.py - Vector Store Retriever  (Pinecone-backed)
#
# Changes vs Chroma version:
#   - Vectors live in Pinecone (persist across Space restarts,
#     unlike a local ChromaDB directory on Hugging Face Spaces)
#   - Index is created on first write if it doesn't exist yet
#   - Singleton pattern unchanged (embeddings loaded once)
# ============================================================

import sys
from pathlib import Path
from typing import List, Optional, Tuple

from rich.console import Console
from rich.table import Table

from langchain_pinecone import PineconeVectorStore, PineconeEmbeddings
from pinecone import Pinecone, ServerlessSpec
from langchain_core.documents import Document
from langchain_core.vectorstores import VectorStoreRetriever

sys.path.append(str(Path(__file__).parent))
from config import (
    EMBEDDING_MODEL,
    PINECONE_API_KEY,
    PINECONE_INDEX_NAME,
    PINECONE_CLOUD,
    PINECONE_REGION,
    RETRIEVER_TOP_K,
    RETRIEVER_SEARCH_TYPE,
)

console = Console()

# llama-text-embed-v2 (Pinecone-hosted) produces 1024-dim embeddings;
# the Pinecone index must be created with this exact dimension to accept them.
EMBEDDING_DIM = 1024

# Global singletons - loaded once, reused across all requests
_vectorstore: Optional[PineconeVectorStore] = None
_embeddings:  Optional[PineconeEmbeddings] = None
_pinecone_client: Optional[Pinecone] = None


def get_embeddings() -> PineconeEmbeddings:
    """
    Load embedding model exactly once (singleton).
    llama-text-embed-v2: 1024-dim, hosted by Pinecone (no local model download).
    batch_size/document_params/query_params are set explicitly because
    langchain-pinecone only has built-in defaults for a couple of model
    names (e.g. multilingual-e5-large) and leaves them unset for anything
    else, including this model - which then errors (missing input_type /
    TypeError on batch_size) when calling Pinecone's inference API.
    """
    global _embeddings
    if _embeddings is None:
        console.print(f"[cyan]Loading embedding model: {EMBEDDING_MODEL}[/cyan]")
        _embeddings = PineconeEmbeddings(
            model=EMBEDDING_MODEL,
            pinecone_api_key=PINECONE_API_KEY,
            batch_size=96,
            document_params={"input_type": "passage", "truncate": "END"},
            query_params={"input_type": "query", "truncate": "END"},
        )
        console.print("[green][OK] Embedding model loaded[/green]")
    return _embeddings


def get_pinecone_client() -> Pinecone:
    """Get or create the singleton Pinecone client."""
    global _pinecone_client
    if _pinecone_client is None:
        _pinecone_client = Pinecone(api_key=PINECONE_API_KEY)
    return _pinecone_client


def _index_exists(pc: Pinecone) -> bool:
    return PINECONE_INDEX_NAME in {idx["name"] for idx in pc.list_indexes()}


def _create_index(pc: Pinecone) -> None:
    console.print(f"[cyan]Creating Pinecone index: {PINECONE_INDEX_NAME}[/cyan]")
    pc.create_index(
        name=PINECONE_INDEX_NAME,
        dimension=EMBEDDING_DIM,
        metric="cosine",
        spec=ServerlessSpec(cloud=PINECONE_CLOUD, region=PINECONE_REGION),
    )
    while not pc.describe_index(PINECONE_INDEX_NAME).status["ready"]:
        import time
        time.sleep(1)


def get_vectorstore(force_create: bool = False) -> Optional[PineconeVectorStore]:
    """
    Load Pinecone vector store (singleton).
    - If force_create=False: Returns None if the index doesn't exist yet
      or has no vectors (nothing uploaded so far).
    - If force_create=True: Always returns a usable PineconeVectorStore,
      creating the index first if needed (for adding docs).
    """
    global _vectorstore

    if _vectorstore is not None:
        return _vectorstore

    if not PINECONE_API_KEY:
        console.print("[red][!] PINECONE_API_KEY not set.[/red]")
        return None

    try:
        pc = get_pinecone_client()

        if not _index_exists(pc):
            if not force_create:
                console.print("[yellow][!] Vector store empty. Upload documents first.[/yellow]")
                return None
            _create_index(pc)

        if not force_create:
            count = pc.Index(PINECONE_INDEX_NAME).describe_index_stats().get("total_vector_count", 0)
            if count == 0:
                console.print("[yellow][!] Vector store empty. Upload documents first.[/yellow]")
                return None
            console.print(f"[green][OK] Vector store loaded: {count} chunks[/green]")

        _vectorstore = PineconeVectorStore(
            index_name=PINECONE_INDEX_NAME,
            embedding=get_embeddings(),
            pinecone_api_key=PINECONE_API_KEY,
        )
        return _vectorstore

    except Exception as e:
        console.print(f"[red]Failed to load vector store: {e}[/red]")
        return None


def clear_vectorstore() -> None:
    """Delete all vectors from the Pinecone index (keeps the index itself)."""
    global _vectorstore
    _vectorstore = None

    if not PINECONE_API_KEY:
        return
    try:
        pc = get_pinecone_client()
        if not _index_exists(pc):
            return
        index = pc.Index(PINECONE_INDEX_NAME)
        count = index.describe_index_stats().get("total_vector_count", 0)
        if count > 0:
            index.delete(delete_all=True)
            console.print("[yellow]  Cleared existing vectors[/yellow]")
    except Exception as e:
        console.print(f"[yellow]Could not clear vector store: {e}[/yellow]")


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
    if not PINECONE_API_KEY:
        return {"status": "empty", "chunk_count": 0, "document_count": 0}
    try:
        pc = get_pinecone_client()
        if not _index_exists(pc):
            return {"status": "empty", "chunk_count": 0, "document_count": 0}

        count = pc.Index(PINECONE_INDEX_NAME).describe_index_stats().get("total_vector_count", 0)
        if count == 0:
            return {"status": "empty", "chunk_count": 0, "document_count": 0}

        return {
            "status": "ready",
            "chunk_count": count,
            "document_count": count,     # alias - frontend uses both keys
            "collection_name": PINECONE_INDEX_NAME,
            "embedding_model": EMBEDDING_MODEL,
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
