

import asyncio
import sys
from unittest.mock import patch

from arq import create_pool
from arq.connections import RedisSettings
from arq.worker import Worker
from sqlalchemy import delete, func, select

from app.config import get_settings
from app.db import SessionLocal
from app.models import Chunk, Document, DocumentStatus, User
from app.worker import WorkerSettings

SAMPLE = b"Refunds are allowed within 14 days of purchase. " * 20
TEST_EMAIL = "worker-integration@example.com"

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

    async with SessionLocal() as db:
        await db.execute(delete(User).where(User.email == TEST_EMAIL))
        await db.commit()

    print("Idempotency: run ingestion 3x on the same document")
    async with SessionLocal() as db:
        user = User(email=TEST_EMAIL, hashed_password="x")
        db.add(user)
        await db.flush()
        doc = Document(
            owner_id=user.id, filename="policy.txt", mime_type="text/plain",
            size_bytes=len(SAMPLE), storage_key="fake-key-idempotency",
            status=DocumentStatus.processing,
        )
        db.add(doc)
        await db.commit()
        doc_id = doc.id

    from app.services.ingestion import ingest_document

    with patch("app.services.ingestion.embed_texts", side_effect=fake_embed_texts):
        counts = []
        for i in range(3):
            async with SessionLocal() as db:
                await ingest_document(doc_id, SAMPLE, "policy.txt", db)
            async with SessionLocal() as db:
                n = (await db.execute(
                    select(func.count()).select_from(Chunk).where(Chunk.document_id == doc_id)
                )).scalar()
                counts.append(n)

    check("Chunk count identical across all 3 runs", len(set(counts)) == 1, str(counts))
    check("At least one chunk was created", counts[0] > 0, f"{counts[0]} chunks")

    print("Durable queue: enqueue into real Redis, process with a real worker")
    async with SessionLocal() as db:
        doc2 = Document(
            owner_id=user.id, filename="policy2.txt", mime_type="text/plain",
            size_bytes=len(SAMPLE), storage_key="fake-key-queue",
            status=DocumentStatus.processing,
        )
        db.add(doc2)
        await db.commit()
        doc2_id = doc2.id

    redis = await create_pool(RedisSettings.from_dsn(settings.redis_url))
    await redis.enqueue_job("ingest_document_job", str(doc2_id), _job_id=str(doc2_id))
    queued = await redis.zcard("arq:queue")
    check("Job sitting in Redis after enqueue", queued >= 1, f"{queued} queued")
    await redis.close()

    with patch("app.worker.download_bytes", return_value=SAMPLE), \
         patch("app.services.ingestion.embed_texts", side_effect=fake_embed_texts):
        worker = Worker(
            functions=WorkerSettings.functions,
            redis_settings=WorkerSettings.redis_settings,
            burst=True,
            max_tries=WorkerSettings.max_tries,
            job_timeout=WorkerSettings.job_timeout,
        )
        await worker.main()

    async with SessionLocal() as db:
        refreshed = await db.get(Document, doc2_id)
        n = (await db.execute(
            select(func.count()).select_from(Chunk).where(Chunk.document_id == doc2_id)
        )).scalar()

    check("Document reached status=ready via the real worker", refreshed.status == DocumentStatus.ready)
    check("Real worker created chunks", n > 0, f"{n} chunks")

    print("\n3. Retry correctness: transient failure that recovers, then one that never does")
    async with SessionLocal() as db:
        doc3 = Document(
            owner_id=user.id, filename="policy3.txt", mime_type="text/plain",
            size_bytes=len(SAMPLE), storage_key="fake-key-retry-recovers",
            status=DocumentStatus.processing,
        )
        doc4 = Document(
            owner_id=user.id, filename="policy4.txt", mime_type="text/plain",
            size_bytes=len(SAMPLE), storage_key="fake-key-retry-exhausts",
            status=DocumentStatus.processing,
        )
        db.add_all([doc3, doc4])
        await db.commit()
        doc3_id, doc4_id = doc3.id, doc4.id

    attempts = {"recovers": 0, "exhausts": 0}

    async def embed_recovers(texts):
        attempts["recovers"] += 1
        if attempts["recovers"] < 2:
            raise RuntimeError("simulated transient blip")
        return [[0.01] * 1536 for _ in texts]

    async def embed_always_fails(texts):
        attempts["exhausts"] += 1
        raise RuntimeError("simulated persistent outage")

    redis = await create_pool(RedisSettings.from_dsn(settings.redis_url))
    await redis.enqueue_job("ingest_document_job", str(doc3_id), _job_id=str(doc3_id))
    await redis.close()
    with patch("app.worker.download_bytes", return_value=SAMPLE), \
         patch("app.services.ingestion.embed_texts", side_effect=embed_recovers):
        worker = Worker(functions=WorkerSettings.functions, redis_settings=WorkerSettings.redis_settings,
                         burst=True, max_tries=WorkerSettings.max_tries, job_timeout=WorkerSettings.job_timeout)
        await worker.main()
    async with SessionLocal() as db:
        d3 = await db.get(Document, doc3_id)
    check("Transient failure that recovers ends up ready", d3.status == DocumentStatus.ready,
          f"{attempts['recovers']} attempts")

    redis = await create_pool(RedisSettings.from_dsn(settings.redis_url))
    await redis.enqueue_job("ingest_document_job", str(doc4_id), _job_id=str(doc4_id))
    await redis.close()
    with patch("app.worker.download_bytes", return_value=SAMPLE), \
         patch("app.services.ingestion.embed_texts", side_effect=embed_always_fails):
        worker = Worker(functions=WorkerSettings.functions, redis_settings=WorkerSettings.redis_settings,
                         burst=True, max_tries=WorkerSettings.max_tries, job_timeout=WorkerSettings.job_timeout)
        await worker.main()
    async with SessionLocal() as db:
        d4 = await db.get(Document, doc4_id)
    check("Persistent failure exhausts retries and ends up failed", d4.status == DocumentStatus.failed,
          f"{attempts['exhausts']} attempts, error={d4.error}")
    check("Exhausted after exactly max_tries attempts, not more",
          attempts["exhausts"] == WorkerSettings.max_tries, f"{attempts['exhausts']}")

    print(f"\n{'=' * 50}\n  {passed} passed, {failed} failed\n{'=' * 50}")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    asyncio.run(main())