"""Integration test: multi-user isolation.

Needs live Postgres (pgvector + schema migrated).

"""

import asyncio
import sys
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from fastapi import HTTPException

from sqlalchemy import delete

from app.db import SessionLocal
from app.models import Chunk, Document, DocumentStatus, User
from app.routers.ask import ask as ask_route
from app.routers.documents import get_document, list_documents
from app.schemas import AskRequest
from app.services.retrieval import retrieve_chunks

ALICE_EMAIL = "isolation-alice@example.com"
BOB_EMAIL = "isolation-bob@example.com"

passed, failed = 0, 0


def check(name: str, condition: bool, detail: str = ""):
    global passed, failed
    mark = "PASS" if condition else "FAIL"
    if condition:
        passed += 1
    else:
        failed += 1
    print(f"  [{mark}] {name}" + (f"  ({detail})" if detail else ""))


SHARED_VECTOR = [1.0] + [0.0] * 1535


async def main():
    async with SessionLocal() as db:
        await db.execute(delete(User).where(User.email.in_([ALICE_EMAIL, BOB_EMAIL])))
        await db.commit()

    async with SessionLocal() as db:
        alice = User(email=ALICE_EMAIL, hashed_password="x")
        bob = User(email=BOB_EMAIL, hashed_password="x")
        db.add_all([alice, bob])
        await db.flush()

        doc_alice = Document(
            owner_id=alice.id, filename="alice-secret.txt", mime_type="text/plain",
            size_bytes=10, storage_key="k1", status=DocumentStatus.ready,
        )
        doc_bob = Document(
            owner_id=bob.id, filename="bob-notes.txt", mime_type="text/plain",
            size_bytes=10, storage_key="k2", status=DocumentStatus.ready,
        )
        db.add_all([doc_alice, doc_bob])
        await db.flush()

        db.add(Chunk(
            document_id=doc_alice.id, position=0, content="Alice's confidential salary is $200,000.",
            embedding=SHARED_VECTOR, embedding_model="text-embedding-3-small",
        ))
        db.add(Chunk(
            document_id=doc_bob.id, position=0, content="Bob's grocery list: milk, eggs.",
            embedding=SHARED_VECTOR, embedding_model="text-embedding-3-small",
        ))
        await db.commit()
        alice_id, bob_id, doc_alice_id, doc_bob_id = alice.id, bob.id, doc_alice.id, doc_bob.id

    print("1. list_documents only shows the caller's own documents")
    async with SessionLocal() as db:
        alice_user = await db.get(User, alice_id)
        alice_docs = await list_documents(alice_user, db)
    check("Alice sees exactly 1 document", len(alice_docs) == 1, f"{len(alice_docs)} documents")
    check("It's Alice's own document, not Bob's", alice_docs[0].filename == "alice-secret.txt")

    print("\n2. get_document on another user's id returns 404, not the data")
    async with SessionLocal() as db:
        bob_user = await db.get(User, bob_id)
        try:
            await get_document(doc_alice_id, bob_user, db)
            check("Bob fetching Alice's document raises 404", False, "no exception")
        except HTTPException as exc:
            check("Bob fetching Alice's document raises 404", exc.status_code == 404, str(exc.status_code))

    print("\n3. retrieve_chunks never crosses the owner boundary, even with an identical vector")
    async with SessionLocal() as db:
        bob_results = await retrieve_chunks(db, owner_id=bob_id, query_vector=SHARED_VECTOR, top_k=10)
    check("Bob's retrieval returns exactly 1 result", len(bob_results) == 1, f"{len(bob_results)} results")
    check(
        "That result is Bob's own chunk, never Alice's salary info",
        bool(bob_results) and "grocery" in bob_results[0].content and "salary" not in bob_results[0].content,
    )

    async with SessionLocal() as db:
        alice_results = await retrieve_chunks(db, owner_id=alice_id, query_vector=SHARED_VECTOR, top_k=10)
    check("Alice's retrieval returns exactly 1 result", len(alice_results) == 1, f"{len(alice_results)} results")
    check(
        "That result is Alice's own chunk, never Bob's grocery list",
        bool(alice_results) and "salary" in alice_results[0].content and "grocery" not in alice_results[0].content,
    )

    print("\n4. Full /ask route: Bob's question never surfaces Alice's content or reaches the LLM")
    llm_was_called = {"flag": False}

    async def fake_embed_query(text):
        return SHARED_VECTOR

    async def fake_generate_answer(question, chunks):
        llm_was_called["flag"] = True
        return "should not be reached in the zero-match case, but reached here with Bob's own chunk"

    async with SessionLocal() as db:
        bob_user = await db.get(User, bob_id)
        with patch("app.routers.ask.embed_query", side_effect=fake_embed_query), \
             patch("app.routers.ask.generate_answer", side_effect=fake_generate_answer):
            response = await ask_route(AskRequest(question="What is in this document?"), bob_user, db)

    check("Bob's /ask returns exactly 1 source", len(response.sources) == 1, f"{len(response.sources)} sources")
    check(
        "The source filename is Bob's, never Alice's",
        bool(response.sources) and response.sources[0].filename == "bob-notes.txt",
    )
    check("No source content mentions Alice's salary", not any("salary" in s.snippet for s in response.sources))

    print(f"\n{'=' * 50}\n  {passed} passed, {failed} failed\n{'=' * 50}")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    asyncio.run(main())