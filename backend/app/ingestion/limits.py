"""Bound upload requests before multipart parsing can spool their contents."""

from starlette.datastructures import Headers
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send


class ImportBodyLimitMiddleware:
    def __init__(self, app: ASGIApp, max_bytes: int) -> None:
        self.app = app
        self.max_bytes = max_bytes

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if (
            scope["type"] != "http"
            or scope["method"] != "POST"
            or scope["path"].rstrip("/") != "/api/data/import"
        ):
            await self.app(scope, receive, send)
            return

        async def reject() -> None:
            response = JSONResponse(
                {"detail": "Import request exceeds the configured size limit"},
                status_code=413,
            )
            await response(scope, receive, send)

        length = Headers(scope=scope).get("content-length")
        if length is not None and (
            not length.isascii()
            or not length.isdecimal()
            or len(length) > 20
            or int(length) > self.max_bytes
        ):
            await reject()
            return

        # Bound the total received bytes even for clients using chunked transfer
        # encoding or declaring a misleading Content-Length.
        body = bytearray()
        total = 0
        while True:
            message = await receive()
            if message["type"] == "http.disconnect":
                return
            chunk = message.get("body", b"")
            total += len(chunk)
            if total > self.max_bytes:
                await reject()
                return
            body.extend(chunk)
            if not message.get("more_body", False):
                break

        delivered = False

        async def replay() -> dict:
            nonlocal delivered
            if delivered:
                return await receive()
            delivered = True
            buffered = bytes(body)
            body.clear()
            return {"type": "http.request", "body": buffered, "more_body": False}

        await self.app(scope, replay, send)
