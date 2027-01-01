from __future__ import annotations

import asyncio
import base64
import hashlib
import hmac
import json
import secrets
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from mcp.server.apps import Apps, ResourceCsp

from .archidekt import drops_formatting, words_only_note
from .digits import is_digits
from .tidy import tidy_value

CARD_URI = "ui://mtg-assistant-gateway/proposal-card"
CARD_PATH = Path(__file__).parent / "static" / "cards" / "proposal-card.html"
APPROVAL_META_KEY = "mtg/approval"
APPROVAL_SET_META_KEY = "mtg/approval_set"
APPROVALS_META_KEY = "mtg/approvals"
CARD_SEQ_META_KEY = "mtg/card_seq"
CARD_IMAGE_HOSTS = ["https://api.scryfall.com", "https://cards.scryfall.io"]
APPROVE_DECISIONS = ("approve", "reject")
BROWSER_WAIT_SECONDS = 45.0
BROWSER_POLL_SECONDS = 2.0
CARD_ROWS = 8
TEXT_DIFF_LINES = 40
MORE_TEXT = (
    "This result lists only the first changes. proposal_status with full true lists them all "
    "(no card); the user's card and review page show them all too."
)

CARD_TOOL_META: dict[str, Any] = {"ui": {"resourceUri": CARD_URI}, "ui/resourceUri": CARD_URI}
CONFIRM_TOOL_META: dict[str, Any] = {
    "ui": {"visibility": ["app"]},
    "openai/visibility": "private",
    "openai/widgetAccessible": True,
}
CARD_READ_META: dict[str, Any] = dict(CONFIRM_TOOL_META)
APPLY_TOOL_META: dict[str, Any] = {"anthropic/requiresUserInteraction": True}


def card_seq_of(row: dict[str, Any], client: str | None) -> int:
    try:
        seqs = json.loads(row.get("card_seqs") or "{}")
    except ValueError:
        return 0
    n = seqs.get(str(client or "")) if isinstance(seqs, dict) else None
    return int(n) if isinstance(n, int) and not isinstance(n, bool) else 0


def card_approval(
    data: dict[str, Any], *, decks: Any, sub: str, in_chat: bool, reader_seq: int | None = None
) -> tuple[str | None, bool]:
    from .decks import current_client

    if not (
        in_chat
        and data.get("state") == "pending"
        and data.get("proposal_id")
        and (data.get("ok") or data.get("error") == "browser_required")
    ):
        return None, False
    row = decks.db.get_proposal(str(data["proposal_id"]), sub)
    if row is None or not decks.card_may_approve(row):
        return None, False
    creator = row.get("created_by_client")
    if not creator or creator != current_client.get():
        return None, True
    if reader_seq is not None and reader_seq < card_seq_of(row, creator):
        return None, False
    shown = data.get("version")
    return decks.approval_for(sub, row, version=int(shown) if shown else None), False


def proposal_tool_result(
    data: dict[str, Any],
    *,
    decks: Any,
    sub: str,
    in_chat: bool,
    drawn: bool = False,
    rows_limit: int | None = CARD_ROWS,
    reader_seq: int | None = None,
) -> Any:
    from mcp_types import CallToolResult, TextContent

    from .decks import current_client
    from .pages import card_summary

    seq = 0
    if data.get("proposal_id") and (data.get("ok") or data.get("error") == "browser_required"):
        if drawn:
            seq = decks.db.next_card_seq(str(data["proposal_id"]), sub, current_client.get())
        else:
            row = decks.db.get_proposal(str(data["proposal_id"]), sub)
            seq = card_seq_of(row, current_client.get()) if row is not None else 0
    data = {k: v for k, v in data.items() if k != "card_seq"}
    approval, other_app = card_approval(data, decks=decks, sub=sub, in_chat=in_chat, reader_seq=reader_seq)
    if other_app:
        data = {**data, "card_other_app": True}
    meta: dict[str, Any] | None = {APPROVAL_META_KEY: approval} if approval else None
    if seq:
        meta = {**(meta or {}), CARD_SEQ_META_KEY: seq}
    if in_chat and data.get("state") == "pending":
        info, apply_all = deck_waiting(data, decks=decks, sub=sub)
        if info:
            data = {**data, "deck_waiting": info}
        if apply_all and approval:
            meta = {**(meta or {}), APPROVAL_SET_META_KEY: apply_all}
    words = card_summary(data) if isinstance(data.get("diff"), str) else ""
    data = bounded(with_words_note(data), rows_limit)
    return CallToolResult(
        content=[TextContent(type="text", text=proposal_text(data))],
        structured_content={**data, "card_summary": words} if words else data,
        _meta=meta,
    )


