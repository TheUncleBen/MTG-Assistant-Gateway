from __future__ import annotations

import json
import logging
import re
import threading
import time
from collections import Counter, OrderedDict
from pathlib import Path
from typing import TYPE_CHECKING, Any
from urllib.parse import urlparse

import pydantic_core
from cryptography.fernet import Fernet, InvalidToken
from mcp.server.apps import Apps, ResourceCsp
from mcp.server.mcpserver.resources import TextResource
from mcp_types import CallToolResult, TextContent
from starlette.requests import Request
from starlette.responses import JSONResponse, Response

from . import refusals
from .approve import CARD_IMAGE_HOSTS
from .busy import outage

if TYPE_CHECKING:
    from mcp.server.mcpserver import MCPServer

    from .app import AppState

logger = logging.getLogger(__name__)

URI_BASE = "ui://mtg-assistant-gateway/"
PRINTINGS_CARD_URI = URI_BASE + "printings-card"
PICKER_CARD_URI = URI_BASE + "picker-card"
DECK_CARD_URI = URI_BASE + "deck-card"
ACCOUNT_CARD_URI = URI_BASE + "account-card"
COMPARE_CARD_URI = URI_BASE + "compare-card"
STATS_CARD_URI = URI_BASE + "stats-card"
DECK_LIST_CARD_URI = URI_BASE + "deck-list-card"
SCAN_CARD_URI = URI_BASE + "scan-card"
WAITING_CARD_URI = URI_BASE + "waiting-card"
CARD_META_KEY = "mtg/card"
LINK_TTL = 600
LINK_PATH = "/cards/data/"
SCRYFALL_API = "https://api.scryfall.com"
STATIC = Path(__file__).parent / "static" / "cards"
LINK_KINDS = ("printings",)
PARTS = {
    "/*@ROOMY_CSS@*/": "_roomy.css",
    "/*@ROOMY_JS@*/": "_roomy.js",
    "/*@FIELDS_JS@*/": "_fields.js",
    "/*@COLORS_JS@*/": "_colors.js",
    "/*@VIEW_HTML@*/": "_view.html",
    "/*@VIEW_JS@*/": "_view.js",
}


def tool_meta(uri: str) -> dict[str, Any]:
    return {"ui": {"resourceUri": uri}, "ui/resourceUri": uri}


def card_html(name: str, public_url: str = "") -> str:
    html = (STATIC / f"{name}.html").read_text(encoding="utf-8")
    for mark, part in PARTS.items():
        html = html.replace(mark, (STATIC / part).read_text(encoding="utf-8"))
    bridge = (STATIC / "_bridge.js").read_text(encoding="utf-8")
    base = used_rules((STATIC / "_base.css").read_text(encoding="utf-8"), html + bridge)
    gateway = json.dumps(public_url.rstrip("/")).replace("<", "\\u003c")
    html = html.replace("/*@BASE@*/", base).replace("/*@BRIDGE@*/", bridge).replace('"@GATEWAY@"', gateway)
    return shipped(html)


_CSS_COMMENT = re.compile(r"/\*.*?\*/", re.DOTALL)
_CSS_NAME = re.compile(r"[.#]([A-Za-z][\w-]*)")
_CSS_NOT = re.compile(r":not\([^()]*\)")
_WORD = re.compile(r"(?<![\w.-])[A-Za-z][\w-]*")


def used_rules(css: str, page: str) -> str:
    return _used(css, {*_WORD.findall(page), *(c for c in set(page) if c.isalpha())})


def _used(css: str, words: set[str]) -> str:
    out: list[str] = []
    i, n = 0, len(css)
    while i < n:
        start = css.find("{", i)
        if start < 0:
            out.append(css[i:])
            break
        depth, end = 0, start
        while end < n:
            depth += {"{": 1, "}": -1}.get(css[end], 0)
            if depth == 0:
                break
            end += 1
        head = _CSS_COMMENT.sub("", css[i:start]).strip()
        if head.startswith(("@media", "@container")):
            inner = _used(css[start + 1 : end], words)
            if inner.strip():
                out.append(css[i : start + 1] + inner + "}")
        elif head.startswith("@") or any(
            words.issuperset(_CSS_NAME.findall(_CSS_NOT.sub("", group))) for group in head.split(",")
        ):
            out.append(css[i : end + 1])
        i = end + 1
    return "".join(out)


_COMMENT_LINES = re.compile(r"^[ \t]*/\*(?:(?!\*/).)*\*/[ \t]*\n", re.MULTILINE | re.DOTALL)


