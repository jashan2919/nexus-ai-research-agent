"""Document text extraction for PDF, DOCX and TXT, plus content-based file validation.

Extraction returns one ``PageText`` per logical page so that citations can point at
real page numbers. DOCX has no fixed pagination; explicit page breaks are honoured
and otherwise the document is treated as page 1..N using rendered page-break hints.
"""

from __future__ import annotations

import logging
import zipfile
from dataclasses import dataclass
from pathlib import Path

from app.core.errors import DocumentProcessingError, UnsupportedMediaTypeError

logger = logging.getLogger(__name__)

# DOCX limits, checked on the zip directory before anything is decompressed. python-docx parses every
# XML part into an lxml tree at roughly 15x the XML's size, so the XML budget bounds worker memory
# (about 250 MB at the limit). Text-heavy documents of several hundred pages stay well under it.
MAX_DOCX_XML_BYTES = 16 * 1024 * 1024
MAX_DOCX_TOTAL_BYTES = 100 * 1024 * 1024  # images and other binary parts are held in memory as-is

SUPPORTED_TYPES: dict[str, str] = {
    "pdf": "application/pdf",
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "txt": "text/plain",
}


@dataclass(frozen=True)
class PageText:
    page_number: int  # 1-based
    text: str


@dataclass(frozen=True)
class ExtractedDocument:
    pages: list[PageText]
    title: str | None = None

    @property
    def page_count(self) -> int:
        return len(self.pages)


def detect_file_type(filename: str, head: bytes) -> str:
    """Validate a file by extension *and* content signature. Returns the canonical type."""
    ext = Path(filename).suffix.lower().lstrip(".")
    if ext not in SUPPORTED_TYPES:
        raise UnsupportedMediaTypeError(
            f"Unsupported file type '.{ext or '?'}'. Allowed: {', '.join(sorted(SUPPORTED_TYPES))}"
        )
    if ext == "pdf" and not head.lstrip()[:5].startswith(b"%PDF-"):
        raise UnsupportedMediaTypeError("File content is not a valid PDF")
    if ext == "docx" and not head.startswith(b"PK\x03\x04"):
        raise UnsupportedMediaTypeError("File content is not a valid DOCX (Office Open XML) document")
    if ext == "txt" and _looks_binary(head):
        raise UnsupportedMediaTypeError("File appears to be binary, not plain text")
    return ext


def _looks_binary(sample: bytes) -> bool:
    if not sample:
        return False
    if sample.startswith((b"\xff\xfe", b"\xfe\xff", b"\xef\xbb\xbf")):
        return False  # UTF BOMs
    if b"\x00" in sample:
        return True
    control = sum(1 for b in sample if b < 32 and b not in (9, 10, 12, 13))
    return control / len(sample) > 0.05


def extract(path: Path, file_type: str) -> ExtractedDocument:
    try:
        if file_type == "pdf":
            return _extract_pdf(path)
        if file_type == "docx":
            return _extract_docx(path)
        if file_type == "txt":
            return _extract_txt(path)
    except DocumentProcessingError:
        raise
    except Exception as exc:
        logger.warning("extraction_failed", extra={"file_type": file_type, "error_type": type(exc).__name__})
        raise DocumentProcessingError(f"Could not read {file_type.upper()} file: {type(exc).__name__}") from exc
    raise UnsupportedMediaTypeError(f"Unsupported file type: {file_type}")


def _extract_pdf(path: Path) -> ExtractedDocument:
    from pypdf import PdfReader

    reader = PdfReader(str(path))
    if reader.is_encrypted:
        try:
            if not reader.decrypt(""):
                raise DocumentProcessingError("PDF is password protected")
        except DocumentProcessingError:
            raise
        except Exception as exc:
            raise DocumentProcessingError("PDF is encrypted and cannot be read") from exc
    pages: list[PageText] = []
    for index, page in enumerate(reader.pages, start=1):
        try:
            text = page.extract_text() or ""
        except Exception:  # noqa: BLE001 - one bad page must not fail the whole document
            logger.warning("pdf_page_extraction_failed", extra={"page": index})
            text = ""
        pages.append(PageText(index, text))
    title = None
    try:
        if reader.metadata and reader.metadata.title:
            title = str(reader.metadata.title).strip() or None
    except Exception:  # noqa: BLE001
        title = None
    if not any(p.text.strip() for p in pages):
        raise DocumentProcessingError(
            "No extractable text found in PDF (it may be scanned images; OCR is not supported)"
        )
    return ExtractedDocument(pages, title)


