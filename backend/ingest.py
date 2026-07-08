# ============================================================
# ingest.py - Document Ingestion Pipeline  (UPGRADED v2)
#
# What this does:
#   1. Loads documents from the documents folder
#   2. Supports: PDF (PyMuPDF), TXT, MD, DOCX, HTML
#   3. Splits into overlapping chunks (spaCy sentence-aware)
#   4. Creates embeddings (HuggingFace)
#   5. Stores in ChromaDB
#
# Run: python backend/ingest.py
# ============================================================

import sys
import time
import argparse
from pathlib import Path
from typing import List, Optional

from rich.console import Console
from rich.progress import Progress, SpinnerColumn, TextColumn, BarColumn
from rich.table import Table
from rich.panel import Panel

import spacy
from langchain_community.embeddings import HuggingFaceEmbeddings
from langchain_chroma import Chroma
from langchain_core.documents import Document

sys.path.append(str(Path(__file__).parent))
from config import (
    DOCUMENTS_DIR,
    VECTORSTORE_DIR,
    EMBEDDING_MODEL,
    CHROMA_COLLECTION_NAME,
    CHUNK_SIZE,
    CHUNK_OVERLAP,
)

console = Console()


# ── Step 1: Load Documents ────────────────────────────────────

def load_documents(docs_dir: Path) -> List[Document]:
    """
    Load all supported documents using the best available loader per type.

    PDF  → PyMuPDF (fitz) — fast, layout-aware
    DOCX → python-docx
    HTML → BeautifulSoup
    TXT/MD → direct UTF-8 read
    """
    all_docs: List[Document] = []

    if not docs_dir.exists():
        console.print(f"[red]Documents directory not found: {docs_dir}[/red]")
        return []

    # Gather files by type
    file_map = {
        "pdf":  list(docs_dir.rglob("*.pdf")),
        "txt":  list(docs_dir.rglob("*.txt")),
        "md":   list(docs_dir.rglob("*.md")),
        "docx": list(docs_dir.rglob("*.docx")),
        "html": list(docs_dir.rglob("*.html")) + list(docs_dir.rglob("*.htm")),
    }
    total = sum(len(v) for v in file_map.values())

    if total == 0:
        console.print(f"[yellow]No documents found in {docs_dir}[/yellow]")
        return []

    console.print(f"\n[cyan]Found {total} files:[/cyan]")
    for ftype, files in file_map.items():
        if files:
            console.print(f"  {ftype.upper()}: {len(files)}")

    # ── PDFs ─────────────────────────────────────────────────
    for pdf_path in file_map["pdf"]:
        try:
            text = _load_pdf(pdf_path)
            doc = Document(
                page_content=text,
                metadata={"source_file": pdf_path.name, "file_type": "pdf"},
            )
            all_docs.append(doc)
            console.print(f"  [green]✓[/green] PDF: {pdf_path.name}")
        except Exception as e:
            console.print(f"  [red]✗[/red] {pdf_path.name}: {e}")

    # ── DOCX ──────────────────────────────────────────────────
    for docx_path in file_map["docx"]:
        try:
            text = _load_docx(docx_path)
            doc = Document(
                page_content=text,
                metadata={"source_file": docx_path.name, "file_type": "docx"},
            )
            all_docs.append(doc)
            console.print(f"  [green]✓[/green] DOCX: {docx_path.name}")
        except Exception as e:
            console.print(f"  [red]✗[/red] {docx_path.name}: {e}")

    # ── HTML ──────────────────────────────────────────────────
    for html_path in file_map["html"]:
        try:
            text = _load_html(html_path)
            doc = Document(
                page_content=text,
                metadata={"source_file": html_path.name, "file_type": "html"},
            )
            all_docs.append(doc)
            console.print(f"  [green]✓[/green] HTML: {html_path.name}")
        except Exception as e:
            console.print(f"  [red]✗[/red] {html_path.name}: {e}")

    # ── TXT ───────────────────────────────────────────────────
    for txt_path in file_map["txt"]:
        try:
            text = txt_path.read_text(encoding="utf-8", errors="replace")
            doc = Document(
                page_content=text,
                metadata={"source_file": txt_path.name, "file_type": "txt"},
            )
            all_docs.append(doc)
            console.print(f"  [green]✓[/green] TXT: {txt_path.name}")
        except Exception as e:
            console.print(f"  [red]✗[/red] {txt_path.name}: {e}")

    # ── Markdown ──────────────────────────────────────────────
    for md_path in file_map["md"]:
        try:
            text = md_path.read_text(encoding="utf-8", errors="replace")
            doc = Document(
                page_content=text,
                metadata={"source_file": md_path.name, "file_type": "markdown"},
            )
            all_docs.append(doc)
            console.print(f"  [green]✓[/green] MD: {md_path.name}")
        except Exception as e:
            console.print(f"  [red]✗[/red] {md_path.name}: {e}")

    return all_docs