_STYLE = re.compile(r"<style>.*?</style>", re.DOTALL)
_CSS_LINE_END = re.compile(r"(?<=[{};,])\n|\n(?=\})")


def shipped(html: str) -> str:
    html = _COMMENT_LINES.sub("", html)
    kept = (line.strip() for line in html.split("\n"))
    html = "\n".join(line for line in kept if line and not line.startswith("//")) + "\n"
    return _STYLE.sub(lambda m: _CSS_LINE_END.sub("", m[0]).replace(";}", "}"), html)


def _add_card(
    apps: Apps,
    uri: str,
    html: str,
    *,
    name: str,
    title: str,
    description: str,
    csp: ResourceCsp,
    prefers_border: bool,
) -> None:
    ui: dict[str, Any] = {
        "csp": csp.model_dump(by_alias=True, exclude_none=True),
        "prefersBorder": prefers_border,
    }
    widget_csp = {
        "connect_domains": csp.connect_domains or [],
        "resource_domains": csp.resource_domains or [],
    }
    apps.add_resource(
        TextResource(
            uri=uri,
            name=name,
            title=title,
            description=description,
            meta={"ui": ui, "openai/widgetCSP": widget_csp},
            text=html,
        )
    )


def add_card_resources(apps: Apps, public_url: str) -> None:
    gateway = _origin(public_url)
    _add_card(
        apps,
        PRINTINGS_CARD_URI,
        card_html("printings-card"),
        name="printings-card",
        title="Printings of a card",
        description="Every printing of one card with its picture; tap one to pick it.",
        csp=ResourceCsp(resource_domains=list(CARD_IMAGE_HOSTS), connect_domains=[gateway, SCRYFALL_API]),
        prefers_border=True,
    )
    _add_card(
        apps,
        PICKER_CARD_URI,
        card_html("picker-card"),
        name="picker-card",
        title="Recognized cards",
        description="The cards a list or photo resolved to; keep, drop or pick among the candidates.",
        csp=ResourceCsp(resource_domains=list(CARD_IMAGE_HOSTS), connect_domains=[SCRYFALL_API]),
        prefers_border=True,
    )
    _add_card(
        apps,
        DECK_CARD_URI,
        card_html("deck-card"),
        name="deck-card",
        title="Deck",
        description="A deck by category with card pictures; tap a card for its rules text.",
        csp=ResourceCsp(resource_domains=list(CARD_IMAGE_HOSTS), connect_domains=[gateway, SCRYFALL_API]),
        prefers_border=True,
    )
    _add_card(
        apps,
        WAITING_CARD_URI,
        card_html("waiting-card", public_url),
        name="waiting-card",
        title="Waiting changes",
        description=(
            "The changes waiting for the user's approval, each with Apply and Reject, "
            "and one Apply for all of them."
        ),
        csp=ResourceCsp(),
        prefers_border=True,
    )
    _add_card(
        apps,
        ACCOUNT_CARD_URI,
        card_html("account-card"),
        name="account-card",
        title="Account",
        description="What the gateway knows about the signed-in member, with a button to the Account page.",
        csp=ResourceCsp(),
        prefers_border=True,
    )
    _add_card(
        apps,
        COMPARE_CARD_URI,
        card_html("compare-card", public_url),
        name="compare-card",
        title="Deck comparison",
        description="Cards in one deck only, the other only or both, and the statistics that differ.",
        csp=ResourceCsp(),
        prefers_border=True,
    )
    _add_card(
        apps,
        STATS_CARD_URI,
        card_html("stats-card", public_url),
        name="stats-card",
        title="Deck statistics",
        description="A deck's mana curve, colors, price, legality and bracket estimate.",
        csp=ResourceCsp(),
        prefers_border=True,
    )
    _add_card(
        apps,
        DECK_LIST_CARD_URI,
        card_html("deck-list-card", public_url),
        name="deck-list-card",
        title="Decks",
        description="A list of decks with their covers, format and owner; tap one to open it.",
        csp=ResourceCsp(resource_domains=list(CARD_IMAGE_HOSTS)),
        prefers_border=True,
    )
    _add_card(
        apps,
        SCAN_CARD_URI,
        card_html("scan-card", public_url),
        name="scan-card",
        title="Scan session",
        description="The cards a scan recognized, the items that need a look, and a link to the Scan page.",
        csp=ResourceCsp(resource_domains=list(CARD_IMAGE_HOSTS)),
        prefers_border=True,
    )


def _origin(url: str) -> str:
    u = urlparse(url)
    return f"{u.scheme}://{u.netloc}"


UI_EXTENSION = "io.modelcontextprotocol/ui"
LINK_CONTEXT = "card-link"
LINK_MAX_USES = 20
LINK_CACHE_SIZE = 512
LINK_USES_SIZE = 8192


