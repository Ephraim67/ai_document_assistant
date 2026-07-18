"""DocAssist API — Steps 1 + 2."""

from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.concurrency import run_in_threadpool

from app.config import get_settings
from app.db import Base, engine, ensure_indexes, ensure_pgvector
from app.routers import ask, auth, documents, health
from app.storage import ensure_bucket

# Importing models registers the tables on Base.metadata
from app import models  # noqa: F401

settings = get_settings()


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Enable pgvector, create MinIO bucket, create tables.
    # (create_all is fine for development; switch to Alembic
    #  migrations before production.)
    await ensure_pgvector()
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    await ensure_indexes()
    await run_in_threadpool(ensure_bucket)
    yield


app = FastAPI(title=settings.app_name, lifespan=lifespan)

app.include_router(health.router)
app.include_router(auth.router)
app.include_router(documents.router)
app.include_router(ask.router)


@app.get("/")
async def root():
    return {"app": settings.app_name, "docs": "/docs"}