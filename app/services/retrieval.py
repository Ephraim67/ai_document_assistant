

import uuid
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.models import Chunk, Document, DocumentStatus

settings = get_settings()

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
    owner_id,
    query_vector,
    top_k: int = DEFAULT_TOP_K,
    document_id=None,
    embedding_model: str | None = None,
    min_similarity: float | None = None,
):
    
    active_model = embedding_model or settings.embedding_model
    threshold = settings.similarity_threshold if min_similarity is None else min_similarity
    # similarity = 1 - distance, so "similarity >= threshold" is
    # "distance <= 1 - threshold".
    max_distance = 1.0 - threshold

    distance = Chunk.embedding.cosine_distance(query_vector)

    stmt = (
        select(Chunk, Document.filename, distance.label("distance"))
        .join(Document, Document.id == Chunk.document_id)
        .where(
            Document.owner_id == owner_id,
            Document.status == DocumentStatus.ready,
            Chunk.embedding.is_not(None),
            Chunk.embedding_model == active_model,
            distance <= max_distance,
        )
        .order_by(distance)
        .limit(top_k)
    )
    if document_id is not None:
        stmt = stmt.where(Chunk.document_id == document_id)

    result = await db.execute(stmt)
    return [
        RetrievedChunk(
            chunk.id, chunk.document_id, filename, chunk.position,
            chunk.page, chunk.content, round(1.0 - dist, 4),
        )
        for chunk, filename, dist in result.all()
    ]


async def count_stale_chunks(db: AsyncSession, owner_id) -> dict[str, int]:
    """Operational helper: how many of this user's chunks were embedded
    with a model OTHER than the current one (or have no model tag at
    all). Useful for a maintenance endpoint/script after changing
    EMBEDDING_MODEL, to see how much needs re-ingesting.
    """
    from sqlalchemy import func

    stmt = (
        select(Chunk.embedding_model, func.count())
        .join(Document, Document.id == Chunk.document_id)
        .where(Document.owner_id == owner_id)
        .group_by(Chunk.embedding_model)
    )
    result = await db.execute(stmt)
    return {(model or "(untagged/legacy)"): count for model, count in result.all()}