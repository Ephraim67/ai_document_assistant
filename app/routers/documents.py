"""Document endpoints.
Supported formats: txt, md, csv, pdf, docx, pptx.
"""

import uuid

from fastapi import APIRouter, BackgroundTasks, HTTPException, UploadFile, status
from fastapi.concurrency import run_in_threadpool
from sqlalchemy import select

from app.models import Document, DocumentStatus
from app.schemas import DocumentRead
from app.security import DB, ActiveUser
from app.services.ingestion import run_ingestion
from app.storage import delete_object, upload_fileobj

router = APIRouter(prefix="/documents", tags=["documents"])

ALLOWED_EXTENSIONS = {".txt", ".md", ".csv", ".pdf", ".docx", ".pptx"}
MAX_FILE_SIZE = 20 * 1024 * 1024  # 20 MB

FALLBACK_MIME = "application/octet-stream"


def _validate(file: UploadFile) -> str:
    """Return the file extension if acceptable, else raise 400/413."""
    filename = file.filename or ""
    ext = "." + filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
    if ext not in ALLOWED_EXTENSIONS:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=(
                f"Unsupported file type '{ext or 'unknown'}'. "
                f"Allowed: {', '.join(sorted(ALLOWED_EXTENSIONS))}"
            ),
        )
    if file.size is not None and file.size > MAX_FILE_SIZE:
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail=f"File exceeds {MAX_FILE_SIZE // (1024 * 1024)} MB limit",
        )
    return ext


@router.post("", response_model=DocumentRead, status_code=status.HTTP_201_CREATED)
async def upload_document(
    file: UploadFile, user: ActiveUser, db: DB, background: BackgroundTasks
):
    _validate(file)

    doc_id = uuid.uuid4()
    storage_key = f"{user.id}/{doc_id}/{file.filename}"
    content_type = file.content_type or FALLBACK_MIME

    # Stream to MinIO (sync client -> threadpool, never blocks the event loop)
    try:
        size = await run_in_threadpool(
            upload_fileobj, storage_key, file.file, content_type
        )
    except Exception as exc:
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

    background.add_task(run_ingestion, doc.id)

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
    except Exception:  
        pass  

    await db.delete(doc)
    await db.commit()