# ── File-type specific loaders ────────────────────────────────

def _load_pdf(path: Path) -> str:
    """PyMuPDF — faster and more accurate than PyPDFLoader."""
    try:
        import fitz
        doc   = fitz.open(str(path))
        pages = []
        for i, page in enumerate(doc, 1):
            text = page.get_text("text").strip()
            if text:
                pages.append(f"[Page {i}]\n{text}")
        doc.close()
        return "\n\n".join(pages)
    except ImportError:
        # Fallback to LangChain PyPDFLoader if PyMuPDF not installed
        from langchain_community.document_loaders import PyPDFLoader
        pages = PyPDFLoader(str(path)).load()
        return "\n\n".join(p.page_content for p in pages)


def _load_docx(path: Path) -> str:
    from docx import Document as DocxDocument
    doc   = DocxDocument(str(path))
    parts = [p.text.strip() for p in doc.paragraphs if p.text.strip()]
    for table in doc.tables:
        for row in table.rows:
            row_text = " | ".join(c.text.strip() for c in row.cells if c.text.strip())
            if row_text:
                parts.append(row_text)
    return "\n\n".join(parts)


def _load_html(path: Path) -> str:
    from bs4 import BeautifulSoup
    raw  = path.read_bytes()
    soup = BeautifulSoup(raw, "html.parser")
    for tag in soup(["script", "style", "nav", "footer"]):
        tag.decompose()
    return soup.get_text(separator="\n", strip=True)


# ── Step 2: Split ─────────────────────────────────────────────

_nlp = None


def _get_sentencizer():
    """
    Blank spaCy pipeline + rule-based sentencizer only — no trained
    model to download, so this stays fast and light for Docker builds.
    """
    global _nlp
    if _nlp is None:
        _nlp = spacy.blank("en")
        _nlp.add_pipe("sentencizer")
    return _nlp


def split_documents(documents: List[Document]) -> List[Document]:
    """
    Sentence-aware chunking: group whole sentences (via spaCy) into
    chunks up to CHUNK_SIZE chars, carrying the trailing ~CHUNK_OVERLAP
    chars of each chunk into the next so context isn't lost at the cut.
    A single sentence longer than CHUNK_SIZE is kept whole (not split further).
    """
    nlp = _get_sentencizer()
    chunks: List[Document] = []

    for doc in documents:
        sentences = [s.text.strip() for s in nlp(doc.page_content).sents if s.text.strip()]

        current: List[str] = []
        current_len = 0

        def flush():
            text = " ".join(current)
            chunks.append(Document(
                page_content=text,
                metadata={**doc.metadata, "chunk_id": len(chunks), "chunk_size": len(text)},
            ))

        for sentence in sentences:
            if current and current_len + len(sentence) + 1 > CHUNK_SIZE:
                flush()
                overlap: List[str] = []
                overlap_len = 0
                for s in reversed(current):
                    if overlap_len + len(s) > CHUNK_OVERLAP:
                        break
                    overlap.insert(0, s)
                    overlap_len += len(s) + 1
                current, current_len = overlap, overlap_len

            current.append(sentence)
            current_len += len(sentence) + 1

        if current:
            flush()

    console.print(f"\n[cyan]Chunking (spaCy sentence-aware):[/cyan] {len(documents)} docs → {len(chunks)} chunks")
    console.print(f"  Target size: {CHUNK_SIZE} chars | Overlap: {CHUNK_OVERLAP}")
    return chunks


