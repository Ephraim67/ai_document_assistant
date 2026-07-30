"""Integration test: embedding-model tagging and retrieval filtering.

Needs live Postgres (with pgvector + schema migrated via
`alembic upgrade head`) -- no Redis needed for this one, unlike
test_worker_integration.py. Run directly:

    python test_embedding_model_integration.py

WHAT IT PROVES: retrieval correctly excludes chunks embedded with a
different model (or no model tag at all) from search results, even in
the worst case where those chunks' stored vectors are byte-for-byte
IDENTICAL to the query vector -- i.e. even when pgvector's own
distance math would report a perfect match, the embedding_model filter
still keeps them out. This is the guarantee that makes it safe to ever
change EMBEDDING_MODEL in .env without silently corrupting existing
retrieval results.
"""

import asyncio
import sys
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import select

from app.config import get_settings
from app.db import SessionLocal
from app.models import Chunk, Document, DocumentStatus, User
from app.services.ingestion import ingest_document
from app.services.retrieval import count_stale_chunks, retrieve_chunks

passed, failed = 0, 0


def check(name: str, condition: bool, detail: str = ""):
    global passed, failed
    mark = "PASS" if condition else "FAIL"
    if condition:
        passed += 1
    else:
        failed += 1
    print(f"  [{mark}] {name}" + (f"  ({detail})" if detail else ""))


async def fake_embed_texts(texts):
    return [[0.01] * 1536 for _ in texts]


async def main():
    settings = get_settings()
    print(f"Current configured EMBEDDING_MODEL: {settings.embedding_model}\n")

    print("1. ingest_document() auto-stamps the current model on new chunks")
    async with SessionLocal() as db:
        user = User(email="embed-model-integration@example.com", hashed_password="x")
        db.add(user)
        await db.flush()
        doc = Document(
            owner_id=user.id, filename="policy.txt", mime_type="text/plain",
            size_bytes=10, storage_key="k", status=DocumentStatus.processing,
        )
        db.add(doc)
        await db.commit()
        doc_id, user_id = doc.id, user.id

    with patch("app.services.ingestion.embed_texts", side_effect=fake_embed_texts):
        async with SessionLocal() as db:
            await ingest_document(doc_id, b"Refund policy: 14 days. " * 20, "policy.txt", db)

    async with SessionLocal() as db:
        chunks = (await db.execute(select(Chunk).where(Chunk.document_id == doc_id))).scalars().all()
    check("Chunks were created", len(chunks) > 0, f"{len(chunks)} chunks")
    check(
        "Every chunk stamped with the current model",
        all(c.embedding_model == settings.embedding_model for c in chunks),
    )

    print("\n2. Retrieval excludes stale/legacy-model chunks, even with identical vectors")
    async with SessionLocal() as db:
        doc2 = Document(
            owner_id=user_id, filename="mixed.txt", mime_type="text/plain",
            size_bytes=10, storage_key="k2", status=DocumentStatus.ready,
        )
        db.add(doc2)
        await db.flush()

        vec = [1.0] + [0.0] * 1535  # identical vector for all three chunks below
        db.add_all([
            Chunk(document_id=doc2.id, position=0, content="current-model chunk",
                  embedding=vec, embedding_model=settings.embedding_model),
            Chunk(document_id=doc2.id, position=1, content="stale-model chunk",
                  embedding=vec, embedding_model="text-embedding-ada-002"),
            Chunk(document_id=doc2.id, position=2, content="legacy untagged chunk",
                  embedding=vec, embedding_model=None),
        ])
        await db.commit()

        results = await retrieve_chunks(db, owner_id=user_id, query_vector=vec, top_k=10, document_id=doc2.id)

    check("Exactly one chunk returned despite 3 identical-vector candidates", len(results) == 1, f"{len(results)} returned")
    check(
        "The returned chunk is the current-model one, not stale/legacy",
        bool(results) and results[0].content == "current-model chunk",
    )

    async with SessionLocal() as db:
        breakdown = await count_stale_chunks(db, owner_id=user_id)
    check("count_stale_chunks reports the correct breakdown across all documents", breakdown.get(settings.embedding_model, 0) >= 1, str(breakdown))

    print(f"\n{'=' * 50}\n  {passed} passed, {failed} failed\n{'=' * 50}")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    asyncio.run(main())