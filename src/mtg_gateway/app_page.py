from __future__ import annotations

import html
import json
import re
from pathlib import Path
from typing import TYPE_CHECKING, Any

from starlette.requests import Request
from starlette.responses import FileResponse, JSONResponse, RedirectResponse, Response

from .pages import browser_session, login_redirect

if TYPE_CHECKING:
    from mcp.server.mcpserver import MCPServer

    from .app import AppState

APK_NAME = "mtg-assistant-gateway.apk"
META_NAME = "mtg-assistant-gateway.json"
IMAGE_APP_DIR = Path("/usr/share/mtg-gateway/app")
PROJECT_URL = "https://github.com/TheUncleBen/MTG-Assistant-Gateway"
RELEASES_URL = f"{PROJECT_URL}/releases"
MAX_META_BYTES = 16 * 1024
APK_MEDIA_TYPE = "application/vnd.android.package-archive"
LATEST_PATH = "/app/latest.json"


def app_dir() -> Path | None:
    apk = IMAGE_APP_DIR / APK_NAME
    return IMAGE_APP_DIR if apk.is_file() and not apk.is_symlink() else None


def app_meta(base: Path) -> dict[str, Any]:
    meta: dict[str, Any] = {}
    path = base / META_NAME
    if path.is_file() and path.stat().st_size <= MAX_META_BYTES:
        try:
            loaded = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                meta = {k: v for k, v in loaded.items() if isinstance(v, (str, int))}
        except (ValueError, OSError):
            meta = {}
    meta.setdefault("size", (base / APK_NAME).stat().st_size)
    return meta


def _mb(size: int) -> str:
    return f"{size / 1_000_000:.1f} MB"


def _fingerprint(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    hexdigits = value.replace(":", "").strip().lower()
    if len(hexdigits) != 64 or any(c not in "0123456789abcdef" for c in hexdigits):
        return None
    return hexdigits


def android_facts() -> dict[str, Any] | None:
    base = app_dir()
    if base is None:
        return None
    meta = app_meta(base)
    cert = _fingerprint(meta.get("cert_sha256"))
    facts = "".join(
        f"<li>{html.escape(label)}: <code>{html.escape(str(value))}</code></li>"
        for label, value in (
            ("Version", meta.get("version_name")),
            ("Size", _mb(int(meta["size"]))),
            ("File SHA-256 (download check)", _fingerprint(meta.get("sha256"))),
            ("Signing certificate SHA-256", cert),
        )
        if value
    )
    return {"cert_sha256": cert, "facts_html": f"<ul>{facts}</ul>"}


DEFAULT_PACKAGE = "local.mtgassistantgateway.app"
_PACKAGE_ID = re.compile(r"[A-Za-z][A-Za-z0-9_]*(\.[A-Za-z][A-Za-z0-9_]*)+")


def app_package() -> str:
    base = app_dir()
    raw = app_meta(base).get("package_name") if base is not None else None
    if isinstance(raw, str) and len(raw) <= 200 and _PACKAGE_ID.fullmatch(raw):
        return raw
    return DEFAULT_PACKAGE


def assetlinks() -> list[dict[str, Any]]:
    base = app_dir()
    cert = _fingerprint(app_meta(base).get("cert_sha256")) if base is not None else None
    if cert is None:
        return []
    return [
        {
            "relation": ["delegate_permission/common.handle_all_urls"],
            "target": {
                "namespace": "android_app",
                "package_name": app_package(),
                "sha256_cert_fingerprints": [":".join(cert[i : i + 2] for i in range(0, 64, 2)).upper()],
            },
        }
    ]


def add_app_routes(server: MCPServer, state: AppState) -> None:
    s = state.settings

    def signed_in(request: Request) -> tuple[str | None, str | None]:
        return browser_session(state, request)

    @server.custom_route("/app", methods=["GET"], include_in_schema=False)
    async def app(request: Request) -> Response:
        return RedirectResponse("/install?for=android", status_code=302)

    @server.custom_route(LATEST_PATH, methods=["GET"], include_in_schema=False)
    async def latest(request: Request) -> Response:
        headers = {"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"}
        sub, _sid = signed_in(request)
        if not sub:
            return JSONResponse({"ok": False, "error": "unauthenticated"}, 401, headers=headers)
        base = app_dir()
        if base is None:
            return JSONResponse(
                {"ok": False, "error": "not_found", "message": "This gateway ships no app."},
                404,
                headers=headers,
            )
        meta = app_meta(base)
        version_code = meta.get("version_code")
        out = {
            "ok": True,
            "version_name": meta.get("version_name") if isinstance(meta.get("version_name"), str) else None,
            "version_code": version_code if isinstance(version_code, int) else None,
            "size": (base / APK_NAME).stat().st_size,
            "sha256": _fingerprint(meta.get("sha256")),
            "cert_sha256": _fingerprint(meta.get("cert_sha256")),
            "apk_url": f"{s.public_url}/app/{APK_NAME}",
        }
        return JSONResponse(out, headers=headers)

    @server.custom_route(f"/app/{APK_NAME}", methods=["GET"], include_in_schema=False)
    async def apk(request: Request) -> Response:
        sub, _sid = signed_in(request)
        if not sub:
            return login_redirect("/app")
        base = app_dir()
        if base is None:
            return Response("app not shipped on this gateway", status_code=404, media_type="text/plain")
        return FileResponse(
            base / APK_NAME,
            media_type=APK_MEDIA_TYPE,
            headers={
                "Content-Disposition": f'attachment; filename="{APK_NAME}"',
                "Cache-Control": "no-store",
                "X-Content-Type-Options": "nosniff",
            },
        )
