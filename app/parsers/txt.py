from dataclasses import dataclass


@dataclass
class ParsedBlock:
    text: str
    page: int | None = None


def parse_txt(raw: bytes) -> list[ParsedBlock]:
    text = raw.decode("utf-8", errors="replace").strip()
    if not text:
        return []
    return [ParsedBlock(text=text)]