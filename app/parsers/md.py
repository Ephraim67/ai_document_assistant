
import re

from app.parsers.txt import ParsedBlock

HEADING = re.compile(r"^#{1,6}\s+\S")


def parse_md(raw: bytes) -> list[ParsedBlock]:
    text = raw.decode("utf-8", errors="replace")

    blocks: list[ParsedBlock] = []
    current: list[str] = []
    in_fence = False

    def flush():
        section = "\n".join(current).strip()
        if section:
            blocks.append(ParsedBlock(text=section))
        current.clear()

    for line in text.splitlines():
        if line.lstrip().startswith("```"):
            in_fence = not in_fence
            current.append(line)
            continue
        if not in_fence and HEADING.match(line):
            flush()
        current.append(line)
    flush()

    return blocks