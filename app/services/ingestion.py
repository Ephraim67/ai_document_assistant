"""Ingestion — idempotent version, safe for a durable worker with retries.

The core problem this solves: a worker job can fail PARTWAY through.
Say ingestion embeds and inserts 40 of 60 chunks, then the process is
killed (OOM, deploy, crash) before it commits or flips status to
"ready". A durable queue's whole point is to retry that job — but a
naive retry would re-run parse -> chunk -> embed -> INSERT from the
top, adding another 60 rows on top of the 40 that already landed from
the failed attempt. Same document, 100 chunks, half of them stale
duplicates that skew every future retrieval.

The fix is the classic idempotency pattern: DELETE existing chunks for
this document before inserting the new ones, all in one transaction
with the status flip. Re-running the job N times always leaves the
document in exactly the same end state as running it once — delete
whatever's there (0 rows on a fresh attempt, or leftover rows from a
crashed one), then insert the fresh set. Same document_id in, same
final state out, no matter how many times or how many workers you
crank the handle.
"""

import logging

from sqlalchemy import delete
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.models import Chunk, Document, DocumentStatus
from app.parsers import get_parser
from app.services.chunking import chunk_blocks
from app.services.embeddings import embed_texts

logger = logging.getLogger(__name__)
settings = get_settings()


class PermanentIngestionError(Exception):
    """The file itself is the problem (corrupt, unsupported, empty).
    Retrying with the same bytes will never succeed — the worker
    should mark the document failed and NOT retry.
    """


class TransientIngestionError(Exception):
    """The failure is likely temporary (API rate limit, network blip,
    provider outage). The worker SHOULD retry this — the same bytes
    may well succeed next time.
    """


def _extension(filename: str) -> str:
    return "." + filename.rsplit(".", 1)[-1].lower() if "." in filename else ""


async def ingest_document(document_id, raw_bytes: bytes, filename: str, db: AsyncSession) -> None:
    """Parse, chunk, embed, and (re-)store a document's chunks.

    Idempotent: safe to call multiple times for the same document_id.
    Each call clears any existing chunks for this document before
    writing the fresh set, so retries never accumulate duplicates.

    Raises PermanentIngestionError or TransientIngestionError instead
    of catching everything internally — the CALLER (the worker job)
    decides what to do with each kind, since that decision belongs to
    the retry policy, not to the ingestion logic itself.
    """
    doc = await db.get(Document, document_id)
    if doc is None:
        # Document was deleted between enqueue and this job running --
        # nothing to do, and nothing to retry.
        logger.warning("ingest_document: document %s no longer exists", document_id)
        return

    try:
        parser = get_parser(_extension(filename))
    except ValueError as exc:
        raise PermanentIngestionError(str(exc)) from exc

    blocks = parser(raw_bytes)
    if not blocks:
        raise PermanentIngestionError("Document contains no extractable text")

    chunks = chunk_blocks(blocks)
    if not chunks:
        raise PermanentIngestionError("Chunking produced no output")

    try:
        vectors = await embed_texts([c.content for c in chunks])
    except Exception as exc:  # noqa: BLE001
        # Network errors, rate limits, provider outages all land here.
        # Treated as transient: the worker will retry with backoff.
        raise TransientIngestionError(f"Embedding failed: {exc}") from exc

    # --- The idempotent core: clear, then (re-)insert, atomically ---
    await db.execute(delete(Chunk).where(Chunk.document_id == document_id))
    db.add_all(
        Chunk(
            document_id=document_id,
            position=c.position,
            page=c.page,
            content=c.content,
            embedding=vec,
            embedding_model=settings.embedding_model,
        )
        for c, vec in zip(chunks, vectors)
    )
    doc.status = DocumentStatus.ready
    doc.error = None
    await db.commit()
    logger.info("Ingested %s: %d chunks (document_id=%s)", filename, len(chunks), document_id)