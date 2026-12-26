from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING

from starlette.requests import Request
from starlette.responses import RedirectResponse, Response

from .pages import browser_session, login_redirect
from .plugin_page import MAX_FILE_BYTES, PLUGIN_NAME, plugin_dir, shipped_files, zip_bytes

if TYPE_CHECKING:
    from mcp.server.mcpserver import MCPServer

    from .app import AppState

SKILL_NAME = "mtg-gateway"
SKILLS_SUBDIR = "skills"


def skill_dir() -> Path | None:
    base = plugin_dir()
    if base is None:
        return None
    root = base / PLUGIN_NAME
    return root if (root / SKILLS_SUBDIR / SKILL_NAME / "SKILL.md").is_file() else None


def build_zip(base: Path) -> bytes:
    root = base / SKILLS_SUBDIR / SKILL_NAME
    return zip_bytes((p.relative_to(root.parent).as_posix(), p.read_bytes()) for p in shipped_files(root))


def chatgpt_text(base: Path) -> str | None:
    path = base / "chatgpt-instructions.md"
    if not path.is_file() or path.stat().st_size > MAX_FILE_BYTES:
        return None
    text = path.read_text(encoding="utf-8")
    if "```text\n" not in text:
        return None
    return text.split("```text\n", 1)[1].split("```", 1)[0].strip()


def add_skill_routes(server: MCPServer, state: AppState) -> None:
    cache: dict[str, bytes] = {}

    def signed_in(request: Request) -> tuple[str | None, str | None]:
        return browser_session(state, request)

    @server.custom_route("/skill", methods=["GET"], include_in_schema=False)
    async def skill(request: Request) -> Response:
        return RedirectResponse("/install?for=skill", status_code=302)

    @server.custom_route("/skill/mtg-gateway.zip", methods=["GET"], include_in_schema=False)
    async def skill_zip(request: Request) -> Response:
        sub, _sid = signed_in(request)
        if not sub:
            return login_redirect("/skill")
        base = skill_dir()
        if base is None:
            return Response("skill not installed", status_code=503, media_type="text/plain")
        data = cache.get(str(base))
        if data is None:
            data = cache[str(base)] = build_zip(base)
        return Response(
            data,
            media_type="application/zip",
            headers={
                "Content-Disposition": f'attachment; filename="{SKILL_NAME}.zip"',
                "Cache-Control": "no-store",
                "X-Content-Type-Options": "nosniff",
            },
        )


__all__ = ["add_skill_routes", "build_zip", "chatgpt_text", "skill_dir"]
