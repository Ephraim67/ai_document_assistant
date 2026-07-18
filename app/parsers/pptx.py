
import io

from pptx import Presentation

from app.parsers.txt import ParsedBlock


def parse_pptx(raw: bytes) -> list[ParsedBlock]:
    prs = Presentation(io.BytesIO(raw))
    blocks: list[ParsedBlock] = []

    for slide_number, slide in enumerate(prs.slides, start=1):
        parts: list[str] = []

        for shape in slide.shapes:
            if shape.has_text_frame:
                text = shape.text_frame.text.strip()
                if text:
                    parts.append(text)
            if getattr(shape, "has_table", False) and shape.has_table:
                for row in shape.table.rows:
                    cells = [c.text.strip() for c in row.cells]
                    if any(cells):
                        parts.append(" | ".join(cells))

        if slide.has_notes_slide:
            notes = slide.notes_slide.notes_text_frame.text.strip()
            if notes:
                parts.append(f"Speaker notes: {notes}")

        if parts:
            blocks.append(ParsedBlock(text="\n".join(parts), page=slide_number))

    return blocks