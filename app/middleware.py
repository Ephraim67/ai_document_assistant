"""ASGI middleware: reject a request whose Content-Length already
exceeds the cap, before Starlette reads a single byte of the body.
"""

from starlette.types import ASGIApp, Receive, Scope, Send


class MaxBodySizeMiddleware:
    def __init__(self, app: ASGIApp, max_bytes: int):
        self.app = app
        self.max_bytes = max_bytes

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "http":
            headers = dict(scope.get("headers", []))
            content_length = headers.get(b"content-length")
            if content_length is not None and int(content_length) > self.max_bytes:
                response_start = {
                    "type": "http.response.start",
                    "status": 413,
                    "headers": [(b"content-type", b"application/json")],
                }
                body = (
                    b'{"detail":"Request body exceeds '
                    + str(self.max_bytes // (1024 * 1024)).encode()
                    + b' MB limit"}'
                )
                await send(response_start)
                await send({"type": "http.response.body", "body": body})
                return

        await self.app(scope, receive, send)