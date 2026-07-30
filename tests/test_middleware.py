"""Tests for app/middleware.py request rejected before the body is read."""

import pytest
import httpx
from starlette.applications import Starlette
from starlette.responses import PlainTextResponse
from starlette.routing import Route

from app.middleware import MaxBodySizeMiddleware


def _make_app(max_bytes: int, read_flag: dict):
    async def echo(request):
        body = await request.body()  
        read_flag["read"] = True
        return PlainTextResponse(f"got {len(body)} bytes")

    app = Starlette(routes=[Route("/upload", echo, methods=["POST"])])
    return MaxBodySizeMiddleware(app, max_bytes=max_bytes)


class TestMaxBodySizeMiddleware:
    @pytest.mark.asyncio
    async def test_oversized_content_length_rejected_without_reading_body(self):
        read_flag = {"read": False}
        app = _make_app(max_bytes=10 * 1024 * 1024, read_flag=read_flag)
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            r = await client.post(
                "/upload",
                headers={"content-length": str(50 * 1024 * 1024)},
                content=b"x" * 100,
            )
        assert r.status_code == 413
        assert read_flag["read"] is False

    @pytest.mark.asyncio
    async def test_normal_request_passes_through(self):
        read_flag = {"read": False}
        app = _make_app(max_bytes=10 * 1024 * 1024, read_flag=read_flag)
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            r = await client.post("/upload", content=b"small file contents")
        assert r.status_code == 200
        assert read_flag["read"] is True

    @pytest.mark.asyncio
    async def test_missing_content_length_is_not_blocked_here(self):
        """No Content-Length header (e.g. chunked transfer) can't be
        checked by this middleware -- that's exactly why
        read_with_limit() exists as the second layer of defense.

        httpx always attaches its own Content-Length for a bytes body,
        so to genuinely simulate a request with NO header at all, we
        drive the ASGI interface directly instead of going through an
        HTTP client.
        """
        read_flag = {"read": False}
        app = _make_app(max_bytes=10, read_flag=read_flag)

        scope = {
            "type": "http",
            "method": "POST",
            "path": "/upload",
            "headers": [],  
        }
        body = b"more than ten bytes of content"
        sent = {"status": None}

        async def receive():
            return {"type": "http.request", "body": body, "more_body": False}

        async def send(message):
            if message["type"] == "http.response.start":
                sent["status"] = message["status"]

        await app(scope, receive, send)

        assert sent["status"] == 200
        assert read_flag["read"] is True