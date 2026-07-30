"""Tests for app/services/upload_limits.py streaming size enforcement."""

import io

import pytest
from fastapi import UploadFile

from app.services.upload_limits import FileTooLargeError, read_with_limit


class _CountingBytesIO(io.BytesIO):
    """Wraps BytesIO to count how many times .read() is called, so we
    can prove an oversized file is aborted early rather than fully
    consumed.
    """

    def __init__(self, data: bytes):
        super().__init__(data)
        self.read_calls = 0

    def read(self, n: int = -1) -> bytes:
        self.read_calls += 1
        return super().read(n)


class TestReadWithLimit:
    @pytest.mark.asyncio
    async def test_file_within_limit_reads_fully(self):
        upload = UploadFile(filename="small.txt", file=io.BytesIO(b"x" * 1000))
        data = await read_with_limit(upload, max_bytes=5000, chunk_size=256)
        assert len(data) == 1000

    @pytest.mark.asyncio
    async def test_file_exactly_at_limit_succeeds(self):
        upload = UploadFile(filename="exact.txt", file=io.BytesIO(b"y" * 1000))
        data = await read_with_limit(upload, max_bytes=1000, chunk_size=256)
        assert len(data) == 1000

    @pytest.mark.asyncio
    async def test_oversized_file_raises(self):
        upload = UploadFile(filename="big.txt", file=io.BytesIO(b"z" * 2000))
        with pytest.raises(FileTooLargeError):
            await read_with_limit(upload, max_bytes=1000, chunk_size=256)

    @pytest.mark.asyncio
    async def test_oversized_file_aborts_early_not_fully_read(self):
        """The whole point of streaming enforcement: a 1MB file capped
        at 1KB should be rejected after reading only a few KB, not
        after reading the entire megabyte.
        """
        backing = _CountingBytesIO(b"w" * 1_000_000)
        upload = UploadFile(filename="huge.txt", file=backing)
        with pytest.raises(FileTooLargeError):
            await read_with_limit(upload, max_bytes=1000, chunk_size=256)
        assert backing.read_calls < 10, (
            f"Expected an early abort (~5 reads), got {backing.read_calls} -- "
            "the whole file was read before the limit was enforced"
        )

    @pytest.mark.asyncio
    async def test_empty_file_returns_empty_bytes(self):
        upload = UploadFile(filename="empty.txt", file=io.BytesIO(b""))
        data = await read_with_limit(upload, max_bytes=1000)
        assert data == b""