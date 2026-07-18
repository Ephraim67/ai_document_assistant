"""MinIO object storage client."""

from minio import Minio

from app.config import get_settings

settings = get_settings()

client = Minio(
    settings.minio_endpoint,
    access_key=settings.minio_root_user,
    secret_key=settings.minio_root_password,
    secure=settings.minio_secure,
)


def ensure_bucket() -> None:
    """Create the documents bucket if it doesn't exist. Safe to run repeatedly."""
    if not client.bucket_exists(settings.minio_bucket):
        client.make_bucket(settings.minio_bucket)


def check_storage() -> dict:
    """Health check: can we reach MinIO and does our bucket exist?"""
    exists = client.bucket_exists(settings.minio_bucket)
    return {
        "status": "ok",
        "bucket": settings.minio_bucket,
        "bucket_exists": exists,
    }


def upload_fileobj(key: str, fileobj, content_type: str) -> int:
    """Stream a file-like object into MinIO. Returns the stored size in bytes.

    length=-1 + part_size enables multipart streaming, so we never need
    to load the whole file into memory (matters for big PDFs later).
    """
    result = client.put_object(
        settings.minio_bucket,
        key,
        fileobj,
        length=-1,
        part_size=10 * 1024 * 1024,  # 10 MB parts
        content_type=content_type,
    )
    stat = client.stat_object(settings.minio_bucket, result.object_name)
    return stat.size


def download_bytes(key: str) -> bytes:
    """Fetch an object's full contents (used by the parser in Step 4)."""
    response = client.get_object(settings.minio_bucket, key)
    try:
        return response.read()
    finally:
        response.close()
        response.release_conn()


def delete_object(key: str) -> None:
    client.remove_object(settings.minio_bucket, key)