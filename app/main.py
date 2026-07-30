"""DocAssist API."""

from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.concurrency import run_in_threadpool
from fastapi.middleware.cors import CORSMiddleware

from app.config import get_settings
from app.db import ensure_indexes, ensure_pgvector
from app.middleware import MaxBodySizeMiddleware
from app.routers import ask, auth, conversations, documents, health
from app.storage import ensure_bucket

from app import models  # noqa: F401  registers tables for mapper configuration

settings = get_settings()

# A little headroom over the per-file 20MB cap (documents.py's
# MAX_FILE_SIZE), since multipart form-data adds boundary/header
# overhead around the raw file bytes.
MAX_REQUEST_BODY_BYTES = 22 * 1024 * 1024


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Schema creation is Alembic's job (see alembic/versions/) --
    # run `alembic upgrade head` before starting the app.
    await ensure_pgvector()
    await ensure_indexes()
    await run_in_threadpool(ensure_bucket)
    yield


app = FastAPI(title=settings.app_name, lifespan=lifespan)

# Reject oversized request bodies before any bytes are read -- see
# app/middleware.py. This is the outermost layer of the upload size
# defense; app/services/upload_limits.py is the inner layer for
# clients that lie about or omit Content-Length.
app.add_middleware(MaxBodySizeMiddleware, max_bytes=MAX_REQUEST_BODY_BYTES)

# CORS: the frontend (frontend/index.html) is a plain static file
# opened from a different origin than the API (or served by e.g.
# `python -m http.server`), so the browser enforces CORS on every
# fetch() call. allow_origins=["*"] is fine for local development;
# lock this down to your real frontend's origin before deploying
# anywhere public (a wildcard + credentials is also rejected by
# browsers, which is why allow_credentials is False here -- the JWT
# is sent as an Authorization header, not a cookie, so no credentials
# mode is needed).
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(health.router)
app.include_router(auth.router)
app.include_router(documents.router)
app.include_router(ask.router)
app.include_router(conversations.router)


@app.get("/")
async def root():
    return {"app": settings.app_name, "docs": "/docs"}