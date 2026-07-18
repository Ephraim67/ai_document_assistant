
import io

import pdfplumber

from app.parsers.txt import ParsedBlock


def parse_pdf(raw: bytes) -> list[ParsedBlock]:
    blocks: list[ParsedBlock] = []
    with pdfplumber.open(io.BytesIO(raw)) as pdf:
        for page_number, page in enumerate(pdf.pages, start=1):
            text = (page.extract_text() or "").strip()
            if text:
                blocks.append(ParsedBlock(text=text, page=page_number))
    return blocks