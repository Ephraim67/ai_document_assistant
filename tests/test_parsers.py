"""Unit tests for every parser each against a real file built in memory."""

import base64
import io

import pytest

from app.parsers import PARSERS, ParsedBlock, get_parser

# A 2-page PDF, generated once with reportlab and embedded here
# so the test needs no PDF-creation library at runtime.
TINY_PDF = base64.b64decode(
    "JVBERi0xLjMKJZOMi54gUmVwb3J0TGFiIEdlbmVyYXRlZCBQREYgZG9jdW1lbnQgKG9wZW5zb3VyY2UpCjEgMCBvYmoKPDwKL0YxIDIgMCBSCj4+CmVuZG9iagoyIDAgb2JqCjw8Ci9CYXNlRm9udCAvSGVsdmV0aWNhIC9FbmNvZGluZyAvV2luQW5zaUVuY29kaW5nIC9OYW1lIC9GMSAvU3VidHlwZSAvVHlwZTEgL1R5cGUgL0ZvbnQKPj4KZW5kb2JqCjMgMCBvYmoKPDwKL0NvbnRlbnRzIDggMCBSIC9NZWRpYUJveCBbIDAgMCA1OTUuMjc1NiA4NDEuODg5OCBdIC9QYXJlbnQgNyAwIFIgL1Jlc291cmNlcyA8PAovRm9udCAxIDAgUiAvUHJvY1NldCBbIC9QREYgL1RleHQgL0ltYWdlQiAvSW1hZ2VDIC9JbWFnZUkgXQo+PiAvUm90YXRlIDAgL1RyYW5zIDw8Cgo+PiAKICAvVHlwZSAvUGFnZQo+PgplbmRvYmoKNCAwIG9iago8PAovQ29udGVudHMgOSAwIFIgL01lZGlhQm94IFsgMCAwIDU5NS4yNzU2IDg0MS44ODk4IF0gL1BhcmVudCA3IDAgUiAvUmVzb3VyY2VzIDw8Ci9Gb250IDEgMCBSIC9Qcm9jU2V0IFsgL1BERiAvVGV4dCAvSW1hZ2VCIC9JbWFnZUMgL0ltYWdlSSBdCj4+IC9Sb3RhdGUgMCAvVHJhbnMgPDwKCj4+IAogIC9UeXBlIC9QYWdlCj4+CmVuZG9iago1IDAgb2JqCjw8Ci9QYWdlTW9kZSAvVXNlTm9uZSAvUGFnZXMgNyAwIFIgL1R5cGUgL0NhdGFsb2cKPj4KZW5kb2JqCjYgMCBvYmoKPDwKL0F1dGhvciAoYW5vbnltb3VzKSAvQ3JlYXRpb25EYXRlIChEOjIwMjYwNzE0MTk0MTU4KzAwJzAwJykgL0NyZWF0b3IgKGFub255bW91cykgL0tleXdvcmRzICgpIC9Nb2REYXRlIChEOjIwMjYwNzE0MTk0MTU4KzAwJzAwJykgL1Byb2R1Y2VyIChSZXBvcnRMYWIgUERGIExpYnJhcnkgLSBcKG9wZW5zb3VyY2VcKSkgCiAgL1N1YmplY3QgKHVuc3BlY2lmaWVkKSAvVGl0bGUgKHVudGl0bGVkKSAvVHJhcHBlZCAvRmFsc2UKPj4KZW5kb2JqCjcgMCBvYmoKPDwKL0NvdW50IDIgL0tpZHMgWyAzIDAgUiA0IDAgUiBdIC9UeXBlIC9QYWdlcwo+PgplbmRvYmoKOCAwIG9iago8PAovRmlsdGVyIFsgL0FTQ0lJODVEZWNvZGUgL0ZsYXRlRGVjb2RlIF0gL0xlbmd0aCAxMzIKPj4Kc3RyZWFtCkdhcFFoMEU9RiwwVVxIM1RccE5ZVF5RS2s/dGM+SVAsO1cjVTFeMjNpaFBFTV8/Q1c0S0lTaTw7RDokZTpeRzBDY2ozNjwvJ1VeOTxfK2M2PENrP1VhWS1GYTsoMGFBYWlNWy5sO15BSFg9VnJPPCFeVEQjZ2leQVR0Z2czRHJNXkB+PmVuZHN0cmVhbQplbmRvYmoKOSAwIG9iago8PAovRmlsdGVyIFsgL0FTQ0lJODVEZWNvZGUgL0ZsYXRlRGVjb2RlIF0gL0xlbmd0aCAxMjkKPj4Kc3RyZWFtCkdhcFFoMEU9RiwwVVxIM1RccE5ZVF5RS2s/dGM+SVAsO1cjVTFeMjNpaFBFTV8/Q1c0S0lTaTw7RDokZTpeRzBDY2o3cTwvMUFUYDkzM041YllCYGowTihGay9eRFI1L006J3A4WlhKb2RvNlVwO0AoWU9rdVpkRSEhIWNRNzB+PmVuZHN0cmVhbQplbmRvYmoKeHJlZgowIDEwCjAwMDAwMDAwMDAgNjU1MzUgZiAKMDAwMDAwMDA2MSAwMDAwMCBuIAowMDAwMDAwMDkyIDAwMDAwIG4gCjAwMDAwMDAxOTkgMDAwMDAgbiAKMDAwMDAwMDQwMiAwMDAwMCBuIAowMDAwMDAwNjA1IDAwMDAwIG4gCjAwMDAwMDA2NzMgMDAwMDAgbiAKMDAwMDAwMDkzNCAwMDAwMCBuIAowMDAwMDAwOTk5IDAwMDAwIG4gCjAwMDAwMDEyMjEgMDAwMDAgbiAKdHJhaWxlcgo8PAovSUQgCls8YTFlOGQxYTQ0ZDMwZGE1MjNkMWEwZmFjN2JjZTIzNzY+PGExZThkMWE0NGQzMGRhNTIzZDFhMGZhYzdiY2UyMzc2Pl0KJSBSZXBvcnRMYWIgZ2VuZXJhdGVkIFBERiBkb2N1bWVudCAtLSBkaWdlc3QgKG9wZW5zb3VyY2UpCgovSW5mbyA2IDAgUgovUm9vdCA1IDAgUgovU2l6ZSAxMAo+PgpzdGFydHhyZWYKMTQ0MAolJUVPRgo="
)


