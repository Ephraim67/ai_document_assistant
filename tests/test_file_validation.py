"""Tests for app/services/file_validation.py real files vs. adversarial fakes."""

import io

import pytest

from app.services.file_validation import FormatMismatchError, validate_file_content

from reportlab.pdfgen import canvas


def _real_pdf() -> bytes:
    buf = io.BytesIO()
    c = canvas.Canvas(buf)
    c.drawString(72, 750, "hello")
    c.showPage()
    c.save()
    return buf.getvalue()


def _real_docx() -> bytes:
    from docx import Document
    d = Document()
    d.add_paragraph("hello")
    buf = io.BytesIO()
    d.save(buf)
    return buf.getvalue()


def _real_pptx() -> bytes:
    from pptx import Presentation
    p = Presentation()
    s = p.slides.add_slide(p.slide_layouts[1])
    s.shapes.title.text = "hello"
    buf = io.BytesIO()
    p.save(buf)
    return buf.getvalue()


class TestGenuineFilesAccepted:
    def test_real_pdf(self):
        validate_file_content(".pdf", _real_pdf())

    def test_real_docx(self):
        validate_file_content(".docx", _real_docx())

    def test_real_pptx(self):
        validate_file_content(".pptx", _real_pptx())

    def test_real_txt(self):
        validate_file_content(".txt", b"Plain text content here.")

    def test_real_csv(self):
        validate_file_content(".csv", b"city,revenue\nLagos,4500\n")

    def test_real_md(self):
        validate_file_content(".md", b"# Heading\nSome text.")


class TestMismatchedContentRejected:
    def test_exe_renamed_to_pdf(self):
        with pytest.raises(FormatMismatchError):
            validate_file_content(".pdf", b"MZ\x90\x00this-is-an-exe-header")

    def test_plain_text_renamed_to_pdf(self):
        with pytest.raises(FormatMismatchError):
            validate_file_content(".pdf", b"just plain text, not a pdf")

    def test_pptx_renamed_to_docx(self):
        """Both are zip files -- the naive 'is it a zip' check would
        wrongly accept this. We check the INTERNAL structure instead.
        """
        with pytest.raises(FormatMismatchError):
            validate_file_content(".docx", _real_pptx())

    def test_docx_renamed_to_pptx(self):
        with pytest.raises(FormatMismatchError):
            validate_file_content(".pptx", _real_docx())

    def test_corrupted_zip_claiming_docx(self):
        with pytest.raises(FormatMismatchError):
            validate_file_content(".docx", b"PK\x03\x04not-a-real-zip-body")

    def test_binary_garbage_renamed_to_txt(self):
        with pytest.raises(FormatMismatchError):
            validate_file_content(".txt", b"\x00\x01\x02\xff\xfe\x00\x00binary")

    def test_empty_file_rejected_for_every_format(self):
        for ext in (".pdf", ".docx", ".pptx", ".txt", ".md", ".csv"):
            with pytest.raises(FormatMismatchError):
                validate_file_content(ext, b"")