def rows_summary(rows: list[Any]) -> dict[str, Any]:
    adds = removes = others = 0
    groups: dict[str, int] = {}
    for r in rows:
        if not isinstance(r, dict):
            continue
        kind = str(r.get("kind") or "")
        if kind == "change" and str(r.get("before")) == str(r.get("after")):
            kind = "same"
        elif kind == "category" and r.get("leaves"):
            kind = "remove"
        elif kind == "category" and r.get("enters"):
            kind = "add"
        groups[kind] = groups.get(kind, 0) + 1
        qty = r.get("qty") if isinstance(r.get("qty"), int) else 0
        if r.get("kind") == "add":
            adds += qty
        elif r.get("kind") == "remove":
            removes += qty
        elif kind != "same":
            others += 1
    return {"adds": adds, "removes": removes, "others": others, "rows": len(rows), "groups": groups}


def bounded(data: dict[str, Any], rows_limit: int | None) -> dict[str, Any]:
    if rows_limit is None:
        return data
    out = dict(data)
    rows = out.get("rows")
    if isinstance(rows, list) and len(rows) > rows_limit:
        out["rows"] = rows[:rows_limit]
        out["rows_total"] = len(rows)
        out["rows_summary"] = rows_summary(rows)
    diff = [ln for ln in str(out.get("diff") or "").splitlines()]
    if len(diff) > TEXT_DIFF_LINES:
        out["diff"] = "\n".join(diff[:TEXT_DIFF_LINES])
        out["diff_lines_total"] = len(diff)
    changes = out.get("changes")
    if isinstance(changes, list) and len(changes) > TEXT_DIFF_LINES:
        out["changes"] = changes[:TEXT_DIFF_LINES]
        out["changes_total"] = len(changes)
    elif isinstance(changes, dict) and isinstance(changes.get("cards"), list):
        cards = changes["cards"]
        if len(cards) > rows_limit:
            out["changes"] = {**changes, "cards": cards[:rows_limit], "cards_total": len(cards)}
    if any(k in out for k in ("rows_total", "diff_lines_total", "changes_total")) or (
        isinstance(out.get("changes"), dict) and "cards_total" in out["changes"]
    ):
        out["more"] = MORE_TEXT
    return out


_COMMENT_WRITES = ("comment_post", "comment_edit")


def stored_words_note(p: dict[str, Any]) -> str | None:
    if p.get("state") in ("rejected", "expired"):
        return None
    changes = p.get("changes") if isinstance(p.get("changes"), dict) else {}
    if p.get("kind") == "details" and drops_formatting(changes.get("description")):
        return words_only_note("description")
    if (
        p.get("kind") == "action"
        and changes.get("action") in _COMMENT_WRITES
        and drops_formatting(changes.get("text"))
    ):
        return words_only_note("comment")
    return None


def with_words_note(data: dict[str, Any], note: str | None = None) -> dict[str, Any]:
    note = note or stored_words_note(data)
    if note and data.get("ok") is not False:
        return {**data, "note": note}
    return data


_TEXT_SKIP = ("rows", "changes", "diff", "card_seq")


def proposal_text(data: dict[str, Any]) -> str:
    import pydantic_core

    def one_line(v: Any) -> str:
        if isinstance(v, bool):
            return "true" if v else "false"
        if isinstance(v, (dict, list)):
            return pydantic_core.to_json(v, fallback=str).decode()
        return " ".join(str(v).split())

    data = tidy_value(data)
    lines: list[str] = []
    skip = set(_TEXT_SKIP)
    if data.get("ok") is False:
        lines.append(
            "Not done: " + one_line(data.get("message") or data.get("error") or "the gateway refused.")
        )
        skip.add("message")
    elif data.get("proposal_id"):
        deck = one_line(data.get("deck_name") or data.get("deck_id"))
        head = f"Proposal {one_line(data['proposal_id'])} for {deck}: {one_line(data.get('state'))}"
        if data.get("risk"):
            head += f", {one_line(data['risk'])} risk"
            if data.get("risk_reason"):
                head += f" ({one_line(data['risk_reason'])})"
        if data.get("press_reason"):
            head += f"; it waits for the user's own press: it {one_line(data['press_reason'])}"
        lines.append(head + ".")
        if data.get("review_url"):
            lines.append("review_url: " + one_line(data["review_url"]))
            skip.add("review_url")
    diff = [ln for ln in str(data.get("diff") or "").splitlines() if ln.strip()]
    if diff:
        lines += ["", "Changes:", *("  " + ln for ln in diff)]
        total = data.get("diff_lines_total")
        if isinstance(total, int) and total > len(diff):
            lines.append(f"  … and {total - len(diff)} more (proposal_status with full true lists them all)")
    rest = [f"{k}: {one_line(v)}" for k, v in data.items() if k not in skip and v not in (None, "", [], {})]
    if rest:
        lines += ["", "Details:", *rest]
    return "\n".join(lines)


