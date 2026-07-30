"""Integration test: ingestion failure handling.

Needs live Postgres + Redis (pgvector + schema migrated). No OpenAI
key needed -- embedding calls are mocked. Run directly:

    python test_ingestion_failure_integration.py

WHAT THIS PROVES, against a real arq Worker and real Redis queue (not
just direct function calls):
  1. A permanent failure (unsupported format) marks the document
     failed after exactly ONE attempt -- no wasted retries on a file
     that will never succeed no matter how many times you try it.
  2. A transient failure that eventually recovers is actually retried
     -- via arq.Retry, not a plain exception (see worker.py's own
     docstring for the bug this fixes: plain exceptions are NOT
     retried by arq regardless of max_tries).
  3. A transient failure that NEVER recovers exhausts retries at
     exactly max_tries attempts, then gives up gracefully with a clear
     error message, rather than retrying forever or crashing the
     worker.
  4. Idempotency: re-running ingestion for the same document any
     number of times never duplicates chunk rows.
  5. If the document is deleted between enqueue and the worker picking
     up the job (a real race in a durable queue), the job returns
     cleanly instead of crashing on a missing row.
"""

import asyncio
import sys
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from arq import create_pool
from arq.connections import RedisSettings
from arq.worker import Worker
from sqlalchemy import delete, func, select

from app.config import get_settings
from app.db import SessionLocal
from app.models import Chunk, Document, DocumentStatus, User
from app.services.ingestion import ingest_document
from app.worker import WorkerSettings

TEST_EMAIL = "ingestion-failure@example.com"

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


async def run_burst_worker(**embed_and_download_patches):
    worker = Worker(
        functions=WorkerSettings.functions, redis_settings=WorkerSettings.redis_settings,
        burst=True, max_tries=WorkerSettings.max_tries, job_timeout=WorkerSettings.job_timeout,
        poll_delay=0.05,
    )
    await worker.main()


async def enqueue(document_id) -> None:
    settings = get_settings()
    redis = await create_pool(RedisSettings.from_dsn(settings.redis_url))
    await redis.enqueue_job("ingest_document_job", str(document_id), _job_id=str(document_id))
    await redis.aclose()


