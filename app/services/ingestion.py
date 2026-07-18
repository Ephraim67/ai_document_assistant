
import logging

from fastapi.concurrency import run_in_threadpool
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Chunk, Document, DocumentStatus
from app.parsers import get_parser
from app.services.chunking import chunk_blocks
from app.services.embeddings import embed_texts
from app.storage import download_bytes

logger = logging.getLogger(__name__)


def _extension(filename: str) -> str:
    return "." + filename.rsplit(".", 1)[-1].lower() if "." in filename else ""


async def ingest_document(doc: Document, db: AsyncSession) -> None:
    """Parse, chunk, embed, and store a document's content."""
    try:
        # Pull the raw bytes back out of MinIO (sync client -> threadpool)
        raw = await run_in_threadpool(download_bytes, doc.storage_key)

        # Parse to text blocks
        parser = get_parser(_extension(doc.filename))
        blocks = parser(raw)
        if not blocks:
            raise ValueError("Document contains no extractable text")

        # Chunk
        chunks = chunk_blocks(blocks)
        if not chunks:
            raise ValueError("Chunking produced no output")

        # Embed (batched API calls)
        vectors = await embed_texts([c.content for c in chunks])

        # Store chunk rows
        db.add_all(
            Chunk(
                document_id=doc.id,
                position=c.position,
                page=c.page,
                content=c.content,
                embedding=vec,
            )
            for c, vec in zip(chunks, vectors)
        )

        doc.status = DocumentStatus.ready
        doc.error = None
        await db.commit()
        logger.info("Ingested %s: %d chunks", doc.filename, len(chunks))

    except Exception as exc:  # noqa: BLE001
        logger.exception("Ingestion failed for %s", doc.filename)
        await db.rollback()
        doc.status = DocumentStatus.failed
        doc.error = str(exc)[:2000]
        await db.commit()


async def run_ingestion(document_id) -> None:
    """Background-task entrypoint.

    The request's DB session closes when the response is sent, so a
    background task must open its OWN session — reusing the request
    session is the classic 'works in dev, breaks in prod' bug.
    """
    from app.db import SessionLocal

    async with SessionLocal() as db:
        doc = await db.get(Document, document_id)
        if doc is None:
            logger.warning("run_ingestion: document %s vanished", document_id)
            return
        await ingest_document(doc, db)