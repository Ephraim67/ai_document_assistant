
import io

from docx import Document as DocxDocument

from app.parsers.txt import ParsedBlock


def parse_docx(raw: bytes) -> list[ParsedBlock]:
    doc = DocxDocument(io.BytesIO(raw))

    blocks: list[ParsedBlock] = []
    current: list[str] = []

    def flush():
        if current:
            text = "\n".join(current).strip()
            if text:
                blocks.append(ParsedBlock(text=text))
            current.clear()

    for para in doc.paragraphs:
        text = para.text.strip()
        if not text:
            continue
        style = (para.style.name or "") if para.style else ""
        if style.startswith("Heading"):
            flush()          # close the previous section
            current.append(text)  # heading leads the new one
        else:
            current.append(text)
    flush()

    # Tables come after body text as their own blocks
    for table in doc.tables:
        rows = []
        for row in table.rows:
            cells = [c.text.strip() for c in row.cells]
            if any(cells):
                rows.append(" | ".join(cells))
        if rows:
            blocks.append(ParsedBlock(text="\n".join(rows)))

    return blocks