# ── Step 3: Embed + Store ─────────────────────────────────────

def create_vectorstore(
    chunks: List[Document],
    persist_dir: Path,
    reset: bool = False,
) -> Chroma:
    console.print(f"\n[cyan]Loading embedding model: {EMBEDDING_MODEL}[/cyan]")

    embeddings = HuggingFaceEmbeddings(
        model_name=EMBEDDING_MODEL,
        model_kwargs={"device": "cpu"},
        encode_kwargs={"normalize_embeddings": True},
    )

    if reset and persist_dir.exists():
        import shutil
        shutil.rmtree(persist_dir)
        console.print("  [yellow]Cleared existing vector store[/yellow]")
        persist_dir.mkdir(parents=True, exist_ok=True)

    console.print(f"[cyan]Creating vector store at: {persist_dir}[/cyan]")

    with Progress(SpinnerColumn(), TextColumn("[progress.description]{task.description}"), BarColumn(), console=console) as progress:
        task = progress.add_task(f"Embedding {len(chunks)} chunks...", total=None)

        import chromadb
        chroma_client = chromadb.PersistentClient(
            path=str(persist_dir),
            settings=chromadb.Settings(anonymized_telemetry=False),
        )
        vectorstore = Chroma.from_documents(
            documents=chunks,
            embedding=embeddings,
            collection_name=CHROMA_COLLECTION_NAME,
            client=chroma_client,
        )
        progress.update(task, completed=True, description="[green]Embedding complete!")

    console.print(f"  [green]✓[/green] Stored {len(chunks)} chunks in ChromaDB")
    return vectorstore


# ── Step 4: Verify ────────────────────────────────────────────

def verify_vectorstore(vectorstore: Chroma) -> None:
    console.print("\n[cyan]Verifying vector store...[/cyan]")
    try:
        results = vectorstore.similarity_search("company", k=2)
        table = Table(title="Sample Retrieval Test", show_header=True)
        table.add_column("Source", style="cyan", width=30)
        table.add_column("Preview", style="white", width=60)
        for doc in results[:2]:
            source  = doc.metadata.get("source_file", "unknown")
            preview = doc.page_content[:80].replace("\n", " ") + "..."
            table.add_row(source, preview)
        console.print(table)
        console.print("[green]✓ Vector store is working![/green]")
    except Exception as e:
        console.print(f"[red]Verification failed: {e}[/red]")


# ── Main Ingestion ────────────────────────────────────────────

def run_ingestion(
    docs_dir: Optional[Path] = None,
    vectorstore_dir: Optional[Path] = None,
    reset: bool = False,
) -> bool:
    docs_dir        = docs_dir        or DOCUMENTS_DIR
    vectorstore_dir = vectorstore_dir or VECTORSTORE_DIR

    console.print(Panel.fit(
        "[bold cyan]Zensark AI — Document Ingestion v2[/bold cyan]\n"
        "Load → Chunk → Embed → Store in ChromaDB\n"
        "Supports: PDF · DOCX · TXT · HTML · MD",
        border_style="cyan",
    ))

    start_time = time.time()

    documents = load_documents(docs_dir)
    if not documents:
        return False

    chunks = split_documents(documents)
    if not chunks:
        console.print("[red]No chunks created.[/red]")
        return False

    vectorstore = create_vectorstore(chunks, vectorstore_dir, reset=reset)
    verify_vectorstore(vectorstore)

    elapsed = time.time() - start_time
    console.print(Panel.fit(
        f"[bold green]✓ Ingestion Complete![/bold green]\n"
        f"Processed {len(documents)} docs → {len(chunks)} chunks\n"
        f"Time: {elapsed:.1f}s\n\n"
        f"[dim]Now run: uvicorn backend.api:app --reload[/dim]",
        border_style="green",
    ))
    return True


# ── CLI ───────────────────────────────────────────────────────
if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Ingest documents into Zensark AI")
    parser.add_argument("--docs-dir", type=Path, default=DOCUMENTS_DIR)
    parser.add_argument("--reset", action="store_true", help="Rebuild from scratch")
    args = parser.parse_args()
    success = run_ingestion(docs_dir=args.docs_dir, reset=args.reset)
    sys.exit(0 if success else 1)
