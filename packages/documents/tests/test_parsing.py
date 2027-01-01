import pytest

from fixtures import docx_with_text, encrypted_pdf, pdf_with_text, pdf_without_text
from opencareerbazaar_documents import (
    DOCX_CONTENT_TYPE,
    PDF_CONTENT_TYPE,
    ResumeParseError,
    parse_resume,
    supported_content_types,
)


def test_parses_pdf_text() -> None:
    text = parse_resume(PDF_CONTENT_TYPE, pdf_with_text("Jane Doe Senior Engineer"))
    assert "Jane Doe" in text


def test_parses_docx_paragraphs() -> None:
    data = docx_with_text(["Jane Doe", "Senior Engineer at Acme"])
    text = parse_resume(DOCX_CONTENT_TYPE, data)
    assert "Jane Doe" in text and "Acme" in text


def test_unsupported_content_type_raises_value_error() -> None:
    with pytest.raises(ValueError):
        parse_resume("text/plain", b"hello")


def test_corrupt_pdf() -> None:
    with pytest.raises(ResumeParseError) as excinfo:
        parse_resume(PDF_CONTENT_TYPE, b"definitely not a pdf")
    assert excinfo.value.reason == "corrupt_file"


def test_corrupt_docx() -> None:
    with pytest.raises(ResumeParseError) as excinfo:
        parse_resume(DOCX_CONTENT_TYPE, b"definitely not a zip")
    assert excinfo.value.reason == "corrupt_file"


def test_encrypted_pdf_rejected() -> None:
    with pytest.raises(ResumeParseError) as excinfo:
        parse_resume(PDF_CONTENT_TYPE, encrypted_pdf())
    assert excinfo.value.reason == "encrypted_pdf"


def test_textless_pdf_rejected() -> None:
    with pytest.raises(ResumeParseError) as excinfo:
        parse_resume(PDF_CONTENT_TYPE, pdf_without_text())
    assert excinfo.value.reason == "no_extractable_text"


def test_supported_content_types() -> None:
    assert set(supported_content_types()) == {PDF_CONTENT_TYPE, DOCX_CONTENT_TYPE}