class TestRegistry:
    def test_all_six_formats_registered(self):
        assert set(PARSERS) == {".txt", ".md", ".pdf", ".docx", ".pptx", ".csv"}

    def test_lookup_is_case_insensitive(self):
        assert get_parser(".TXT") is PARSERS[".txt"]

    def test_unknown_extension_raises(self):
        with pytest.raises(ValueError):
            get_parser(".exe")


class TestTxt:
    def test_basic(self):
        blocks = get_parser(".txt")(b"Hello DocAssist")
        assert blocks == [ParsedBlock(text="Hello DocAssist", page=None)]

    def test_empty_file_gives_no_blocks(self):
        assert get_parser(".txt")(b"   ") == []

    def test_invalid_utf8_does_not_crash(self):
        blocks = get_parser(".txt")(b"ok \xff\xfe bytes")
        assert len(blocks) == 1


class TestMd:
    def test_splits_on_headings(self):
        raw = b"# Intro\nWelcome.\n\n## Setup\nRun install."
        blocks = get_parser(".md")(raw)
        assert len(blocks) == 2
        assert blocks[0].text.startswith("# Intro")

    def test_hash_inside_code_fence_is_not_a_heading(self):
        raw = b"# Real\ntext\n```bash\n# not a heading\n```\nmore"
        blocks = get_parser(".md")(raw)
        assert len(blocks) == 1


class TestPdf:
    def test_extracts_text_per_page(self):
        blocks = get_parser(".pdf")(TINY_PDF)
        assert [b.page for b in blocks] == [1, 2]
        assert "14 days" in blocks[0].text
        assert "2 business days" in blocks[1].text


class TestDocx:
    def _build(self) -> bytes:
        from docx import Document
        d = Document()
        d.add_heading("Refund Policy", level=1)
        d.add_paragraph("Refunds within 14 days.")
        d.add_heading("Shipping", level=1)
        d.add_paragraph("Ships in 2 days.")
        t = d.add_table(rows=1, cols=2)
        t.rows[0].cells[0].text = "Region"
        t.rows[0].cells[1].text = "Fee"
        buf = io.BytesIO()
        d.save(buf)
        return buf.getvalue()

    def test_sections_split_at_headings_and_table_serialized(self):
        blocks = get_parser(".docx")(self._build())
        assert blocks[0].text.startswith("Refund Policy")
        assert blocks[1].text.startswith("Shipping")
        assert "Region | Fee" in blocks[-1].text


class TestPptx:
    def _build(self) -> bytes:
        from pptx import Presentation
        p = Presentation()
        s = p.slides.add_slide(p.slide_layouts[1])
        s.shapes.title.text = "Q3 Results"
        s.placeholders[1].text = "Revenue grew"
        s.notes_slide.notes_text_frame.text = "Lagos expansion"
        buf = io.BytesIO()
        p.save(buf)
        return buf.getvalue()

    def test_slide_number_and_notes_captured(self):
        blocks = get_parser(".pptx")(self._build())
        assert blocks[0].page == 1
        assert "Q3 Results" in blocks[0].text
        assert "Speaker notes: Lagos expansion" in blocks[0].text


class TestCsv:
    def test_rows_serialized_with_headers(self):
        raw = b"city,revenue\nLagos,4500\nAbuja,3200"
        blocks = get_parser(".csv")(raw)
        assert "city: Lagos, revenue: 4500" in blocks[0].text
        assert blocks[0].page == 2

    def test_excel_bom_is_stripped(self):
        raw = "\ufeffname\nAda".encode("utf-8")
        blocks = get_parser(".csv")(raw)
        assert "name: Ada" in blocks[0].text

    def test_empty_file(self):
        assert get_parser(".csv")(b"") == []