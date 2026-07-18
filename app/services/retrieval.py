
import uuid
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Chunk, Document, DocumentStatus

DEFAULT_TOP_K = 5


@dataclass
class RetrievedChunk:
    chunk_id: uuid.UUID
    document_id: uuid.UUID
    filename: str
    position: int
    page: int | None
    content: str
    similarity: float


async def retrieve_chunks(
    db: AsyncSession,
    owner_id: uuid.UUID,
    query_vector: list[float],
    top_k: int = DEFAULT_TOP_K,
    document_id: uuid.UUID | None = None,
) -> list[RetrievedChunk]:
    distance = Chunk.embedding.cosine_distance(query_vector)

    stmt = (
        select(Chunk, Document.filename, distance.label("distance"))
        .join(Document, Document.id == Chunk.document_id)
        .where(
            Document.owner_id == owner_id,
            Document.status == DocumentStatus.ready,
            Chunk.embedding.is_not(None),
        )
        .order_by(distance)
        .limit(top_k)
    )
    if document_id is not None:
        stmt = stmt.where(Chunk.document_id == document_id)

    result = await db.execute(stmt)

    return [
        RetrievedChunk(
            chunk_id=chunk.id,
            document_id=chunk.document_id,
            filename=filename,
            position=chunk.position,
            page=chunk.page,
            content=chunk.content,
            similarity=round(1.0 - dist, 4),
        )
        for chunk, filename, dist in result.all()
    ]