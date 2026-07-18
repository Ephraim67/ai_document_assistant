
from dataclasses import dataclass

from app.parsers import ParsedBlock

CHUNK_SIZE_WORDS = 350
OVERLAP_WORDS = 50


@dataclass
class ChunkData:
    position: int
    content: str
    page: int | None = None


def chunk_text(
    text: str,
    chunk_size: int = CHUNK_SIZE_WORDS,
    overlap: int = OVERLAP_WORDS,
) -> list[str]:
    """Split one text into overlapping word-window chunks."""
    if overlap >= chunk_size:
        raise ValueError("overlap must be smaller than chunk_size")

    words = text.split()
    if not words:
        return []
    if len(words) <= chunk_size:
        return [" ".join(words)]

    step = chunk_size - overlap
    chunks: list[str] = []
    for start in range(0, len(words), step):
        window = words[start : start + chunk_size]
        chunks.append(" ".join(window))
        if start + chunk_size >= len(words):
            break
    return chunks


def chunk_blocks(blocks: list[ParsedBlock]) -> list[ChunkData]:
    """Chunk every parsed block, keeping page metadata and global order."""
    out: list[ChunkData] = []
    position = 0
    for block in blocks:
        for piece in chunk_text(block.text):
            out.append(ChunkData(position=position, content=piece, page=block.page))
            position += 1
    return out