def _extract_docx(path: Path) -> ExtractedDocument:
    import docx
    from docx.oxml.ns import qn

    with zipfile.ZipFile(path) as zf:
        if "word/document.xml" not in zf.namelist():
            raise DocumentProcessingError("DOCX archive is missing word/document.xml")
        entries = zf.infolist()
        xml_bytes = sum(i.file_size for i in entries if i.filename.lower().endswith((".xml", ".rels")))
        if xml_bytes > MAX_DOCX_XML_BYTES or sum(i.file_size for i in entries) > MAX_DOCX_TOTAL_BYTES:
            raise DocumentProcessingError("DOCX expands to an unreasonable size")

    document = docx.Document(str(path))
    pages: list[list[str]] = [[]]
    # True while the current page was opened by a hard break and has had no content yet. Word also marks
    # where it rendered that same break (w:lastRenderedPageBreak in the next paragraph), which must not
    # open a second page. A further hard break, though, is a real blank page and is kept.
    opened_by_break = False
    body = document.element.body
    for block in body.iterchildren():
        tag = block.tag
        if tag == qn("w:p"):
            text = "".join(node.text or "" for node in block.iter(qn("w:t")))
            style = block.find(f"{qn('w:pPr')}/{qn('w:pStyle')}")
            style_name = style.get(qn("w:val")) if style is not None else ""
            # Word records where it last rendered a page break: the paragraph starts a new page.
            if any(True for _ in block.iter(qn("w:lastRenderedPageBreak"))) and not opened_by_break and pages[-1]:
                pages.append([])
            if text.strip():
                if style_name and style_name.lower().startswith(("heading", "title")):
                    text = "\n" + text.strip() + "\n"
                pages[-1].append(text)
                opened_by_break = False
            # An explicit (hard) page break ends the current page, even an empty one.
            if any(br.get(qn("w:type")) == "page" for br in block.iter(qn("w:br"))):
                pages.append([])
                opened_by_break = True
        elif tag == qn("w:tbl"):
            for row in block.iter(qn("w:tr")):
                cells = ["".join(t.text or "" for t in cell.iter(qn("w:t"))).strip() for cell in row.iter(qn("w:tc"))]
                if any(cells):
                    pages[-1].append(" | ".join(cells))
                    opened_by_break = False
    while len(pages) > 1 and not pages[-1]:  # a break at the very end opens no real page
        pages.pop()
    # Blank pages stay in the list, so every later page keeps its real number.
    page_texts = [PageText(i, "\n".join(p)) for i, p in enumerate(pages, start=1)]
    title = (document.core_properties.title or "").strip() or None
    if not any(p.text.strip() for p in page_texts):
        raise DocumentProcessingError("DOCX contains no text")
    return ExtractedDocument(page_texts, title)


def _extract_txt(path: Path) -> ExtractedDocument:
    raw = path.read_bytes()
    text = _decode_text(raw)
    if not text.strip():
        raise DocumentProcessingError("Text file is empty")
    # Form feeds are the conventional page separator in plain text.
    pages = [PageText(i, chunk) for i, chunk in enumerate(text.split("\f"), start=1)]
    return ExtractedDocument(pages, None)


def _decode_text(raw: bytes) -> str:
    if raw.startswith(b"\xef\xbb\xbf"):
        return raw[3:].decode("utf-8", errors="replace")
    if raw.startswith((b"\xff\xfe", b"\xfe\xff")):
        return raw.decode("utf-16", errors="replace")
    for encoding in ("utf-8", "cp1252"):
        try:
            return raw.decode(encoding)
        except UnicodeDecodeError:
            continue
    return raw.decode("latin-1", errors="replace")


def extract_bytes(data: bytes, filename: str) -> ExtractedDocument:
    """Convenience wrapper used by tests and the evaluation harness."""
    import tempfile

    file_type = detect_file_type(filename, data[:2048])
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / f"doc.{file_type}"
        path.write_bytes(data)
        return extract(path, file_type)


__all__ = ["SUPPORTED_TYPES", "ExtractedDocument", "PageText", "detect_file_type", "extract", "extract_bytes"]