class CardLinks:
    def __init__(self, secret_key: str, public_url: str, *, ttl: int = LINK_TTL):
        self.fernet = Fernet(secret_key.encode())
        self.public_url = public_url.rstrip("/")
        self.ttl = ttl
        self._uses: OrderedDict[str, tuple[int, int, str]] = OrderedDict()
        self._cache: OrderedDict[str, tuple[dict[str, Any], float]] = OrderedDict()
        self._dropped_upto: dict[str, int] = {}
        self._lock = threading.Lock()

    def use(self, token: str, sub: str = "") -> bool:
        now = time.time()
        with self._lock:
            entry = self._uses.get(token)
            if entry is None and (
                token in self._cache or self._issued(token) <= self._dropped_upto.get(sub, 0)
            ):
                return False
            uses, issued, _ = entry or (0, self._issued(token), sub)
            if uses >= LINK_MAX_USES:
                return False
            self._uses[token] = (uses + 1, issued, sub)
            self._uses.move_to_end(token)
            if len(self._uses) > LINK_USES_SIZE:
                self._squeeze(now)
            return True

    def _squeeze(self, now: float) -> None:
        for old in [t for t, (_, at, _s) in self._uses.items() if self._expired(at, now)]:
            self._uses.pop(old, None)
        horizon = int(now) - self.ttl - 1
        self._dropped_upto = {s: t for s, t in self._dropped_upto.items() if t >= horizon}
        while len(self._uses) > LINK_USES_SIZE:
            busiest = Counter(s for _, _, s in self._uses.values()).most_common(1)[0][0]
            old = next(t for t, (_, _, s) in self._uses.items() if s == busiest)
            del self._uses[old]
            self._dropped_upto[busiest] = max(self._dropped_upto.get(busiest, 0), self._issued(old))

    def _expired(self, issued: int, now: float) -> bool:
        return issued + self.ttl < int(now)

    def _issued(self, token: str) -> int:
        try:
            return self.fernet.extract_timestamp(token)
        except (InvalidToken, ValueError, TypeError):
            return 0

    def cached(self, token: str) -> dict[str, Any] | None:
        with self._lock:
            hit = self._cache.get(token)
            if hit is None or time.time() - hit[1] > self.ttl:
                return None
            return hit[0]

    def remember(self, token: str, data: dict[str, Any]) -> None:
        with self._lock:
            self._cache[token] = (data, time.time())
            self._cache.move_to_end(token)
            while len(self._cache) > LINK_CACHE_SIZE:
                self._cache.popitem(last=False)

    def issue(self, sub: str, kind: str, ref: str) -> str:
        if kind not in LINK_KINDS:
            raise ValueError(f"unknown link kind {kind!r}")
        payload = json.dumps(
            {"c": LINK_CONTEXT, "s": sub, "k": kind, "r": str(ref), "t": int(time.time())},
            separators=(",", ":"),
        )
        token = self.fernet.encrypt(payload.encode()).decode()
        return f"{self.public_url}{LINK_PATH}{token}"

    def open(self, token: str) -> dict[str, str] | None:
        if not token or len(token) > 1024:
            return None
        try:
            raw = self.fernet.decrypt(token.encode(), ttl=self.ttl)
            data = json.loads(raw)
        except (InvalidToken, ValueError, TypeError):
            return None
        if not isinstance(data, dict) or data.get("c") != LINK_CONTEXT or data.get("k") not in LINK_KINDS:
            return None
        sub, ref = data.get("s"), data.get("r")
        if not isinstance(sub, str) or not isinstance(ref, str) or not sub or not ref:
            return None
        return {"sub": sub, "kind": str(data["k"]), "ref": ref}


def with_card(data: dict[str, Any], card: dict[str, Any] | None) -> CallToolResult:
    meta = {CARD_META_KEY: card} if card else None
    return CallToolResult(
        content=[TextContent(type="text", text=pydantic_core.to_json(data, fallback=str).decode())],
        structured_content=data,
        _meta=meta,
    )


FIXED_MESSAGES = {
    "not_found": "The card behind this link no longer exists.",
    "invalid": "The card behind this link no longer exists.",
    "not_linked": refusals.not_linked(),
    "rate_limited": f"{outage('slow_down', 'Scryfall')} Ask your assistant for the printings again.",
    "unavailable": "The data behind this link could not be loaded right now.",
}


def _status(kind: str) -> int:
    return 404 if kind in ("not_found", "forbidden", "invalid") else 429 if kind == "rate_limited" else 503


