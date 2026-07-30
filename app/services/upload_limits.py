"""
Streaming size enforcement for uploads.
"""

from fastapi import HTTPException, UploadFile, status

DEFAULT_CHUNK_SIZE = 1024 * 1024  # 1 MB per read


class FileTooLargeError(Exception):
    def __init__(self, limit_bytes: int):
        self.limit_bytes = limit_bytes
        super().__init__(f"File exceeds {limit_bytes // (1024 * 1024)} MB limit")


async def read_with_limit(
    file: UploadFile, max_bytes: int, chunk_size: int = DEFAULT_CHUNK_SIZE
) -> bytes:
    """
    Read an UploadFile's content, aborting as soon as max_bytes is
    exceeded. Returns the full bytes if within limit.
    """
    chunks: list[bytes] = []
    total = 0

    while True:
        chunk = await file.read(chunk_size)
        if not chunk:
            break
        total += len(chunk)
        if total > max_bytes:
            raise FileTooLargeError(max_bytes)
        chunks.append(chunk)

    return b"".join(chunks)


def raise_413(max_bytes: int) -> None:
    raise HTTPException(
        status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
        detail=f"File exceeds {max_bytes // (1024 * 1024)} MB limit",
    )