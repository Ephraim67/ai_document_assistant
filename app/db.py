"""Async database engine, session factory, and pgvector check."""

from sqlalchemy import text
from sqlalchemy.ext.asyncio import (
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.orm import DeclarativeBase

from app.config import get_settings

settings = get_settings()

engine = create_async_engine(settings.database_url, echo=settings.debug)

SessionLocal = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)


class Base(DeclarativeBase):
    """Base class all ORM models will inherit from (used from Step 2 onward)."""


async def get_db():
    """FastAPI dependency that yields a database session."""
    async with SessionLocal() as session:
        yield session


async def ensure_pgvector() -> None:
    """Enable the pgvector extension. Safe to run repeatedly."""
    async with engine.begin() as conn:
        await conn.execute(text("CREATE EXTENSION IF NOT EXISTS vector"))


async def ensure_indexes() -> None:
    """Create the HNSW index for fast approximate nearest-neighbor search.

    Without it, every /ask does a sequential scan over all chunk vectors —
    fine at 1k chunks, painful at 1M. HNSW trades a little recall for
    huge speed; vector_cosine_ops matches the <=> operator retrieval uses.
    Safe to run repeatedly (IF NOT EXISTS). Must run AFTER create_all.
    """
    async with engine.begin() as conn:
        await conn.execute(
            text(
                "CREATE INDEX IF NOT EXISTS chunks_embedding_hnsw "
                "ON chunks USING hnsw (embedding vector_cosine_ops)"
            )
        )


async def check_db() -> dict:
    """Health check: can we query, and is pgvector installed?"""
    async with engine.connect() as conn:
        await conn.execute(text("SELECT 1"))
        result = await conn.execute(
            text("SELECT extversion FROM pg_extension WHERE extname = 'vector'")
        )
        row = result.first()
    return {
        "status": "ok",
        "pgvector": row[0] if row else "not installed",
    }