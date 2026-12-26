from __future__ import annotations

import hashlib
import io
import json
import re
import zipfile
from collections.abc import Iterable, Iterator
from pathlib import Path
from typing import TYPE_CHECKING
from urllib.parse import quote

from starlette.requests import Request
from starlette.responses import JSONResponse, PlainTextResponse, Response

from . import __version__

if TYPE_CHECKING:
    from mcp.server.mcpserver import MCPServer

    from .app import AppState

PLUGIN_NAME = "mtg-gateway"
MARKETPLACE_NAME = "mtg-gateway"
SETUP_SKILL = "setup-mtg-gateway"
DEFAULT_SITE = "MTG Assistant Gateway"
SLUG_MAX = 40
CHATGPT_NAME_MAX = 80
DEVELOPER_NAME_MAX = 120
IMAGE_PLUGIN_DIR = Path("/usr/share/mtg-gateway/plugin")
REPO_PLUGIN_DIR = Path(__file__).resolve().parents[2] / "plugin"
PLUGIN_DIRS = (IMAGE_PLUGIN_DIR, REPO_PLUGIN_DIR)
MAX_FILE_BYTES = 512 * 1024
ZIP_DATE = (2026, 1, 1, 0, 0, 0)
CONNECTOR_FILES = (".mcp.json", "mcp.json")
SERVER_DESCRIPTION = (
    "Magic: The Gathering deck research, deck tests and safe Archidekt deck edits, "
    "from a self-hosted gateway."
)
CONNECTOR_ICON_PATH = "/static/gateway-icon-connector.png"
CONNECTOR_ICON_PX = 256
CONNECTOR_ICON_MAX_BYTES = 10 * 1024


def plugin_dir() -> Path | None:
    for d in PLUGIN_DIRS:
        if (d / PLUGIN_NAME / ".claude-plugin" / "plugin.json").is_file():
            return d
    return None


def plugin_slug(site: str) -> str:
    if site == DEFAULT_SITE:
        return PLUGIN_NAME
    slug = re.sub(r"[^a-z0-9]+", "-", site.lower()).strip("-")[:SLUG_MAX].strip("-")
    return slug or PLUGIN_NAME


def chatgpt_zip_name(site: str) -> str:
    return f"{plugin_slug(site)}-chatgpt.zip"


def plugin_label(site: str) -> str:
    label = " ".join(re.sub(r"[^A-Za-z0-9 ._'-]+", " ", site).split())
    return label or plugin_slug(site)


def chatgpt_label(site: str) -> str:
    return cut_at_word(plugin_label(site), CHATGPT_NAME_MAX)


def cut_at_word(text: str, limit: int) -> str:
    if len(text) <= limit:
        return text
    head = text[:limit]
    if text[limit] == " ":
        return head.rstrip(" .-_'") or head
    return (head.rsplit(" ", 1)[0] if " " in head else head).rstrip(" .-_'") or head


def _renamed(data: bytes, rel: str, site: str, name: str) -> bytes:
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        return data
    label = plugin_label(site)
    if rel.endswith(".json"):
        doc = json.loads(text)
        if isinstance(doc, dict):
            doc.pop("homepage", None)
            doc.pop("repository", None)
            if "author" in doc:
                doc["author"] = {"name": DEFAULT_SITE}
        text = json.dumps(doc, indent=2) + "\n"
    text = text.replace(SETUP_SKILL, "\0setup\0").replace(DEFAULT_SITE, label).replace(PLUGIN_NAME, name)
    return text.replace("\0setup\0", SETUP_SKILL).encode("utf-8")


def _with_url(raw: bytes, mcp_url: str) -> bytes:
    doc = json.loads(raw.decode("utf-8"))
    for server in doc.get("mcpServers", {}).values():
        server["url"] = mcp_url
    return (json.dumps(doc, indent=2) + "\n").encode("utf-8")


def shipped_files(root: Path, *, hidden_files: bool = False, hidden_dirs: tuple[str, ...] = ()) -> list[Path]:
    out = []
    for path in sorted(root.rglob("*")):
        if path.is_symlink() or not path.is_file() or path.stat().st_size > MAX_FILE_BYTES:
            continue
        *dirs, last = path.relative_to(root).parts
        if any(p.startswith(".") and p not in hidden_dirs for p in dirs):
            continue
        if last.startswith(".") and not hidden_files:
            continue
        out.append(path)
    return out