def _maker(label: Any) -> str:
    s = str(label or "")
    if s.startswith("app: "):
        return s[5:].rsplit(" (", 1)[0] or "an assistant"
    return {"browser": "the user, in their browser", "admin": "the administrator"}.get(s, s or "unknown")


def waiting_text(data: dict[str, Any]) -> str:
    if data.get("ok") is False:
        return proposal_text(data)

    def one(v: Any) -> str:
        return " ".join(str(v).split()).rstrip(".")

    rows = [x for x in data.get("waiting") or [] if isinstance(x, dict)]
    where = f"on {one(data['deck_name'] or data['deck_id'])}" if data.get("deck_id") else "across all decks"
    if not rows:
        return f"Nothing waits for the user's approval {where}."
    n, own = len(rows), int(data.get("own_count") or 0)
    lines = [
        f"{n} change{'s' if n != 1 else ''} wait{'s' if n == 1 else ''} for the user's approval {where} "
        f"({own} yours), oldest first:"
    ]
    for x in rows:
        head = f"#{x['board_no']}" if x.get("board_no") else "-"
        bits = [one(x.get("deck_name") or x.get("deck_id"))] if not data.get("deck_id") else []
        bits.append(f"version {x.get('version') or 1}")
        if x.get("risk"):
            bits.append(f"{one(x['risk'])} risk")
        bits.append("yours" if x.get("own") else f"by {_maker(x.get('created_by'))}")
        line = f"{head} ({', '.join(bits)}): {one(x.get('summary') or '')}"
        if x.get("what_changed"):
            line += f". Last change: {one(x['what_changed'])}"
        if x.get("status_reason"):
            line += f". {one(x['status_reason'])}"
        if x.get("link_note"):
            line += f". {one(x['link_note'])}"
        if x.get("review_page_only"):
            line += ". Only on its review page"
        if x.get("not_in_apply_all"):
            line += ". Not applied together with the others"
        lines.append(f"{line}. proposal_id {x['proposal_id']}, review_url {x['review_url']}")
    lines.append(f"review_all_url: {data.get('review_all_url')}")
    if data.get("writes_enabled") is False:
        lines.append("Archidekt writes are switched off on this gateway: nothing can be applied now.")
    return "\n".join(lines)


def approval_code(
    secret: str,
    *,
    proposal_id: str,
    sub: str,
    client_id: str,
    created_at: int,
    version: int = 1,
    card_seq: int = 0,
) -> str:
    parts = ["mtg-approval", proposal_id, sub, client_id or "", str(int(created_at))]
    if int(version or 1) > 1:
        parts.append(f"v{int(version)}")
    if int(card_seq or 0) > 0:
        parts.append(f"c{int(card_seq)}")
    msg = "\x00".join(parts).encode()
    digest = hmac.new(secret.encode(), msg, hashlib.sha256).digest()[:24]
    return base64.urlsafe_b64encode(digest).decode().rstrip("=")


def approval_set_code(secret: str, *, sub: str, client_id: str, items: list[tuple[str, int]]) -> str:
    parts = ["mtg-approval-set", sub, client_id or ""]
    parts += [f"{pid}:{int(v)}" for pid, v in sorted((str(p), int(v or 1)) for p, v in items)]
    msg = "\x00".join(parts).encode()
    digest = hmac.new(secret.encode(), msg, hashlib.sha256).digest()[:24]
    return base64.urlsafe_b64encode(digest).decode().rstrip("=")


