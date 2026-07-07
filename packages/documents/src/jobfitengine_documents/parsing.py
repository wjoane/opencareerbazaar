"""Resume file parsing: raw bytes in, plain text out.

Deliberately layout-blind (pypdf / python-docx text extraction only): the
LLM downstream recovers structure from text. Scanned or image-only PDFs
have no extractable text and are rejected with ``no_extractable_text``
rather than OCR'd. Reason codes are stable strings stored on the resume
row and shown to the user.
"""

from __future__ import annotations

from io import BytesIO

from docx import Document
from pypdf import PdfReader

PDF_CONTENT_TYPE = "application/pdf"
DOCX_CONTENT_TYPE = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"

REASON_CORRUPT = "corrupt_file"
REASON_ENCRYPTED = "encrypted_pdf"
REASON_NO_TEXT = "no_extractable_text"


class ResumeParseError(Exception):
    """Parse failure with a stable, user-presentable reason code."""

    def __init__(self, reason: str, message: str) -> None:
        super().__init__(message)
        self.reason = reason


def parse_resume(content_type: str, data: bytes) -> str:
    """Extract plain text; raise ``ValueError`` for unsupported content types."""
    parser = _PARSERS.get(content_type)
    if parser is None:
        raise ValueError(f"unsupported content type: {content_type!r}")
    text = parser(data)
    if not text.strip():
        raise ResumeParseError(REASON_NO_TEXT, "no extractable text (scanned or empty document)")
    return text


def supported_content_types() -> tuple[str, ...]:
    return tuple(_PARSERS)


def _parse_pdf(data: bytes) -> str:
    try:
        reader = PdfReader(BytesIO(data))
        if reader.is_encrypted:
            raise ResumeParseError(REASON_ENCRYPTED, "encrypted PDFs are not supported")
        pages = [page.extract_text() or "" for page in reader.pages]
    except ResumeParseError:
        raise
    except Exception as exc:
        raise ResumeParseError(REASON_CORRUPT, "file could not be read as a PDF") from exc
    return "\n".join(pages)


def _parse_docx(data: bytes) -> str:
    try:
        document = Document(BytesIO(data))
        blocks = [paragraph.text for paragraph in document.paragraphs]
        for table in document.tables:
            for row in table.rows:
                blocks.extend(cell.text for cell in row.cells)
    except Exception as exc:
        raise ResumeParseError(REASON_CORRUPT, "file could not be read as a DOCX") from exc
    return "\n".join(blocks)


_PARSERS = {PDF_CONTENT_TYPE: _parse_pdf, DOCX_CONTENT_TYPE: _parse_docx}

__all__ = [
    "DOCX_CONTENT_TYPE",
    "PDF_CONTENT_TYPE",
    "REASON_CORRUPT",
    "REASON_ENCRYPTED",
    "REASON_NO_TEXT",
    "ResumeParseError",
    "parse_resume",
    "supported_content_types",
]