def zip_bytes(entries: Iterable[tuple[str, bytes]]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for rel, data in entries:
            info = zipfile.ZipInfo(rel, date_time=ZIP_DATE)
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o644 << 16
            zf.writestr(info, data)
    return buf.getvalue()


def build_zip(base: Path, mcp_url: str, site: str = DEFAULT_SITE) -> bytes:
    root = base / PLUGIN_NAME
    name = plugin_slug(site)
    custom = site != DEFAULT_SITE

    def entries() -> Iterator[tuple[str, bytes]]:
        for path in shipped_files(root, hidden_files=True, hidden_dirs=(".claude-plugin",)):
            rel_parts = path.relative_to(root).parts
            data = path.read_bytes()
            rel = path.relative_to(base).as_posix()
            if custom:
                data = _renamed(data, rel, site, name)
                rel = "/".join(name if part == PLUGIN_NAME else part for part in rel.split("/"))
            if len(rel_parts) == 1 and rel_parts[0] in CONNECTOR_FILES:
                data = _with_url(data, mcp_url)
            yield rel, data

    return zip_bytes(entries())


def marketplace(public_url: str, owner: str, zip_sha256: str) -> dict:
    name = plugin_slug(owner)
    return {
        "name": MARKETPLACE_NAME if name == PLUGIN_NAME else name,
        "owner": {"name": owner, "url": public_url},
        "metadata": {
            "description": f"The assistant plugin for {owner}: the gateway connector plus the MTG skill.",
            "version": __version__,
        },
        "plugins": [
            {
                "name": name,
                "description": "Magic: The Gathering research, deck tests and safe Archidekt "
                f"deck edits through this gateway. Run /{name}:{SETUP_SKILL} after installing.",
                "version": __version__,
                "category": "productivity",
                "keywords": ["mtg", "magic-the-gathering", "archidekt", "mcp"],
                "source": {
                    "source": "archive",
                    "url": f"{public_url}/plugin/{name}.zip?v={zip_sha256}",
                    "sha256": zip_sha256,
                },
            }
        ],
    }


def claude_connect_link(public_url: str, name: str) -> str:
    return (
        "https://claude.ai/customize/connectors?modal=add-custom-connector"
        f"&connectorName={quote(name, safe='')}&connectorUrl={quote(public_url + '/mcp', safe='')}"
    )


def add_plugin_routes(server: MCPServer, state: AppState) -> None:
    s = state.settings
    cache: dict[str, tuple[bytes, str]] = {}

    def archive() -> tuple[bytes, str] | None:
        base = plugin_dir()
        if base is None:
            return None
        key = f"{base}|{s.mcp_url}|{s.server_name}"
        hit = cache.get(key)
        if hit is None:
            data = build_zip(base, s.mcp_url, s.server_name)
            hit = cache[key] = (data, hashlib.sha256(data).hexdigest())
        return hit

    static = {"Cache-Control": "public, max-age=300", "X-Content-Type-Options": "nosniff"}

    @server.custom_route("/plugin/marketplace.json", methods=["GET"], include_in_schema=False)
    async def marketplace_json(_request: Request) -> Response:
        hit = archive()
        if hit is None:
            return JSONResponse({"error": "plugin not installed on this gateway"}, status_code=503)
        return JSONResponse(
            marketplace(s.public_url, s.server_name, hit[1]),
            headers={**static, "Cache-Control": "no-cache"},
        )

    zip_name = f"{plugin_slug(s.server_name)}.zip"

    @server.custom_route(f"/plugin/{zip_name}", methods=["GET"], include_in_schema=False)
    async def plugin_zip(_request: Request) -> Response:
        hit = archive()
        if hit is None:
            return PlainTextResponse("plugin not installed on this gateway", status_code=503)
        return Response(
            hit[0],
            media_type="application/zip",
            headers={
                **static,
                "Content-Disposition": f'attachment; filename="{zip_name}"',
                "ETag": f'"{hit[1]}"',
            },
        )


__all__ = [
    "add_plugin_routes",
    "build_zip",
    "chatgpt_zip_name",
    "claude_connect_link",
    "marketplace",
    "plugin_dir",
    "plugin_label",
    "plugin_slug",
    "shipped_files",
    "zip_bytes",
]
