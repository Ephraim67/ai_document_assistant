"""Durable ingestion worker (arq, backed by Redis).

WHY THIS EXISTS instead of FastAPI's BackgroundTasks (what Step 6 used):

BackgroundTasks runs inside the SAME process as your API. Two failure
modes that creates:
  1. If uvicorn restarts (a deploy, a crash, `--reload` picking up a
     file change) while a task is mid-flight, that task just vanishes.
     No error, no retry — the document is stuck in "processing" forever.
  2. There's no retry at all. A transient OpenAI rate-limit blip fails
     the whole ingestion permanently, even though trying again 10
     seconds later would probably succeed.

arq fixes both: jobs are enqueued into Redis (they persist independently
of any single process), a SEPARATE worker process pulls jobs off that
queue, and arq re-runs a job automatically (with backoff) if it raises
an exception — up to `max_tries`. Kill the worker mid-job, start a new
one, and it picks up unfinished work from Redis instead of losing it.

RUNNING IT: this worker is a separate process from uvicorn. Two
terminals in dev, two processes/containers in production:

    Terminal 1:  uvicorn app.main:app --reload
    Terminal 2:  arq app.worker.WorkerSettings

The upload endpoint enqueues into Redis; it doesn't call ingestion
directly, and it doesn't need the worker to be running to accept an
upload (the job just waits in the queue until a worker is up).
"""

import logging

from arq import Retry
from arq.connections import RedisSettings

from app.config import get_settings
from app.db import SessionLocal
from app.models import Document, DocumentStatus
from app.services.ingestion import (
    PermanentIngestionError,
    TransientIngestionError,
    ingest_document,
)
from app.storage import download_bytes

logger = logging.getLogger(__name__)
settings = get_settings()

# A retried job's function is invoked again with an incremented
# ctx['job_try'] -- but arq's OWN "max retries exceeded" bookkeeping
# (which fires when job_try > max_tries) happens BEFORE calling the
# function again, so the function is never invoked on that finalizing
# pass and never gets a chance to update the document's status then.
# That means the job function itself -- not some external hook --
# must be the one to decide "this was my last allowed attempt, give
# up" instead of asking arq to retry once more. MAX_TRIES here MUST
# match WorkerSettings.max_tries below.
MAX_TRIES = 3


async def ingest_document_job(ctx: dict, document_id: str) -> str:
    """The arq task. `ctx['job_try']` tells us which attempt this is
    (1 on the first run, 2 on the first retry, and so on).

    Each call opens its OWN database session (see run_ingestion's
    docstring from Step 6 for why: a job outlives any single request,
    so it can't borrow a request-scoped session).
    """
    attempt = ctx.get("job_try", 1)
    logger.info("ingest_document_job: document=%s attempt=%d", document_id, attempt)

    async with SessionLocal() as db:
        doc = await db.get(Document, document_id)
        if doc is None:
            return f"document {document_id} no longer exists, skipped"

        try:
            raw = download_bytes(doc.storage_key)
        except Exception as exc:  # noqa: BLE001
            return await _handle_transient(
                db, doc, attempt, f"Download failed: {exc}"
            )

        try:
            await ingest_document(document_id, raw, doc.filename, db)
        except PermanentIngestionError as exc:
            # No point retrying a corrupt/empty/unsupported file --
            # it would just fail again with the same result. Mark
            # failed and return normally: returning (not raising)
            # tells arq the job is DONE, not "retry me".
            logger.error("Permanent ingestion failure for %s: %s", document_id, exc)
            doc.status = DocumentStatus.failed
            doc.error = str(exc)[:2000]
            await db.commit()
            return f"failed permanently: {exc}"
        except TransientIngestionError as exc:
            return await _handle_transient(db, doc, attempt, str(exc))

    return f"ingested successfully (attempt {attempt})"


async def _handle_transient(db, doc: Document, attempt: int, message: str):
    """Shared transient-failure handling: retry with backoff while
    attempts remain, or give up and mark failed on the last one.

    THE BUG THIS FIXES: raising a plain Python exception from an arq
    job is NOT automatically retried, no matter what max_tries is set
    to -- arq only retries when the job function raises arq.Retry
    specifically. An earlier version of this file raised
    TransientIngestionError directly, which meant "retries" were
    silently not happening at all: the job failed permanently on
    attempt 1 every time. Verified empirically against a real arq
    Worker before and after this fix.
    """
    logger.warning("Transient failure for %s (attempt %d): %s", doc.id, attempt, message)

    if attempt >= MAX_TRIES:
        doc.status = DocumentStatus.failed
        doc.error = f"Failed after {attempt} attempts: {message}"[:2000]
        await db.commit()
        return f"gave up after {attempt} attempts: {message}"

    # Record the latest error so a user polling GET /documents/{id}
    # sees *something* while retries are in flight, not silence.
    doc.error = f"Retrying (attempt {attempt}/{MAX_TRIES}): {message}"[:2000]
    await db.commit()

    # Exponential-ish backoff: 2s, 4s, 8s... capped so a flaky
    # provider doesn't leave a document stuck for minutes between
    # attempts at this scale.
    defer_seconds = min(2 ** attempt, 30)
    raise Retry(defer=defer_seconds)


class WorkerSettings:
    """arq reads this class via `arq app.worker.WorkerSettings`."""

    functions = [ingest_document_job]
    redis_settings = RedisSettings.from_dsn(settings.redis_url)

    # Must match MAX_TRIES above -- this is arq's own ceiling on
    # job_try, checked BEFORE invoking the function again; our job's
    # internal MAX_TRIES check (in _handle_transient) is what actually
    # decides to stop raising Retry, so the two numbers need to agree
    # or the job could give up a try early, or arq could silently
    # swallow one attempt with no function invocation at all.
    max_tries = MAX_TRIES

    # Safety valve: an ingestion job that hangs (e.g. a stuck HTTP
    # call with no timeout) is killed after this many seconds so it
    # doesn't block a worker slot forever.
    job_timeout = 300