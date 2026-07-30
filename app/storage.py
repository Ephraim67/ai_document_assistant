"""Object storage client Cloudflare R2 (S3-compatible), via the minio library."""

import io

from minio import Minio

from app.config import get_settings

settings = get_settings()


client = Minio(
    settings.r2_account_id,
    access_key=settings.r2_access_key_id,
    secret_key=settings.r2_secret_access_key,
    secure=settings.r2_secure,
    region=settings.r2_region,
)


def ensure_bucket() -> None:
    """Verify the bucket exists; try to create it if missing.

    R2 tokens scoped to Object Read & Write cannot create buckets
    create the bucket in the Cloudflare dashboard first, and this
    becomes a startup verification rather than a bootstrap.
    """
    try:
        if not client.bucket_exists(settings.r2_bucket):
            client.make_bucket(settings.r2_bucket)
    except Exception as exc:  # noqa: BLE001
        raise RuntimeError(
            f"Bucket '{settings.r2_bucket}' not accessible — create it in the "
            f"R2 dashboard and check credentials. Original error: {exc}"
        ) from exc


def check_storage() -> dict:
    """Health check: can we reach the storage provider and does our bucket exist?"""
    exists = client.bucket_exists(settings.r2_bucket)
    return {
        "status": "ok",
        "bucket": settings.r2_bucket,
        "bucket_exists": exists,
    }


def upload_fileobj(key: str, fileobj, content_type: str) -> int:
    """Stream a file-like object into storage. Returns the stored size in bytes.

    length=-1 + part_size enables multipart streaming, so we never need
    to load the whole file into memory (matters for big PDFs).
    """
    result = client.put_object(
        settings.r2_bucket,
        key,
        fileobj,
        length=-1,
        part_size=10 * 1024 * 1024,  # 10 MB parts
        content_type=content_type,
    )
    stat = client.stat_object(settings.r2_bucket, result.object_name)
    return stat.size


def upload_bytes(key: str, data: bytes, content_type: str) -> int:
    """Upload an in-memory buffer. Returns the stored size in bytes."""
    return upload_fileobj(key, io.BytesIO(data), content_type)


def download_bytes(key: str) -> bytes:
    """Fetch an object's full contents (used by ingestion to parse it)."""
    response = client.get_object(settings.r2_bucket, key)
    try:
        return response.read()
    finally:
        response.close()
        response.release_conn()


def delete_object(key: str) -> None:
    client.remove_object(settings.r2_bucket, key)