def deck_waiting(data: dict[str, Any], *, decks: Any, sub: str) -> tuple[dict[str, Any] | None, Any]:
    from .decks import current_client

    pid, deck_id = data.get("proposal_id"), data.get("deck_id")
    if data.get("state") != "pending" or not pid or not is_digits(str(deck_id or "")):
        return None, None
    client = current_client.get()
    rows = [r for r in decks.db.pending_board(sub, str(deck_id))]
    others = [r for r in rows if r["id"] != pid]
    if not others:
        return None, None
    mine = [r for r in rows if client and r.get("created_by_client") == client]
    apps: dict[str, int] = {}
    for r in others:
        if r.get("created_by_client") != client:
            label = decks._creator_label(r.get("created_by_client"))
            name = label[5:].rsplit(" (", 1)[0] if label.startswith("app: ") else "you"
            apps[name] = apps.get(name, 0) + 1
    info: dict[str, Any] = {
        "earlier": len(others),
        "same_app": len(mine),
        "other_apps": [{"app": a, "count": n} for a, n in sorted(apps.items())],
        "review_all_url": f"{decks.settings.public_url}/proposals#deck-{deck_id}",
        **({"this_app": decks._creator_label(client)} if client else {}),
    }
    full = [decks.db.get_proposal(r["id"], sub) or {} for r in mine]
    items = [(r["id"], int(r.get("version") or 1)) for r in full if r and decks.in_apply_all(sub, r)]
    if len(items) < 2 or not client:
        return info, None
    out = [r for r in full if r and decks.card_may_approve(r) and not decks.in_apply_all(sub, r)]
    info["left_out"] = sum(1 for r in out if r["id"] != pid)
    info["left_out_nos"] = [r["board_no"] for r in out if r["id"] != pid and r.get("board_no")]
    if any(r["id"] == pid for r in out):
        info["this_left_out"] = True
    keys = (
        "proposal_id",
        "board_no",
        "summary",
        "status",
        "status_reason",
        "status_at",
        "version",
        "changed_by",
        "changed_by_apps",
        "what_changed",
    )
    in_set = {pid for pid, _v in items}
    lines = [
        {k: x[k] for k in keys if k in x}
        for x in decks.board_lines(sub, str(deck_id))
        if x["proposal_id"] in in_set
    ]
    code = approval_set_code(decks.settings.session_secret, sub=sub, client_id=client, items=items)
    return info, {"ids": [i for i, _v in items], "code": code, "lines": lines}


def approval_matches(expected: str, given: Any) -> bool:
    if not isinstance(given, str) or not given or len(given) > 64:
        return False
    return hmac.compare_digest(expected.encode(), given.encode())


def card_html() -> str:
    from .cards import card_html as inline

    return inline("proposal-card")


def apps_extension(public_url: str | None = None) -> Apps:
    apps = Apps()
    apps.add_html_resource(
        CARD_URI,
        card_html(),
        name="proposal-card",
        title="Deck change proposal",
        description="Shows a proposal's exact change and lets the user approve or reject it.",
        csp=ResourceCsp(resource_domains=list(CARD_IMAGE_HOSTS)),
        prefers_border=True,
    )
    if public_url:
        from .cards import add_card_resources

        add_card_resources(apps, public_url)
    return apps


def client_elicits_urls(ctx: Any) -> bool:
    caps = getattr(ctx, "client_capabilities", None)
    elicitation = getattr(caps, "elicitation", None) if caps is not None else None
    return elicitation is not None and getattr(elicitation, "url", None) is not None


async def apply_on_review_page(
    ctx: Any,
    describe: Callable[[], dict[str, Any]],
    *,
    wait_seconds: float = BROWSER_WAIT_SECONDS,
    poll_seconds: float = BROWSER_POLL_SECONDS,
    sleep: Callable[[float], Any] = asyncio.sleep,
) -> dict[str, Any] | None:
    if not client_elicits_urls(ctx):
        return None
    p = describe()
    elicitation_id = secrets.token_urlsafe(9)
    try:
        answer = await ctx.elicit_url(
            "Open the gateway's review page to approve or reject this deck change. Nothing is sent "
            "to Archidekt until you press Apply there.",
            p["review_url"],
            elicitation_id,
        )
    except Exception:
        return None
    if getattr(answer, "action", None) != "accept":
        return {
            "ok": False,
            "error": "browser_required",
            "message": "The user did not open the review page. Nothing was sent to Archidekt. They can "
            "open the review URL themselves and press Apply there.",
            "review_url": p["review_url"],
            "state": p["state"],
        }
    deadline = time.monotonic() + wait_seconds
    while p["state"] == "pending" and time.monotonic() < deadline:
        await sleep(poll_seconds)
        p = describe()
    session = getattr(ctx, "session", None)
    if session is not None and hasattr(session, "send_elicit_complete"):
        try:
            await session.send_elicit_complete(elicitation_id)
        except Exception:
            pass
    if p["state"] == "pending":
        return {
            "ok": False,
            "error": "browser_pending",
            "message": "The review page was opened but the proposal is still pending. Ask the user "
            "whether they pressed Apply there, then call proposal_status; nothing was sent yet.",
            **p,
        }
    return {"ok": p["state"] == "applied", **p}
