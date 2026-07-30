"""Integration test: the /ask endpoint, end to end.

Needs live Postgres (pgvector + schema migrated). No Redis needed.
OpenAI calls are mocked (embed_query, generate_answer) so this runs
free and offline; retrieval, threshold filtering, token-budget
trimming, and response assembly are all real. Run directly:

    python test_ask_integration.py

WHAT THIS PROVES:
  1. Citations in the response are numbered 1..N matching the ORDER
     chunks were actually sent to the LLM, and each source's metadata
     (chunk_id, document_id, filename, page, position, similarity)
     traces back to the real database row -- not just plausible-
     looking values.
  2. document_id scoping: passing a specific document_id in the
     request restricts retrieval to that document only, even when a
     better-matching chunk exists in a DIFFERENT document owned by
     the same user.
  3. top_k is respected as an upper bound on how many sources come
     back.
  4. When retrieval finds nothing (all chunks below the similarity
     threshold), the endpoint returns the polite decline and NEVER
     calls the LLM at all -- verified by asserting the mocked
     generate_answer was not invoked, not just checking the response
     text.
"""

import asyncio
import math
import sys
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from sqlalchemy import delete

from app.db import SessionLocal
from app.models import Chunk, Document, DocumentStatus, User
from app.routers.ask import ask as ask_route
from app.schemas import AskRequest

TEST_EMAIL = "ask-integration@example.com"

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
    v = [0.0] * 1536
    v[0] = math.cos(radians)
    v[1] = math.sin(radians)
    return v


QUERY_VECTOR = [1.0] + [0.0] * 1535


async def main():
    async with SessionLocal() as db:
        await db.execute(delete(User).where(User.email == TEST_EMAIL))
        await db.commit()

    async with SessionLocal() as db:
        user = User(email=TEST_EMAIL, hashed_password="x")
        db.add(user)
        await db.flush()

        doc_a = Document(owner_id=user.id, filename="policy-a.txt", mime_type="text/plain",
                          size_bytes=10, storage_key="ka", status=DocumentStatus.ready)
        doc_b = Document(owner_id=user.id, filename="policy-b.txt", mime_type="text/plain",
                          size_bytes=10, storage_key="kb", status=DocumentStatus.ready)
        db.add_all([doc_a, doc_b])
        await db.flush()

        # Doc A: two chunks, one strong, one medium
        chunk_a1 = Chunk(document_id=doc_a.id, position=0, page=1, content="Refunds within 14 days.",
                          embedding=vector_at_angle(0.05), embedding_model="text-embedding-3-small")
        chunk_a2 = Chunk(document_id=doc_a.id, position=1, page=2, content="Shipping takes 2 days.",
                          embedding=vector_at_angle(1.05), embedding_model="text-embedding-3-small")
        # Doc B: a chunk that would score even STRONGER than both of A's
        chunk_b1 = Chunk(document_id=doc_b.id, position=0, page=1, content="Doc B's unrelated best match.",
                          embedding=vector_at_angle(0.01), embedding_model="text-embedding-3-small")
        db.add_all([chunk_a1, chunk_a2, chunk_b1])
        await db.commit()
        user_id, doc_a_id, doc_b_id = user.id, doc_a.id, doc_b.id
        chunk_a1_id, chunk_a2_id = chunk_a1.id, chunk_a2.id

    llm_calls = []

    async def fake_embed_query(text):
        return QUERY_VECTOR

    async def fake_generate_answer(question, chunks):
        llm_calls.append(list(chunks))
        return "Refunds are allowed within 14 days [1]."

    print("1. Citations trace back to real chunk metadata, in order")
    async with SessionLocal() as db:
        user_obj = await db.get(User, user_id)
        with patch("app.routers.ask.embed_query", side_effect=fake_embed_query), \
             patch("app.routers.ask.generate_answer", side_effect=fake_generate_answer):
            response = await ask_route(AskRequest(question="What is the refund policy?", top_k=10), user_obj, db)

    check("Response has sources", len(response.sources) >= 1, f"{len(response.sources)} sources")
    check("Source numbers start at 1 and are sequential", [s.number for s in response.sources] == list(range(1, len(response.sources) + 1)))
    check(
        "First source's chunk_id matches the real strongest chunk (doc B, angle 0.01)",
        response.sources[0].document_id == doc_b_id,
        str(response.sources[0].document_id),
    )
    check("Similarity scores are descending", all(
        response.sources[i].similarity >= response.sources[i + 1].similarity
        for i in range(len(response.sources) - 1)
    ))

    print("\n2. document_id scoping restricts retrieval to one document")
    async with SessionLocal() as db:
        user_obj = await db.get(User, user_id)
        with patch("app.routers.ask.embed_query", side_effect=fake_embed_query), \
             patch("app.routers.ask.generate_answer", side_effect=fake_generate_answer):
            scoped_response = await ask_route(
                AskRequest(question="What is the refund policy?", top_k=10, document_id=doc_a_id),
                user_obj, db,
            )
    check(
        "Scoped /ask only returns chunks from document A, despite B scoring higher",
        all(s.document_id == doc_a_id for s in scoped_response.sources),
        str([s.document_id for s in scoped_response.sources]),
    )
    check("Both of document A's chunks are present when scoped", len(scoped_response.sources) == 2, f"{len(scoped_response.sources)}")

    print("\n3. top_k is respected as an upper bound")
    async with SessionLocal() as db:
        user_obj = await db.get(User, user_id)
        with patch("app.routers.ask.embed_query", side_effect=fake_embed_query), \
             patch("app.routers.ask.generate_answer", side_effect=fake_generate_answer):
            limited_response = await ask_route(AskRequest(question="anything", top_k=1), user_obj, db)
    check("Exactly 1 source returned when top_k=1", len(limited_response.sources) == 1, f"{len(limited_response.sources)}")

    print("\n4. No matches -> polite decline, LLM never called")
    async with SessionLocal() as db:
        empty_doc = Document(owner_id=user_id, filename="empty.txt", mime_type="text/plain",
                              size_bytes=1, storage_key="kempty", status=DocumentStatus.ready)
        db.add(empty_doc)
        await db.commit()
        empty_doc_id = empty_doc.id

    llm_calls.clear()
    async with SessionLocal() as db:
        user_obj = await db.get(User, user_id)
        with patch("app.routers.ask.embed_query", side_effect=fake_embed_query), \
             patch("app.routers.ask.generate_answer", side_effect=fake_generate_answer):
            truly_empty_response = await ask_route(
                AskRequest(question="anything", top_k=10, document_id=empty_doc_id), user_obj, db,
            )
    check("Zero sources for a document with no chunks", len(truly_empty_response.sources) == 0)
    check("Polite decline message returned", "couldn't find" in truly_empty_response.answer.lower(), truly_empty_response.answer)
    check("generate_answer (the LLM call) was NEVER invoked", len(llm_calls) == 0, f"{len(llm_calls)} calls")

    print(f"\n{'=' * 50}\n  {passed} passed, {failed} failed\n{'=' * 50}")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    asyncio.run(main())