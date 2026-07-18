"""Health check router."""

from fastapi import APIRouter
from fastapi.concurrency import run_in_threadpool

from app.db import check_db
from app.storage import check_storage

router = APIRouter(tags=["health"])

@router.get("/health")
async def health():
    """Liveness: is the API itself up?"""
    return {"status": "ok"}


@router.get("/health/full")
async def health_full():
    """Readiness: can the API talk to PostgreSQL (with pgvector) and MinIO?"""
    report: dict = {"api": {"status": "ok"}}

    try:
        report["database"] = await check_db()
    except Exception as exc:  # noqa: BLE001
        report["database"] = {"status": "error", "detail": str(exc)}

    try:
       
        report["storage"] = await run_in_threadpool(check_storage)
    except Exception as exc:  # noqa: BLE001
        report["storage"] = {"status": "error", "detail": str(exc)}

    healthy = all(v.get("status") == "ok" for v in report.values())
    report["overall"] = "healthy" if healthy else "degraded"
    return report