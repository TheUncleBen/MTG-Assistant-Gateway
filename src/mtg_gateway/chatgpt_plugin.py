from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import TYPE_CHECKING

from starlette.requests import Request
from starlette.responses import PlainTextResponse, Response

from . import __version__
from .plugin_page import (
    DEFAULT_SITE,
    DEVELOPER_NAME_MAX,
    PLUGIN_NAME,
    SERVER_DESCRIPTION,
    _renamed,
    chatgpt_label,
    chatgpt_zip_name,
    cut_at_word,
    plugin_dir,
    plugin_label,
    plugin_slug,
    shipped_files,
    zip_bytes,
)

if TYPE_CHECKING:
    from mcp.server.mcpserver import MCPServer

    from .app import AppState

PLUGIN_SCHEMA = "https://agent-plugins.org/schemas/1.0.0/plugin.schema.json"
MCP_SCHEMA = "https://agent-plugins.org/schemas/1.0.0/mcp.schema.json"
STATIC = Path(__file__).parent / "static"
ASSETS = {
    "assets/icon.png": STATIC / "gateway-icon-connector.png",
    "assets/logo.png": STATIC / "gateway-icon-512.png",
}
DEFAULT_PROMPTS = [
    "List my Archidekt decks.",
    "Check my Commander deck's curve, colors and legality.",
    "Test my deck and tell me how fast it is.",
]


def manifest(base: Path, site: str, public_url: str) -> dict:
    name = plugin_slug(site)
    raw = (base / PLUGIN_NAME / "plugin.json").read_bytes()
    if site != DEFAULT_SITE:
        raw = _renamed(raw, "plugin.json", site, name)
    doc = json.loads(raw)
    if isinstance(doc.get("author"), dict) and isinstance(doc["author"].get("name"), str):
        doc["author"]["name"] = cut_at_word(doc["author"]["name"], DEVELOPER_NAME_MAX)
    developer = cut_at_word((doc.get("author") or {}).get("name") or plugin_label(site), DEVELOPER_NAME_MAX)
    return {
        "$schema": PLUGIN_SCHEMA,
        "name": name,
        "version": __version__,
        "description": SERVER_DESCRIPTION,
        **{k: doc[k] for k in ("author", "homepage", "keywords") if k in doc},
        "extensions": {
            "com.openai": {
                "interface": {
                    "displayName": chatgpt_label(site),
                    "shortDescription": "MTG decks and research",
                    "longDescription": SERVER_DESCRIPTION
                    + " Every deck change is shown to you first and applied only after you approve,"
                    " unless you choose another approval mode.",
                    "developerName": developer,
                    "category": "Productivity",
                    "capabilities": ["Read", "Write"],
                    "websiteURL": public_url,
                    "defaultPrompt": DEFAULT_PROMPTS,
                    "composerIcon": "./assets/icon.png",
                    "logo": "./assets/logo.png",
                }
            }
        },
    }


def mcp_config(site: str, mcp_url: str) -> dict:
    return {
        "$schema": MCP_SCHEMA,
        "mcpServers": {plugin_slug(site): {"type": "streamable-http", "url": mcp_url}},
    }


def build_zip(base: Path, mcp_url: str, public_url: str, site: str = DEFAULT_SITE) -> bytes:
    name = plugin_slug(site)
    files: dict[str, bytes] = {
        "plugin.json": (json.dumps(manifest(base, site, public_url), indent=2) + "\n").encode(),
        "mcp.json": (json.dumps(mcp_config(site, mcp_url), indent=2) + "\n").encode(),
    }
    skill = base / PLUGIN_NAME / "skills" / PLUGIN_NAME
    for path in shipped_files(skill):
        rel = path.relative_to(skill).as_posix()
        data = path.read_bytes()
        if site != DEFAULT_SITE:
            data = _renamed(data, rel, site, name)
        files[f"skills/{name}/{rel}"] = data
    for rel, src in ASSETS.items():
        files[rel] = src.read_bytes()
    return zip_bytes(files.items())


def add_chatgpt_plugin_route(server: MCPServer, state: AppState) -> None:
    s = state.settings
    cache: dict[str, tuple[bytes, str]] = {}
    filename = chatgpt_zip_name(s.server_name)

    @server.custom_route(f"/plugin/{filename}", methods=["GET"], include_in_schema=False)
    async def chatgpt_zip(_request: Request) -> Response:
        base = plugin_dir()
        if base is None:
            return PlainTextResponse("plugin not installed on this gateway", status_code=503)
        key = f"{base}|{s.mcp_url}|{s.server_name}"
        hit = cache.get(key)
        if hit is None:
            data = build_zip(base, s.mcp_url, s.public_url, s.server_name)
            hit = cache[key] = (data, hashlib.sha256(data).hexdigest())
        return Response(
            hit[0],
            media_type="application/zip",
            headers={
                "Cache-Control": "public, max-age=300",
                "X-Content-Type-Options": "nosniff",
                "Content-Disposition": f'attachment; filename="{filename}"',
                "ETag": f'"{hit[1]}"',
            },
        )


__all__ = ["add_chatgpt_plugin_route", "build_zip", "manifest", "mcp_config"]
