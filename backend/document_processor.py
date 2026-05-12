# ============================================================
# document_processor.py - Multi-Format Document Text Extractor
#
# Supports:
#   PDF   → PyMuPDF (fitz) — fast, text + layout aware
#   DOCX  → python-docx    — paragraphs + tables
#   DOC   → python-docx fallback (graceful error for true .doc)
#   TXT   → direct UTF-8 read
#   HTML  → BeautifulSoup  — strips tags, returns clean text
#   MD    → direct UTF-8 read (markdown stays as-is)
#
# Each extractor returns plain text ready for chunking.
# ============================================================

import io
from pathlib import Path
from typing import Tuple

from rich.console import Console

console = Console()

# ── Allowed extensions & display labels ──────────────────────
ALLOWED_EXTENSIONS = {".pdf", ".docx", ".doc", ".txt", ".html", ".htm", ".md"}
MAX_UPLOAD_FILES   = 5   # Hard cap per request
MAX_FILE_SIZE_MB   = 20  # Per-file size limit


def is_allowed_extension(filename: str) -> bool:
    return Path(filename).suffix.lower() in ALLOWED_EXTENSIONS


def extract_text_from_bytes(file_bytes: bytes, filename: str) -> Tuple[str, str]:
    """
    Extract plain text from raw file bytes.

    Parameters
    ----------
    file_bytes : raw content of the uploaded file
    filename   : original filename — used to determine file type

    Returns
    -------
    (text, file_type_label)  e.g.  ("Hello world…", "pdf")

    Raises
    ------
    ValueError  if the extension is unsupported
    RuntimeError if extraction fails
    """
    suffix = Path(filename).suffix.lower()

    if suffix == ".pdf":
        return _extract_pdf(file_bytes, filename), "pdf"

    elif suffix in (".docx", ".doc"):
        return _extract_docx(file_bytes, filename, suffix), "docx"

    elif suffix == ".txt":
        return _extract_txt(file_bytes, filename), "txt"

    elif suffix in (".html", ".htm"):
        return _extract_html(file_bytes, filename), "html"

    elif suffix == ".md":
        return _extract_txt(file_bytes, filename), "markdown"

    else:
        raise ValueError(
            f"Unsupported file type '{suffix}'. "
            f"Allowed: {', '.join(sorted(ALLOWED_EXTENSIONS))}"
        )


# ── Individual extractors ─────────────────────────────────────

def _extract_pdf(file_bytes: bytes, filename: str) -> str:
    """
    PyMuPDF extraction — significantly faster than PyPDF.
    Handles text-layer PDFs and extracts per-page with page breaks.
    """
    try:
        import fitz  # PyMuPDF

        doc = fitz.open(stream=file_bytes, filetype="pdf")
        pages_text = []

        for page_num, page in enumerate(doc, 1):
            text = page.get_text("text")   # plain text, layout-aware
            if text.strip():
                pages_text.append(f"[Page {page_num}]\n{text.strip()}")

        doc.close()

        if not pages_text:
            return ""

        return "\n\n".join(pages_text)

    except ImportError:
        raise RuntimeError(
            "PyMuPDF not installed. Run: pip install pymupdf"
        )
    except Exception as e:
        raise RuntimeError(f"PDF extraction failed for '{filename}': {e}")


def _extract_docx(file_bytes: bytes, filename: str, suffix: str) -> str:
    """
    python-docx extraction. Works for .docx files.
    For legacy .doc (binary Word 97-2003), raises a clear error.
    """
    if suffix == ".doc":
        raise ValueError(
            f"Legacy .doc format is not supported for '{filename}'. "
            "Please save as .docx and re-upload."
        )

    try:
        from docx import Document as DocxDocument

        doc     = DocxDocument(io.BytesIO(file_bytes))
        parts   = []

        # Paragraphs
        for para in doc.paragraphs:
            if para.text.strip():
                parts.append(para.text.strip())

        # Tables (flatten to readable text)
        for table in doc.tables:
            for row in table.rows:
                row_text = " | ".join(
                    cell.text.strip() for cell in row.cells if cell.text.strip()
                )
                if row_text:
                    parts.append(row_text)

        return "\n\n".join(parts)

    except ImportError:
        raise RuntimeError(
            "python-docx not installed. Run: pip install python-docx"
        )
    except Exception as e:
        raise RuntimeError(f"DOCX extraction failed for '{filename}': {e}")


def _extract_txt(file_bytes: bytes, filename: str) -> str:
    """UTF-8 text read with latin-1 fallback."""
    try:
        return file_bytes.decode("utf-8")
    except UnicodeDecodeError:
        try:
            return file_bytes.decode("latin-1")
        except Exception as e:
            raise RuntimeError(f"Text decode failed for '{filename}': {e}")


def _extract_html(file_bytes: bytes, filename: str) -> str:
    """
    BeautifulSoup extraction — strips all HTML tags cleanly.
    Removes <script> and <style> blocks before extracting.
    """
    try:
        from bs4 import BeautifulSoup

        soup = BeautifulSoup(file_bytes, "html.parser")

        # Remove noise elements
        for tag in soup(["script", "style", "nav", "header", "footer", "noscript"]):
            tag.decompose()

        # Get clean text with line breaks
        text = soup.get_text(separator="\n", strip=True)

        # Collapse excessive blank lines
        lines       = text.splitlines()
        clean_lines = []
        blank_count = 0
        for line in lines:
            if line.strip():
                clean_lines.append(line)
                blank_count = 0
            else:
                blank_count += 1
                if blank_count <= 1:          # allow max 1 blank line
                    clean_lines.append("")

        return "\n".join(clean_lines)

    except ImportError:
        raise RuntimeError(
            "BeautifulSoup not installed. Run: pip install beautifulsoup4"
        )
    except Exception as e:
        raise RuntimeError(f"HTML extraction failed for '{filename}': {e}")
