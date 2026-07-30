"""Integration test: similarity threshold filtering, against real pgvector.

Needs live Postgres (pgvector + schema migrated) -- no Redis, no
OpenAI key needed since vectors are constructed directly at controlled
angles rather than via a real embedding call. Run directly:

    python test_retrieval_threshold_integration.py
"""

import asyncio
import math
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.config import get_settings
from app.db import SessionLocal
from app.models import Chunk, Document, DocumentStatus, User
from app.services.retrieval import retrieve_chunks

passed, failed = 0, 0


def check(name: str, condition: bool, detail: str = ""):
    global passed, failed
    mark = "PASS" if condition else "FAIL"
    if condition:
        passed += 1
    else:
        failed += 1
    print(f"  [{mark}] {name}" + (f"  ({detail})" if detail else ""))


def vector_at_angle(radians: float) -> list[float]:
    """A 1536-dim vector at a controlled cosine similarity to the
    basis vector [1, 0, 0, ...], so test similarity scores are exact
    and reproducible rather than depending on a real embedding call.
    """
    v = [0.0] * 1536
    v[0] = math.cos(radians)
    v[1] = math.sin(radians)
    return v


async def main():
    settings = get_settings()
    print(f"Configured similarity_threshold: {settings.similarity_threshold}\n")

    async with SessionLocal() as db:
        user = User(email="threshold-integration@example.com", hashed_password="x")
        db.add(user)
        await db.flush()
        doc = Document(
            owner_id=user.id, filename="mixed.txt", mime_type="text/plain",
            size_bytes=10, storage_key="k", status=DocumentStatus.ready,
        )
        db.add(doc)
        await db.flush()

        query_vector = [1.0] + [0.0] * 1535
        db.add_all([
            Chunk(document_id=doc.id, position=0, content="strong match",
                  embedding=vector_at_angle(0.05), embedding_model=settings.embedding_model),
            Chunk(document_id=doc.id, position=1, content="medium match",
                  embedding=vector_at_angle(1.05), embedding_model=settings.embedding_model),
            Chunk(document_id=doc.id, position=2, content="weak noise match",
                  embedding=vector_at_angle(1.52), embedding_model=settings.embedding_model),
        ])
        await db.commit()
        user_id = user.id

    print("1. Default threshold excludes the noise chunk")
    async with SessionLocal() as db:
        results = await retrieve_chunks(db, owner_id=user_id, query_vector=query_vector, top_k=10)
    check("Exactly 2 of 3 chunks pass the default threshold", len(results) == 2, str([r.similarity for r in results]))
    check("The excluded chunk is the weak/noise one", all(r.content != "weak noise match" for r in results))

    print("\n2. An all-noise query returns zero results (triggers the polite decline in ask.py)")
    async with SessionLocal() as db:
        results_strict = await retrieve_chunks(
            db, owner_id=user_id, query_vector=query_vector, top_k=10, min_similarity=0.999,
        )
    check("An unreasonably strict threshold returns 0 results", len(results_strict) == 0, str(len(results_strict)))

    print("\n3. Explicit min_similarity=0.0 disables the threshold entirely")
    async with SessionLocal() as db:
        results_all = await retrieve_chunks(
            db, owner_id=user_id, query_vector=query_vector, top_k=10, min_similarity=0.0,
        )
    check("All 3 chunks returned when threshold is explicitly disabled", len(results_all) == 3, str(len(results_all)))

    print(f"\n{'=' * 50}\n  {passed} passed, {failed} failed\n{'=' * 50}")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    asyncio.run(main())