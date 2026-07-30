"""
Document endpoints.

"""

import uuid

from fastapi import APIRouter, HTTPException, UploadFile, status
from fastapi.concurrency import run_in_threadpool
from sqlalchemy import select

from app.models import Document, DocumentStatus
from app.schemas import DocumentRead
from app.security import DB, ActiveUser
from app.services.file_validation import FormatMismatchError, validate_file_content
from app.services.upload_limits import FileTooLargeError, read_with_limit
from app.storage import delete_object, upload_bytes

router = APIRouter(prefix="/documents", tags=["documents"])

ALLOWED_EXTENSIONS = {".txt", ".md", ".csv", ".pdf", ".docx", ".pptx"}
MAX_FILE_SIZE = 20 * 1024 * 1024  # 20 MB

FALLBACK_MIME = "application/octet-stream"


def _extension(filename: str) -> str:
    if "." not in filename:
        return ""
    return "." + filename.rsplit(".", 1)[-1].lower()


def _validate_extension(filename: str) -> str:
    ext = _extension(filename)
    if ext not in ALLOWED_EXTENSIONS:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=(
                f"Unsupported file type '{ext or 'unknown'}'. "
                f"Allowed: {', '.join(sorted(ALLOWED_EXTENSIONS))}"
            ),
        )
    return ext


async def _enqueue_ingestion(document_id: uuid.UUID) -> None:
    """Push a durable ingestion job onto the Redis-backed queue.

    Imported lazily (function-local) so that routes needing the DB
    but not ingestion (list/get/delete) never pay the cost of an arq
    Redis pool connection, and so tests can import this module without
    Redis running unless they exercise the upload path specifically.
    """
    from arq import create_pool
    from arq.connections import RedisSettings

    from app.config import get_settings

    settings = get_settings()
    redis = await create_pool(RedisSettings.from_dsn(settings.redis_url))
    try:
        
        await redis.enqueue_job(
            "ingest_document_job", str(document_id), _job_id=str(document_id)
        )
    finally:
        await redis.close()


@router.post("", response_model=DocumentRead, status_code=status.HTTP_201_CREATED)
async def upload_document(file: UploadFile, user: ActiveUser, db: DB):
    ext = _validate_extension(file.filename or "")

  
    try:
        raw = await read_with_limit(file, MAX_FILE_SIZE)
    except FileTooLargeError:
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail=f"File exceeds {MAX_FILE_SIZE // (1024 * 1024)} MB limit",
        )


    try:
        validate_file_content(ext, raw)
    except FormatMismatchError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))

    doc_id = uuid.uuid4()
    storage_key = f"{user.id}/{doc_id}/{file.filename}"
    content_type = file.content_type or FALLBACK_MIME

    try:
        size = await run_in_threadpool(upload_bytes, storage_key, raw, content_type)
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"Storage upload failed: {exc}",
        )

    doc = Document(
        id=doc_id,
        owner_id=user.id,
        filename=file.filename,
        mime_type=content_type,
        size_bytes=size,
        storage_key=storage_key,
        status=DocumentStatus.processing,
    )
    db.add(doc)
    await db.commit()
    await db.refresh(doc)

    await _enqueue_ingestion(doc.id)

    return doc


@router.get("", response_model=list[DocumentRead])
async def list_documents(user: ActiveUser, db: DB):
    result = await db.execute(
        select(Document)
        .where(Document.owner_id == user.id)
        .order_by(Document.created_at.desc())
    )
    return result.scalars().all()


@router.get("/{document_id}", response_model=DocumentRead)
async def get_document(document_id: uuid.UUID, user: ActiveUser, db: DB):
    doc = await db.get(Document, document_id)
    if doc is None or doc.owner_id != user.id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Document not found")
    return doc


@router.delete("/{document_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_document(document_id: uuid.UUID, user: ActiveUser, db: DB):
    doc = await db.get(Document, document_id)
    if doc is None or doc.owner_id != user.id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Document not found")

    try:
        await run_in_threadpool(delete_object, doc.storage_key)
    except Exception:  # noqa: BLE001
        pass

    await db.delete(doc)
    await db.commit()