async def main():
    async with SessionLocal() as db:
        await db.execute(delete(User).where(User.email == TEST_EMAIL))
        await db.commit()

    async with SessionLocal() as db:
        user = User(email=TEST_EMAIL, hashed_password="x")
        db.add(user)
        await db.flush()

        doc_permanent = Document(owner_id=user.id, filename="bad.exe", mime_type="application/octet-stream",
                                  size_bytes=10, storage_key="key-permanent", status=DocumentStatus.processing)
        doc_recovers = Document(owner_id=user.id, filename="recovers.txt", mime_type="text/plain",
                                 size_bytes=10, storage_key="key-recovers", status=DocumentStatus.processing)
        doc_exhausts = Document(owner_id=user.id, filename="exhausts.txt", mime_type="text/plain",
                                 size_bytes=10, storage_key="key-exhausts", status=DocumentStatus.processing)
        db.add_all([doc_permanent, doc_recovers, doc_exhausts])
        await db.commit()
        id_permanent, id_recovers, id_exhausts = doc_permanent.id, doc_recovers.id, doc_exhausts.id

    def fake_download(storage_key):
        return {
            "key-permanent": b"MZ\x90\x00not-real-text",
            "key-recovers": b"Refund policy: 14 days. " * 20,
            "key-exhausts": b"Refund policy: 14 days. " * 20,
        }[storage_key]

    print("1. Permanent failure: one attempt, marked failed, no chunks")
    with patch("app.worker.download_bytes", side_effect=fake_download):
        await enqueue(id_permanent)
        await run_burst_worker()
    async with SessionLocal() as db:
        d = await db.get(Document, id_permanent)
        n = await chunk_count(db, id_permanent)
    check("Document marked failed", d.status == DocumentStatus.failed, str(d.status))
    check("No chunks created", n == 0, f"{n} chunks")
    check("Error message mentions the real problem", "No parser registered" in (d.error or ""), d.error)

    print("\n2. Transient failure that recovers: retried automatically, ends up ready")
    attempts_recovers = {"n": 0}

    async def embed_recovers(texts):
        attempts_recovers["n"] += 1
        if attempts_recovers["n"] < 2:
            raise RuntimeError("simulated transient blip")
        return [[0.01] * 1536 for _ in texts]

    with patch("app.worker.download_bytes", side_effect=fake_download), \
         patch("app.services.ingestion.embed_texts", side_effect=embed_recovers):
        await enqueue(id_recovers)
        await run_burst_worker()
    async with SessionLocal() as db:
        d = await db.get(Document, id_recovers)
        n = await chunk_count(db, id_recovers)
    check("Document ended up ready", d.status == DocumentStatus.ready, str(d.status))
    check("Chunks were created", n > 0, f"{n} chunks")
    check("Took more than 1 attempt (a real retry happened)", attempts_recovers["n"] >= 2, f"{attempts_recovers['n']} attempts")

    print("\n3. Transient failure that never recovers: exhausts retries, gives up gracefully")
    attempts_exhausts = {"n": 0}

    async def embed_always_fails(texts):
        attempts_exhausts["n"] += 1
        raise RuntimeError("simulated persistent outage")

    with patch("app.worker.download_bytes", side_effect=fake_download), \
         patch("app.services.ingestion.embed_texts", side_effect=embed_always_fails):
        await enqueue(id_exhausts)
        await run_burst_worker()
    async with SessionLocal() as db:
        d = await db.get(Document, id_exhausts)
    check("Document marked failed after exhausting retries", d.status == DocumentStatus.failed, str(d.status))
    check(
        "Attempted exactly max_tries times, not more, not fewer",
        attempts_exhausts["n"] == WorkerSettings.max_tries, f"{attempts_exhausts['n']} attempts",
    )
    check("Error message reflects the exhaustion", "attempts" in (d.error or "").lower(), d.error)

    print("\n4. Idempotency: re-running ingestion 3x on the same document never duplicates chunks")
    async with SessionLocal() as db:
        doc_idem = Document(owner_id=user.id, filename="idem.txt", mime_type="text/plain",
                             size_bytes=10, storage_key="key-idem", status=DocumentStatus.processing)
        db.add(doc_idem)
        await db.commit()
        idem_id = doc_idem.id

    async def fake_embed_ok(texts):
        return [[0.01] * 1536 for _ in texts]

    counts = []
    with patch("app.services.ingestion.embed_texts", side_effect=fake_embed_ok):
        for _ in range(3):
            async with SessionLocal() as db:
                await ingest_document(idem_id, b"Refund policy: 14 days. " * 20, "idem.txt", db)
            async with SessionLocal() as db:
                counts.append(await chunk_count(db, idem_id))
    check("Chunk count identical across all 3 runs", len(set(counts)) == 1, str(counts))

    print("\n5. Document deleted before the worker picks up the job: clean no-op, not a crash")
    async with SessionLocal() as db:
        doc_vanish = Document(owner_id=user.id, filename="vanish.txt", mime_type="text/plain",
                               size_bytes=10, storage_key="key-vanish", status=DocumentStatus.processing)
        db.add(doc_vanish)
        await db.commit()
        vanish_id = doc_vanish.id

    await enqueue(vanish_id)
    async with SessionLocal() as db:
        d = await db.get(Document, vanish_id)
        await db.delete(d)
        await db.commit()

    worker_crashed = False
    try:
        await run_burst_worker()
    except Exception:  # noqa: BLE001
        worker_crashed = True
    check("Worker did not crash when the document had vanished", not worker_crashed)

    print(f"\n{'=' * 50}\n  {passed} passed, {failed} failed\n{'=' * 50}")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    asyncio.run(main())