def add_card_routes(server: MCPServer, state: AppState, links: CardLinks) -> None:
    headers = {
        "Access-Control-Allow-Origin": "*",
        "Access-Control-Allow-Methods": "GET, OPTIONS",
        "Access-Control-Allow-Headers": "Accept",
        "Access-Control-Max-Age": "600",
        "Cache-Control": "private, no-store",
        "X-Content-Type-Options": "nosniff",
    }

    def fail(error: str, message: str, status: int) -> Response:
        return JSONResponse({"ok": False, "error": error, "message": message}, status, headers=headers)

    @server.custom_route(LINK_PATH + "{token}", methods=["GET", "OPTIONS"], include_in_schema=False)
    async def card_data(request: Request) -> Response:
        if request.method == "OPTIONS":
            return Response(status_code=204, headers=headers)
        token = request.path_params.get("token", "")
        link = links.open(token)
        if link is None:
            return fail("expired", "This card's link is no longer valid; ask for the data again.", 404)
        if not links.use(token, link["sub"]):
            return fail("expired", "This card's link has been used up; ask for the data again.", 404)
        sub = link["sub"]
        user = state.db.get_user(sub)
        if user is None or user.get("disabled_at"):
            return fail("forbidden", "This member can no longer use the gateway.", 403)
        if state.membership is not None:
            from .membership import Membership

            if await state.membership.check(sub) is not Membership.ALLOWED:
                return fail("forbidden", "This member can no longer use the gateway.", 403)
        if state.metrics is not None:
            state.metrics.record("card", link["kind"], sub)
        cached = links.cached(token)
        if cached is not None:
            return JSONResponse({"ok": True, **cached}, headers=headers)
        scan = state.scan
        if scan is None:
            return fail("unavailable", "Card lookups are not available on this gateway.", 503)
        from .scan.service import ScanError

        try:
            out = await scan.printings(link["ref"], owner=sub)
        except ScanError as exc:
            kind = str(exc.kind)
            return fail(kind, FIXED_MESSAGES.get(kind, FIXED_MESSAGES["unavailable"]), _status(kind))
        data = {"oracle_id": link["ref"], **out}
        if out.get("from_local_copy"):
            return JSONResponse({"ok": True, **data}, headers={**headers, "Cache-Control": "no-store"})
        links.remember(token, data)
        return JSONResponse({"ok": True, **data}, headers=headers)


def client_elicits_forms(ctx: Any) -> bool:
    caps = getattr(ctx, "client_capabilities", None)
    elicitation = getattr(caps, "elicitation", None) if caps is not None else None
    if elicitation is None:
        return False
    extensions = getattr(caps, "extensions", None) or {}
    if isinstance(extensions, dict) and UI_EXTENSION in extensions:
        return False
    form = getattr(elicitation, "form", None)
    url = getattr(elicitation, "url", None)
    return form is not None or url is None


MAX_FORM_QUESTIONS = 8


async def ask_choices(ctx: Any, message: str, questions: list[dict[str, Any]]) -> dict[str, str] | None:
    if not questions or not client_elicits_forms(ctx):
        return None
    props: dict[str, Any] = {}
    for q in questions[:MAX_FORM_QUESTIONS]:
        options = [str(o)[:200] for o in q.get("options", []) if o][:20]
        if not options:
            continue
        props[str(q["key"])] = {
            "type": "string",
            "title": str(q.get("title", q["key"]))[:120],
            "enum": options,
        }
    if not props:
        return None
    schema = {"type": "object", "properties": props}
    try:
        answer = await ctx.session.elicit(message[:1000], schema, related_request_id=ctx.request_id)
    except Exception:
        return None
    if getattr(answer, "action", None) != "accept":
        return None
    content = getattr(answer, "content", None) or {}
    if hasattr(content, "model_dump"):
        content = content.model_dump()
    if not isinstance(content, dict):
        return None
    out: dict[str, str] = {}
    for key, spec in props.items():
        value = content.get(key)
        if isinstance(value, str) and value in spec["enum"]:
            out[key] = value
    return out


__all__ = [
    "ACCOUNT_CARD_URI",
    "CARD_META_KEY",
    "COMPARE_CARD_URI",
    "DECK_CARD_URI",
    "DECK_LIST_CARD_URI",
    "LINK_PATH",
    "LINK_TTL",
    "PICKER_CARD_URI",
    "PRINTINGS_CARD_URI",
    "SCAN_CARD_URI",
    "STATS_CARD_URI",
    "CardLinks",
    "add_card_resources",
    "add_card_routes",
    "ask_choices",
    "card_html",
    "client_elicits_forms",
    "tool_meta",
    "with_card",
]
