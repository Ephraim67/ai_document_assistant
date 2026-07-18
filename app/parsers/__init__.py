"""Parser registry — complete as of Step 6.

Each parser: (raw: bytes) -> list[ParsedBlock]
`page` semantics per format:
    pdf  -> page number
    pptx -> slide number
    csv  -> starting row number of the block
    docx/md/txt -> None (no stable page concept)
"""

from app.parsers.csv import parse_csv
from app.parsers.docx import parse_docx
from app.parsers.md import parse_md
from app.parsers.pdf import parse_pdf
from app.parsers.pptx import parse_pptx
from app.parsers.txt import ParsedBlock, parse_txt

PARSERS = {
    ".txt": parse_txt,
    ".md": parse_md,
    ".pdf": parse_pdf,
    ".docx": parse_docx,
    ".pptx": parse_pptx,
    ".csv": parse_csv,
}


def get_parser(extension: str):
    parser = PARSERS.get(extension.lower())
    if parser is None:
        raise ValueError(f"No parser registered for '{extension}'")
    return parser


__all__ = ["PARSERS", "get_parser", "ParsedBlock"]