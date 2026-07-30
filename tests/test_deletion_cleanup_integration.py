"""Integration test: deletion cleanup.

Needs live Postgres (pgvector + schema migrated). No Redis or OpenAI
key needed -- object storage calls are mocked (no live MinIO/R2 in
this environment), but every DATABASE effect is real. Run directly:

    python test_deletion_cleanup_integration.py

WHAT THIS PROVES:
  1. Deleting a document via the real router function cascades to
     remove ALL its chunk rows -- not assumed, actually verified. This
     matters because SQLAlchemy's ORM-level cascade delete can behave
     differently across sync/async sessions depending on whether the
     relationship is loaded; this test exercises the EXACT code path
     documents.py uses (db.get -> db.delete -> commit) rather than a
     hand-rolled variant that might behave differently.
  2. Storage deletion is attempted with the correct object key.
  3. A storage failure (object already gone, network hiccup) does NOT
     prevent the database cleanup -- the row still gets removed rather
     than being stranded because of an unrelated storage error.
  4. A user can never delete another user's document (404, and the
     other user's data is provably untouched afterward).
  5. After deletion, /ask-style retrieval no longer finds any of that
     document's chunks.
"""

import asyncio
import sys
from pathlib import Path
from unittest.mock import AsyncMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from fastapi import HTTPException
from sqlalchemy import delete, func, select

from app.db import SessionLocal
from app.models import Chunk, Document, DocumentStatus, User
from app.routers.documents import delete_document
from app.services.retrieval import retrieve_chunks

TEST_EMAILS = [
    "delete-owner@example.com",
    "delete-other@example.com",
    "delete-owner-2@example.com",
]

passed, failed = 0, 0


def check(name: str, condition: bool, detail: str = ""):
    global passed, failed
    mark = "PASS" if condition else "FAIL"
    if condition:
        passed += 1
    else:
        failed += 1
    print(f"  [{mark}] {name}" + (f"  ({detail})" if detail else ""))


async def chunk_count(db, document_id) -> int:
    return (
        await db.execute(select(func.count()).select_from(Chunk).where(Chunk.document_id == document_id))
    ).scalar()


async def main():
    async with SessionLocal() as db:
        await db.execute(delete(User).where(User.email.in_(TEST_EMAILS)))
        await db.commit()

    async with SessionLocal() as db:
        owner = User(email="delete-owner@example.com", hashed_password="x")
        other = User(email="delete-other@example.com", hashed_password="x")
        db.add_all([owner, other])
        await db.flush()

        doc = Document(
            owner_id=owner.id, filename="policy.txt", mime_type="text/plain",
            size_bytes=10, storage_key=f"{owner.id}/some-id/policy.txt",
            status=DocumentStatus.ready,
        )
        db.add(doc)
        await db.flush()
        db.add_all([
            Chunk(document_id=doc.id, position=i, content=f"chunk {i}",
                  embedding=[0.01] * 1536, embedding_model="text-embedding-3-small")
            for i in range(5)
        ])
        await db.commit()
        owner_id, other_id, doc_id, storage_key = owner.id, other.id, doc.id, doc.storage_key

    print("1. Cross-user protection: another user cannot delete this document")
    async with SessionLocal() as db:
        other_user = await db.get(User, other_id)
        try:
            await delete_document(doc_id, other_user, db)
            check("Other user's delete attempt raises 404", False, "no exception raised")
        except HTTPException as exc:
            check("Other user's delete attempt raises 404", exc.status_code == 404, str(exc.status_code))

    async with SessionLocal() as db:
        still_there = await db.get(Document, doc_id)
        count = await chunk_count(db, doc_id)
    check("Document untouched after the failed cross-user attempt", still_there is not None)
    check("All 5 chunks still present after the failed attempt", count == 5, f"{count} chunks")

    print("\n2. Storage deletion is attempted with the correct key")
    with patch("app.routers.documents.delete_object") as mock_delete_object:
        async with SessionLocal() as db:
            owner_user = await db.get(User, owner_id)
            await delete_document(doc_id, owner_user, db)
    check("delete_object was called exactly once", mock_delete_object.call_count == 1, f"{mock_delete_object.call_count} calls")
    check(
        "delete_object was called with the document's real storage key",
        mock_delete_object.call_args[0][0] == storage_key if mock_delete_object.call_args else False,
    )

    print("\n3. Cascade: the document row AND every chunk row are gone")
    async with SessionLocal() as db:
        doc_gone = await db.get(Document, doc_id)
        count_after = await chunk_count(db, doc_id)
    check("Document row is gone", doc_gone is None)
    check("All chunk rows are gone (cascade worked)", count_after == 0, f"{count_after} remaining")

    print("\n4. Retrieval finds nothing for the deleted document")
    async with SessionLocal() as db:
        results = await retrieve_chunks(
            db, owner_id=owner_id, query_vector=[0.01] * 1536, top_k=10, document_id=doc_id,
        )
    check("Zero chunks retrievable after deletion", len(results) == 0, f"{len(results)} found")

    print("\n5. A storage failure does not prevent the database cleanup")
    async with SessionLocal() as db:
        owner = User(email="delete-owner-2@example.com", hashed_password="x")
        db.add(owner)
        await db.flush()
        doc2 = Document(
            owner_id=owner.id, filename="b.txt", mime_type="text/plain", size_bytes=10,
            storage_key="already/gone/key", status=DocumentStatus.ready,
        )
        db.add(doc2)
        await db.flush()
        db.add(Chunk(document_id=doc2.id, position=0, content="x", embedding=[0.01] * 1536,
                      embedding_model="text-embedding-3-small"))
        await db.commit()
        owner_id2, doc2_id = owner.id, doc2.id

    with patch("app.routers.documents.delete_object", side_effect=RuntimeError("object not found in bucket")):
        async with SessionLocal() as db:
            owner_user2 = await db.get(User, owner_id2)
            try:
                await delete_document(doc2_id, owner_user2, db)
                storage_error_handled = True
            except Exception as exc:  # noqa: BLE001
                storage_error_handled = False
                print(f"    (unexpected exception: {exc})")

    async with SessionLocal() as db:
        doc2_gone = await db.get(Document, doc2_id)
    check("delete_document did not raise despite the storage error", storage_error_handled)
    check("Document row still removed even though storage deletion failed", doc2_gone is None)

    print(f"\n{'=' * 50}\n  {passed} passed, {failed} failed\n{'=' * 50}")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    asyncio.run(main())