from __future__ import annotations

from starlette.datastructures import Headers
from starlette.middleware.gzip import GZipMiddleware
from starlette.types import ASGIApp, Receive, Scope, Send

LEVEL = 6
UNCOMPRESSED = ("/login", "/logout", "/auth/", "/authorize", "/account")


class PageGzip:
    def __init__(self, app: ASGIApp):
        self.app = app
        self.gzip = GZipMiddleware(app, minimum_size=1024, compresslevel=LEVEL)

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if (
            scope["type"] == "http"
            and scope.get("method") == "GET"
            and not str(scope.get("path", "")).startswith(UNCOMPRESSED)
        ):
            if "text/html" in Headers(scope=scope).get("accept", ""):
                await self.gzip(scope, receive, send)
                return
        await self.app(scope, receive, send)
