from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import Any

import httpx
import uvicorn

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from tests.fake_scryfall import FakeScryfall

fake = FakeScryfall()


async def app(scope: dict[str, Any], receive: Any, send: Any) -> None:
    if scope["type"] != "http":
        return
    body = b""
    while True:
        msg = await receive()
        body += msg.get("body", b"")
        if not msg.get("more_body"):
            break
    path = scope["path"]
    query = scope.get("query_string", b"").decode()
    if path == "/__e2e/requests":
        resp = httpx.Response(200, json=fake.requests)
    elif path == "/__e2e/health":
        resp = httpx.Response(200, json={"ok": True, "cards": len(fake.cards)})
    else:
        url = f"https://api.scryfall.com{path}" + (f"?{query}" if query else "")
        headers = [(k.decode(), v.decode()) for k, v in scope["headers"]]
        req = httpx.Request(scope["method"], url, headers=headers, content=body)
        resp = fake.handle(req)
        if path == "/cards/collection" and resp.status_code == 200:
            data = resp.json()
            data["data"] = list(reversed(data["data"]))
            resp = httpx.Response(200, json=data)
    await send(
        {
            "type": "http.response.start",
            "status": resp.status_code,
            "headers": [(b"content-type", resp.headers.get("content-type", "application/json").encode())],
        }
    )
    await send({"type": "http.response.body", "body": resp.content})


if __name__ == "__main__":
    uvicorn.run(
        app,
        host="0.0.0.0",
        port=int(os.environ.get("PORT", "443")),
        ssl_certfile=os.environ["SSL_CERT"],
        ssl_keyfile=os.environ["SSL_KEY"],
        log_level="info",
    )
