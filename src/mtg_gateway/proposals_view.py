from __future__ import annotations

import time
from collections.abc import Mapping
from typing import Any
from urllib.parse import urlencode

from . import ui
from .busy import outage
from .clickguard import GUARD_SCRIPT
from .db import RISK_REASON_KEY
from .decks import ADMIN_CLIENT, BROWSER_CLIENT, UNDO_KINDS
from .digits import is_digits
from .history_view import when_since
from .modes import NO_ROWS_REASON, UNJUDGED
from .theme import esc
from .waiting_strip import NUMBER_CSS, change_summary, change_words, count_stays, line_for, numbered

BY_APP_WIDGET = False
PRESS_TITLE = "Only you can apply"
PRESS_DETAIL = "A delete, or a change that needs your press: the assistant never applies these."

SHOWS = (
    ("waiting", "Waiting"),
    ("needs_look", "Needs a look"),
    ("applied", "Applied"),
    ("rejected", "Rejected"),
    ("closed", "Expired, withdrawn, replaced"),
    ("failed", "Failed"),
    ("all", "All"),
)
RISKS = (
    ("", "Any risk"),
    ("low", "Low"),
    ("high", "High"),
    ("your_press", "Needs your press"),
    ("delete", "Deletes a deck"),
)
PRESS_FILTER = ("press", "Needs your press or deletes a deck")
RISK_CODES = {
    "low": ("low",),
    "high": ("high",),
    "your_press": ("consent",),
    "delete": ("destructive",),
    "press": ("consent", "destructive"),
}
WHENS = (
    ("", "Any time"),
    ("today", "Proposed today"),
    ("7d", "Proposed in 7 days"),
    ("30d", "Proposed in 30 days"),
)
YOU, ADMIN = "you", "admin"
FROM_YOU, FROM_ADMIN, ADMIN_ROW = "You", "The administrator", "Administrator"
NO_APP_NAME = "An assistant"
OTHER_APP = "Other"
_MID = {
    NO_APP_NAME: "an assistant",
    FROM_YOU: "you",
    FROM_ADMIN: "the administrator",
    OTHER_APP: "another app",
}
ARCHIDEKT_REFUSALS = frozenset(
    {"auth", "forbidden", "not_found", "rate_limited", "contract", "invalid", "edit"}
)
NOT_APPLIED = "Could not be applied"
REASON_SHOWN = 80

PAGE_SUB = (
    "Every proposed change, yours and your assistants'. Past ones stay 30 days (at most 100), applied ones "
    "a year."
)
PAGER_NOTE = "past proposals are kept 30 days (at most 100), applied ones a year"
WAITING_NOTE = (
    "Check the changes to apply or reject. One that no longer fits its deck is not sent and waits "
    "as Needs a look."
)
UNTIED = "Not tied to one of your decks"
UPDATED_SHORT = "Updated: still does what was reviewed"
EXPIRE_SOON = 2 * 86400

_UNTIED_KINDS = ("create_deck", "clone", "collection", "lists")
_DECK_ACTIONS = ("collaborator_add", "collaborator_remove", "delete_deck", "purge_removed")

WAIT_COLS = ("var(--chk-col) minmax(0,1fr) auto",) * 3
ALL_COLS = ("minmax(0,1fr) auto",) * 3


def _pager_note() -> str:
    return f"{PAGER_NOTE[:1].upper()}{PAGER_NOTE[1:]}."


def read_query(params: Any) -> dict[str, Any]:

    def one(name: str, allowed: set[str], default: str = "") -> str:
        v = str(params.get(name) or "").strip().lower()
        return v if v in allowed else default

    try:
        offset = int(params.get("offset") or 0)
    except ValueError:
        offset = 0
    deck = str(params.get("deck_id") or "").strip()
    return {
        "show": one("show", {s for s, _ in SHOWS}, "waiting"),
        "deck_id": deck if is_digits(deck) and len(deck) <= 12 else "",
        "risk": one("risk", set(RISK_CODES)),
        "from": str(params.get("from") or "").strip()[:60],
        "when": one("when", {w for w, _ in WHENS if w}),
        "q": str(params.get("q") or "").strip()[:120],
        "group": one("group", {"deck"}),
        "order": one("order", {"old"}),
        "check": one("check", {"low"}),
        "offset": max(0, min(offset, 5000)),
    }


DEFAULTS = {"show": "waiting"}


def query_string(query: dict[str, Any], **override: Any) -> str:
    q = {**query, **override}
    pairs = [(k, v) for k, v in q.items() if v not in ("", 0, None) and v != DEFAULTS.get(k)]
    return "?" + urlencode(pairs) if pairs else ""


def _order_only(query: dict[str, Any]) -> dict[str, Any]:
    return {k: query[k] for k in ("group", "order") if query.get(k)}


def _nothing_matches(show: str = "") -> str:
    if show:
        return ui.empty(
            "Nothing matches these filters",
            "Clear them to see this whole list.",
            ui.button_link("Clear filters", "/proposals" + query_string({"show": show})),
        )
    return ui.empty(
        "Nothing matches these filters",
        "Clear them to see every change that waits.",
        ui.button_link("Show what waits", "/proposals"),
    )


def _nothing_waiting() -> str:
    return ui.empty(
        "Nothing is waiting for your approval",
        "Ask your assistant to propose a deck change and it will appear here for review.",
    )


def _span(seconds: float) -> str:
    s = max(0, int(seconds))
    if s < 3600:
        return f"{max(1, s // 60)} min"
    if s < 86400:
        return f"{s // 3600} h"
    days = s // 86400
    return f"{days} day{'' if days == 1 else 's'}"


def _summary(diff: str) -> str:
    return count_stays(change_summary(diff)) or "(no changes listed)"


class Names:
    def __init__(self, db: Any):
        self.db = db
        self._cache: dict[str, str] = {}

    def of(self, client: str | None) -> str | None:
        if not client:
            return None
        if client == BROWSER_CLIENT:
            return FROM_YOU
        if client == ADMIN_CLIENT:
            return FROM_ADMIN
        if client not in self._cache:
            self._cache[client] = str(self.db.client_name(client) or "").strip()[:60] or NO_APP_NAME
        return self._cache[client]

    @staticmethod
    def key(name: str | None) -> str:
        return {FROM_YOU: YOU, FROM_ADMIN: ADMIN}.get(name or "", name or "")


def _untied(db: Any, sub: str, row: dict[str, Any]) -> bool:
    if row.get("kind") in _UNTIED_KINDS or not is_digits(str(row.get("deck_id") or "")):
        return True
    if row.get("kind") == "action":
        full = db.get_proposal(row["id"], sub) or {}
        changes = full.get("changes")
        action = changes.get("action") if isinstance(changes, dict) else None
        return action not in _DECK_ACTIONS
    return False


def gather(state: Any, sub: str, *, now: float | None = None) -> dict[str, Any]:
    now = time.time() if now is None else now
    db, decks = state.db, state.decks
    names = Names(db)
    waiting_rows = db.pending_board(sub)
    index = db.proposal_index(sub)
    ids = [r["id"] for r in waiting_rows] + [r["id"] for r in index]
    clients = [r.get("created_by_client") for r in index] + [r.get("amended_by_client") for r in index]
    with db.read_ahead(sub, ids, clients):
        return _gathered(db, decks, names, sub, now, waiting_rows, index)


def _gathered(
    db: Any, decks: Any, names: Names, sub: str, now: float, waiting_rows: list, index: list
) -> dict:
    lines = {r["id"]: line_for(db, sub, r) for r in waiting_rows}
    items: list[dict[str, Any]] = []
    for r in index:
        seen = "expired" if r["state"] == "pending" and int(r["expires_at"] or 0) < now else r["state"]
        risk, why = r.get("risk"), ""
        if r["state"] in ("pending", "applying"):
            full = db.get_proposal(r["id"], sub)
            risk, why = decks.proposal_risk(sub, full) if full else (UNJUDGED, "")
            if risk == "high" and why == NO_ROWS_REASON:
                risk, why = UNJUDGED, ""
        elif not risk:
            full = db.get_proposal(r["id"], sub)
            risk, why = decks.stored_risk(full) if full else (UNJUDGED, "")
        elif isinstance(r.get("result"), dict):
            why = str(r["result"].get(RISK_REASON_KEY) or "")
        app = names.of(r.get("created_by_client"))
        item = {
            "id": r["id"],
            "kind": r.get("kind") or "edit",
            "deck_id": str(r.get("deck_id") or ""),
            "deck_name": r.get("deck_name") or str(r.get("deck_id") or ""),
            "state": seen,
            "status": r.get("status") if seen == "pending" else None,
            "risk": risk,
            "risk_why": why,
            "app": app,
            "client": r.get("created_by_client"),
            "from": Names.key(app),
            "created_at": int(r.get("created_at") or 0),
            "expires_at": int(r.get("expires_at") or 0),
            "applied_at": int(r.get("applied_at") or 0),
            "status_at": int(r.get("status_at") or 0),
            "version": int(r.get("version") or 1),
            "board_no": r.get("board_no"),
            "changed_by": names.of(r.get("amended_by_client")) if r.get("amended_by_client") else None,
            "snapshot_id": r.get("snapshot_id"),
            "has_undo": seen == "applied"
            and bool(r.get("snapshot_id"))
            and has_undo(db.get_proposal(r["id"], sub) if r.get("kind") == "details" else r),
            "result": r.get("result") if isinstance(r.get("result"), dict) else {},
            "summary": _summary(r.get("diff_text") or ""),
            "diff_text": str(r.get("diff_text") or ""),
            "untied": _untied(db, sub, r),
            "line": lines.get(r["id"]),
        }
        items.append(item)
    return {"items": items, "waiting_order": [r["id"] for r in waiting_rows], "names": names}


def _matches(it: dict[str, Any], query: dict[str, Any], since: int | None) -> bool:
    if query["deck_id"] and it["deck_id"] != query["deck_id"]:
        return False
    if query["risk"] and it["risk"] not in RISK_CODES[query["risk"]]:
        return False
    if query["from"] and it["from"].casefold() != query["from"].casefold():
        return False
    if since is not None and it["created_at"] < since:
        return False
    q = query["q"].casefold()
    told = "\n".join(change_words(x) for x in it["diff_text"].splitlines())
    return not q or any(q in str(x).casefold() for x in (it["deck_name"], it["diff_text"], told))


def _in_chip(it: dict[str, Any], show: str) -> bool:
    st = it["state"]
    if show == "waiting":
        return st == "pending"
    if show == "needs_look":
        return st == "pending" and it["status"] == "needs_look"
    if show == "closed":
        return st in ("expired", "withdrawn", "replaced")
    if show == "all":
        return True
    return st == show


def _undo_form(it: dict[str, Any], csrf: str | None, label: str, cls: str, *, named: bool = False) -> str:
    words = ui.named(label) if named else esc(label)
    return (
        "<form method='post' action='/proposals/undo' class='pr-undo'>"
        f"<input type='hidden' name='csrf' value='{esc(csrf or '')}'>"
        "<input type='hidden' name='action' value='preview'>"
        f"<input type='hidden' name='snapshot' value='{esc(it['snapshot_id'])}'>"
        f"<input type='hidden' name='applied' value='{esc(it['id'])}'>"
        f"<input type='hidden' name='after' value='{int(it['applied_at'] or 0)}'>"
        f"<button type='submit' class='{esc(cls)}'>{words}</button></form>"
    )


def undo_box_form(
    csrf: str | None, row: dict[str, Any], label: str = "Undo", cls: str = "btn", *, back: str = ""
) -> str:
    return (
        "<form method='post' action='/proposals/undo' class='undo' data-undo-box>"
        f"<input type='hidden' name='csrf' value='{esc(csrf or '')}'>"
        + (f"<input type='hidden' name='back' value='{esc(back)}'>" if back else "")
        + "<input type='hidden' name='action' value='preview'>"
        f"<input type='hidden' name='snapshot' value='{esc(str(row['snapshot_id']))}'>"
        f"<input type='hidden' name='applied' value='{esc(str(row['id']))}'>"
        f"<input type='hidden' name='after' value='{int(row.get('applied_at') or 0)}'>"
        f"<button class='{esc(cls)}'>{esc(label)}</button></form>"
    )


NOT_PUT_BACK = frozenset({"folder", "tags", "cover"})


def details_fields(p: Mapping[str, Any] | None) -> set[str]:
    if not p or p.get("kind") != "details":
        return set()
    return {str(r.get("field")) for r in p.get("rows") or []}


def has_undo(p: Mapping[str, Any] | None) -> bool:
    if not p or p.get("kind") not in UNDO_KINDS:
        return False
    fields = details_fields(p)
    return not fields or not fields <= NOT_PUT_BACK


def _undoable(it: dict[str, Any], csrf: str | None) -> bool:
    return bool(
        it["state"] == "applied"
        and it.get("has_undo", it["kind"] in UNDO_KINDS)
        and it["snapshot_id"]
        and csrf
    )


def _low_checkable(it: dict[str, Any]) -> bool:
    return it["state"] == "pending" and it["risk"] == "low" and it["status"] != "needs_look"


APP_COLOURS = ("var(--orange)", "var(--blue)", "var(--green)", "var(--text-muted)")


def widgets_html(data: dict[str, Any], query: dict[str, Any], csrf: str | None, *, now: float) -> str:
    items = data["items"]
    waiting = [it for it in items if it["state"] == "pending"]
    tied = [it for it in waiting if not it["untied"]]
    decks_n = len({it["deck_id"] for it in tied})
    untied_n = len(waiting) - len(tied)
    if waiting:
        bits = []
        if tied:
            bits.append(f"{len(tied)} on {decks_n} deck{'' if decks_n == 1 else 's'}")
        if untied_n:
            bits.append(f"{untied_n} not tied to a deck")
        facts = [", ".join(bits)]
        if not BY_APP_WIDGET:
            by_app: dict[str, int] = {}
            for it in waiting:
                name = it["app"] or OTHER_APP
                by_app[name] = by_app.get(name, 0) + 1
            if len(by_app) > 1:
                order = sorted(by_app.items(), key=lambda kv: (-kv[1], kv[0]))
                facts.append(", ".join(f"{n} from {_MID.get(name, name)}" for name, n in order))
        facts.append(f"oldest {_span(now - min(it['created_at'] for it in waiting))}")
        soon = [it["expires_at"] for it in waiting if it["expires_at"] > now]
        if soon:
            facts.append(f"next expires in {_span(min(soon) - now)}")
        det_html = ui.facts(facts)
    else:
        det_html = esc("Nothing is waiting.")
    low = sum(1 for it in waiting if _low_checkable(it))
    acts = (
        [
            ui.button_link(
                f"Check all low-risk ({low})",
                "/proposals" + query_string(_order_only(query), show="waiting", check="low") + "#waiting",
            )
        ]
        if low
        else []
    )
    w1 = ui.widget(
        "Waiting for you",
        "clock",
        len(waiting),
        unit="waiting",
        detail_html=det_html,
        actions=acts,
        tone="accent" if waiting else "",
    )
    look = [it for it in waiting if it["status"] == "needs_look"]
    if look:
        first = sorted(look, key=lambda it: it["created_at"])[0]
        no = f" #{first['board_no']}" if first.get("board_no") else ""
        why = (first.get("line") or {}).get("status_text") or ""
        det2 = f"{first['deck_name']}{no}" + (f": {why}" if why else "")
        acts2 = [ui.button_link("Open it", f"/proposals/{first['id']}")]
    else:
        det2, acts2 = "Nothing needs a look.", []
    w2 = ui.widget(
        "Needs a look", "alert", len(look), detail=det2, actions=acts2, tone="alert" if look else ""
    )
    press = sum(1 for it in waiting if it["risk"] == "consent")
    delete = sum(1 for it in waiting if it["risk"] == "destructive")
    det3 = (
        (ui.label_for("your_press", word=f"Your press {press}") if press else "")
        + (ui.label_for("delete", word=f"Delete {delete}") if delete else "")
        + f"<span class='tx'>{esc(PRESS_DETAIL)}</span>"
    )
    acts3 = (
        [
            ui.button_link(
                "Show them", "/proposals" + query_string(_order_only(query), show="waiting", risk="press")
            )
        ]
        if press + delete
        else []
    )
    w3 = ui.widget(PRESS_TITLE, "hand", press + delete, detail_html=det3, actions=acts3)
    week = when_since("7d", now=int(now)) or 0

    def closed_at(it: dict[str, Any]) -> int:
        return it["applied_at"] or it["status_at"] or it["created_at"]

    applied = [it for it in items if it["state"] == "applied" and closed_at(it) >= week]
    rejected = sum(1 for it in items if it["state"] == "rejected" and closed_at(it) >= week)
    failed = sum(1 for it in items if it["state"] == "failed" and closed_at(it) >= week)
    facts4 = [f"{rejected} rejected", f"{failed} failed"]
    if applied:
        last = max(applied, key=closed_at)
        facts4.append(f"last applied {_whole(ui.when_text(closed_at(last), now=now))} to {last['deck_name']}")
    undo = [it for it in sorted(applied, key=closed_at, reverse=True) if _undoable(it, csrf)]
    acts4 = (
        [_undo_form(undo[0], csrf, f"Undo on {undo[0]['deck_name']}", "btn-plain named", named=True)]
        if undo
        else []
    )
    w4 = ui.widget(
        "Last 7 days", "check", len(applied), unit="applied", detail_html=ui.facts(facts4), actions=acts4
    )
    line = f"{len(waiting)} waiting" + (
        f" · {len(look)} need{'s' if len(look) == 1 else ''} a look" if look else ""
    )
    line += f" · {len(applied)} applied in 7 days"
    if not BY_APP_WIDGET:
        return ui.widgets([w1, w2, w3, w4], line=line)
    by_app = {}
    for it in waiting:
        name = it["app"] or OTHER_APP
        by_app[name] = by_app.get(name, 0) + 1
    order = sorted(by_app.items(), key=lambda kv: (-kv[1], kv[0]))
    if order:
        big = " ".join(f"{n}<small>{esc(name)}</small>" for name, n in order)
        total = sum(by_app.values())
        bar = "".join(
            f"<i style='width:{round(100 * n / total)}%;background:{APP_COLOURS[min(i, 3)]}'></i>"
            for i, (_name, n) in enumerate(order)
        )
        det5 = f"<span class='bar-split' aria-hidden='true'>{bar}</span>"
    else:
        big, det5 = "0", ""
    w5 = ui.widget(
        "Waiting by app",
        "link",
        0,
        big_html=big,
        detail_html=det5,
        actions=[ui.button_link("Assistants", "/account/assistants")],
        wide_sm=True,
    )
    return ui.widgets([w1, w2, w3, w4, w5], line=line)


def _status_label(it: dict[str, Any]) -> str:
    line = it.get("line") or {}
    tip = line.get("status_text") or ""
    if it["state"] == "pending":
        key = it["status"] if it["status"] in ("needs_look", "held") else "waiting"
    else:
        key = it["state"]
    return ui.status_label(key, title=tip)


def _chip(it: dict[str, Any]) -> str:
    return ui.app_chip(it["app"], client_id=it.get("client"))


def _risk_label(it: dict[str, Any]) -> str:
    if it["risk"] == UNJUDGED:
        return ui.no_risk_label()
    return ui.risk_label(it["risk"], title=it.get("risk_why") or "")


def _version_line(it: dict[str, Any], now: float) -> str:
    parts = []
    if it["version"] > 1 and it.get("changed_by"):
        parts.append(f"Changed by {it['changed_by']}")
    if it["version"] > 1:
        parts.append(f"Version {it['version']}")
    left = it["expires_at"] - now
    if 0 < left < EXPIRE_SOON:
        parts.append(f"expires in {_span(left)}")
    text = " · ".join(parts)
    return text[:1].upper() + text[1:]


def _waiting_flags(it: dict[str, Any], now: float) -> str:
    line = it.get("line") or {}
    out = []
    why = line.get("status_text") or ""
    if it["status"] in ("needs_look", "held") and why:
        out.append(f"<span class='flag'>{esc(why)}</span>")
    if it["status"] == "updated":
        out.append(
            f"<span class='flag'>{ui.status_label('updated')} "
            f"{esc(why or 'The deck changed since this was made; it still does exactly what was reviewed.')}"
            "</span>"
        )
    if line.get("link_note"):
        out.append(f"<span class='flag'>{esc(line['link_note'])}</span>")
    if _try_again(it):
        out.append(f"<span class='flag'>{esc(TRY_AGAIN_FLAG)}</span>")
    v = _version_line(it, now)
    if v:
        out.append(f"<span class='flag'>{esc(v)}</span>")
    return "".join(out)


TRY_AGAIN_FLAG = outage("stopped")


def _try_again(it: dict[str, Any]) -> bool:
    return (
        it["state"] == "pending"
        and bool((it.get("result") or {}).get("try_again"))
        and it["status"] != "needs_look"
    )


def _deck_line(it: dict[str, Any]) -> str:
    return UNTIED if it["untied"] else str(it["deck_name"])


def _no(it: dict[str, Any]) -> str:
    return f"#{int(it['board_no'])}" if it["state"] == "pending" and it.get("board_no") else ""


def _deck_attr(it: dict[str, Any]) -> str:
    if it.get("untied") or not is_digits(str(it.get("deck_id") or "")):
        return ""
    return f" data-deck='{esc(it['deck_id'])}'"


def _whole(words: str) -> str:
    return words.replace(" ", "\u00a0")


def _row_actions(it: dict[str, Any], href: str, word: str) -> str:
    name = f"{_no(it)} {it['summary']}".strip()[:80]
    return ui.row_actions(ui.row_open(href, word), ui.row_menu(href, name))


def waiting_row(it: dict[str, Any], *, group: str, now: float, checked: bool, open_id: str, qs: str) -> str:
    pid = esc(it["id"])
    no = _no(it)
    box = f"pk-{it['id']}"
    aria = f"{no} {it['summary']}".strip()[:80]
    chk = (
        f"<label class='chk'><input type='checkbox' id='{esc(box)}' name='pick' value='{pid}' "
        f"data-group='{esc(group)}' data-risk='{esc(it['risk'])}'"
        + (" data-low" if _low_checkable(it) else "")
        + (" data-app" if it.get("app") and it["app"] not in (FROM_YOU, FROM_ADMIN) else "")
        + f" aria-label='{esc(aria)}'{' checked' if checked else ''}></label>"
    )
    num = f"<span class='no'>{esc(no)}</span>" if no else ""
    status = _status_label(it) if it["status"] in ("needs_look", "held", "updated") else ""
    title = (
        f"<label class='title' for='{esc(box)}'><span class='t'>{numbered(num, it['summary'])}</span>"
        f"{_waiting_flags(it, now)}"
        f"<span class='sub'>{_risk_label(it)}{status}{_chip(it)}{ui.when(it['created_at'], now=now)}"
        "</span></label>"
    )
    cls = "tr" + (" sel" if checked else "") + (" open" if it["id"] == open_id else "")
    return (
        f"<div class='{cls}'{_deck_attr(it)}>{chk}{title}"
        f"<input type='hidden' name='v_{pid}' value='{int(it['version'])}'>"
        + _row_actions(it, f"/proposals/{it['id']}{qs}", "Try\u00a0again" if _try_again(it) else "Review")
        + "</div>"
    )


def _closing_html(
    it: dict[str, Any], *, csrf: str | None, replaced_by: dict[str, Any] | None, now: float
) -> str:
    st = it["state"]
    line = it.get("line") or {}
    if st == "pending":
        if it["status"] in ("needs_look", "held") and line.get("status_text"):
            return esc(line["status_text"])
        note = str(line.get("link_note") or "")
        if note.startswith("Waits for "):
            return esc(note.split(",", 1)[0])
        if note:
            return esc(note)
        if it["status"] == "updated":
            return esc(UPDATED_SHORT)
        return esc(_version_line(it, now))
    if st == "applied":
        at = it["applied_at"] or it["status_at"] or it["created_at"]
        undo = " · " + _undo_form(it, csrf, "Undo", "ui-cap") if _undoable(it, csrf) else ""
        return f"Applied {ui.when(at, now=now)}{undo}"
    if st == "rejected":
        by = (it["result"] or {}).get("rejected_by")
        if by == "assistant":
            return esc(f"Rejected by {it['app'] or 'your assistant'}")
        said = " ".join(str((it["result"] or {}).get("reject_reason") or "").split())
        if len(said) > REASON_SHOWN:
            said = said[: REASON_SHOWN - 1].rstrip() + "…"
        mine = "Rejected by you" if by in ("review_page", "browser", "card") else ""
        if said:
            return esc(f"{mine or 'Rejected'}: “{said}”")
        return mine
    if st == "expired":
        return esc(f"Expired {ui.when_text(it['expires_at'], now=now)}")
    if st == "replaced":
        if replaced_by is not None:
            no = f"#{replaced_by['board_no']}" if replaced_by.get("board_no") else "a newer change"
            return "Replaced by " + ui.text_link(no, f"/proposals/{replaced_by['id']}")
        return ""
    if st == "withdrawn":
        return (
            esc(f"Withdrawn by {it['app']}") if it["app"] and it["app"] not in (FROM_YOU, FROM_ADMIN) else ""
        )
    if st == "failed":
        error = (it["result"] or {}).get("error")
        said = (
            "Archidekt saved it differently"
            if error == "verify_mismatch"
            else "Archidekt refused it"
            if error in ARCHIDEKT_REFUSALS
            else NOT_APPLIED
        )
        return f"{said} · " + ui.cap_link("Why", f"/proposals/{it['id']}")
    return ""


def list_row(
    it: dict[str, Any],
    *,
    csrf: str | None,
    replaced_by: dict[str, Any] | None,
    now: float,
    open_id: str,
    qs: str,
) -> str:
    no = _no(it)
    num = f"<span class='no'>{esc(no)}</span>" if no else ""
    closing = _closing_html(it, csrf=csrf, replaced_by=replaced_by, now=now)
    flag = f"<span class='flag'>{closing}</span>" if closing else ""
    cls = "tr" + (" open" if it["id"] == open_id else "")
    href = f"/proposals/{it['id']}{qs}"
    live = ""
    if it["id"] == open_id:
        live = " id='proposal-live-row'" + (" data-applied-live" if it["state"] == "applying" else "")
    return (
        f"<div class='{cls}'{_deck_attr(it)}{live}><span class='title'>"
        f"<a class='t' href='{esc(href)}'>{numbered(num, it['summary'])}</a>"
        f"<span class='deck'>{esc(_deck_line(it))}</span>"
        f"<span class='sub'>{_risk_label(it)}{_status_label(it)}{_chip(it)}"
        f"{ui.when(it['created_at'], now=now)}</span>{flag}</span>"
        + _row_actions(it, href, "Review" if it["state"] == "pending" else "Open")
        + "</div>"
    )


def _toolbar(data: dict[str, Any], query: dict[str, Any]) -> str:
    items = data["items"]
    decks: dict[str, str] = {}
    for it in items:
        if not it["untied"] and is_digits(it["deck_id"]):
            decks.setdefault(it["deck_id"], str(it["deck_name"]))
    deck_opts = [("", "All decks"), *sorted(decks.items(), key=lambda kv: kv[1].casefold())]
    if query["deck_id"] and query["deck_id"] not in decks:
        deck_opts.append((query["deck_id"], query["deck_id"]))
    risks = list(RISKS) + ([PRESS_FILTER] if query["risk"] == "press" else [])
    apps = sorted(
        {it["app"] for it in items if it["app"] and it["app"] not in (FROM_YOU, FROM_ADMIN)}, key=str.casefold
    )
    froms = [("", "Any app"), *((a, a) for a in apps), (YOU, FROM_YOU), (ADMIN, ADMIN_ROW)]
    chosen_from = next((v for v, _t in froms if v and v.casefold() == query["from"].casefold()), "")
    return ui.toolbar(
        "/proposals",
        search_label="Search proposals",
        placeholder="Search",
        q=query["q"],
        filters=[
            ui.filter_select("deck_id", "Deck", deck_opts, query["deck_id"]),
            ui.filter_select("risk", "Risk", risks, query["risk"]),
            ui.filter_select("from", "From", froms, chosen_from),
            ui.filter_select("when", "When proposed", list(WHENS), query["when"]),
        ],
        keep={
            "show": query["show"] if query["show"] != "waiting" else "",
            "group": query["group"],
            "order": query["order"],
        },
    )


def _bar() -> str:
    return ui.selection_bar(
        "Check the changes to apply or reject",
        [
            "<button type='button' class='btn-plain clear' hidden>Clear</button>",
            "<button type='submit' name='action' value='reject' class='btn-outline-danger' "
            "data-label='Reject' data-long>Reject checked</button>",
            "<button type='submit' name='action' value='apply' class='btn-primary' "
            "data-label='Apply' data-long>Apply checked</button>",
        ],
        label="Checked changes",
    )


def _waiting_table(
    rows: list[dict[str, Any]],
    data: dict[str, Any],
    *,
    csrf: str | None,
    query: dict[str, Any],
    now: float,
    open_id: str,
    qs: str,
) -> str:
    by_id = {it["id"]: it for it in rows}
    groups: dict[str, list[dict[str, Any]]] = {}
    untied: list[dict[str, Any]] = []
    for pid in data["waiting_order"]:
        it = by_id.get(pid)
        if it is None:
            continue
        if it["untied"]:
            untied.append(it)
        else:
            groups.setdefault(it["deck_id"], []).append(it)
    check_low = query["check"] == "low"
    out = [
        ui.table_open(*WAIT_COLS, cls="pr-table ui-rows", label="Waiting changes"),
        ui.table_header(
            [
                ui.Column(
                    "",
                    html="<label class='chk'><input type='checkbox' class='all' data-all='*' "
                    "aria-label='Check every waiting change'></label>",
                ),
                ui.Column("Change"),
                ui.Column(""),
            ]
        ),
    ]

    def group(key: str, title_html: str, aria: str, lines: list[dict[str, Any]], open_deck: str) -> None:
        oldest = _span(now - min(x["created_at"] for x in lines))
        meta = ui.facts([f"{len(lines)} waiting", f"oldest {oldest}"])
        box = (
            f"<label class='chk'><input type='checkbox' class='all' data-all='{esc(key)}' "
            f"aria-label='{esc(aria)}'></label>"
        )
        open_html = ui.button_link("Open deck", open_deck) if open_deck else " "
        out.append(ui.group_row(title_html, meta, check_html=box, action_html=open_html))
        for x in lines:
            out.append(
                waiting_row(
                    x, group=key, now=now, checked=check_low and _low_checkable(x), open_id=open_id, qs=qs
                )
            )

    for deck_id, lines in groups.items():
        name = str(lines[0]["deck_name"])
        href = f"/decks/{esc(deck_id)}"
        title = f"<a id='deck-{esc(deck_id)}' href='{href}'>{esc(name)}</a>"
        group(deck_id, title, f"All waiting changes to {name}", lines, href)
    if untied:
        group(
            "untied",
            f"<span id='untied'>{esc(UNTIED)}</span>",
            "All changes not tied to one of your decks",
            untied,
            "",
        )
    out.append("</div>")
    return (
        "<form method='post' action='/proposals/select' class='wform' id='waiting'>"
        + ui.NO_ENTER
        + f"<input type='hidden' name='csrf' value='{esc(csrf or '')}'>"
        "<input type='hidden' name='back' value='/proposals'>" + "".join(out) + _bar() + "</form>"
    )


def _replacements(
    state: Any, sub: str, rows: list[dict[str, Any]], by_id: dict[str, dict[str, Any]]
) -> dict[str, dict[str, Any]]:
    ids = [it["id"] for it in rows if it["state"] == "replaced"]
    if not ids:
        return {}
    out: dict[str, dict[str, Any]] = {}
    for link in state.db.proposal_links(sub, ids):
        if link["kind"] == "replaces" and link["other_id"] in ids:
            new = by_id.get(link["proposal_id"]) or state.db.get_proposal(link["proposal_id"], sub)
            if new:
                out[link["other_id"]] = {"id": new["id"], "board_no": new.get("board_no")}
    return out


def _all_table(
    rows: list[dict[str, Any]],
    *,
    state: Any,
    sub: str,
    data: dict[str, Any],
    csrf: str | None,
    query: dict[str, Any],
    now: float,
    open_id: str,
    qs: str,
) -> str:
    by_id = {it["id"]: it for it in data["items"]}
    repl = _replacements(state, sub, rows, by_id)
    out = [ui.table_open(*ALL_COLS, cls="pr-table ui-rows", label="Proposals")]
    if query["group"] == "deck":
        order: list[str] = []
        groups: dict[str, list[dict[str, Any]]] = {}
        for it in rows:
            key = "untied" if it["untied"] else it["deck_id"]
            if key not in groups:
                order.append(key)
                groups[key] = []
            groups[key].append(it)
        for key in order:
            first = groups[key][0]
            title = (
                esc(UNTIED)
                if key == "untied"
                else f"<a href='/decks/{esc(key)}'>{esc(first['deck_name'])}</a>"
            )
            n = len(groups[key])
            out.append(
                f"<div class='tr group nochk'><span class='m'>{title}<small>{n} shown</small></span>"
                "<span class='act'></span></div>"
            )
            out += [
                list_row(it, csrf=csrf, replaced_by=repl.get(it["id"]), now=now, open_id=open_id, qs=qs)
                for it in groups[key]
            ]
    else:
        out += [
            list_row(it, csrf=csrf, replaced_by=repl.get(it["id"]), now=now, open_id=open_id, qs=qs)
            for it in rows
        ]
    out.append("</div>")
    return "".join(out)


def list_html(
    state: Any,
    sub: str,
    csrf: str | None,
    query: dict[str, Any],
    *,
    notice: str = "",
    open_id: str = "",
    now: float | None = None,
) -> str:
    now = time.time() if now is None else now
    data = gather(state, sub, now=now)
    since = when_since(query["when"], now=int(now)) if query["when"] else None
    matching = [it for it in data["items"] if _matches(it, query, since)]
    counts = {s: sum(1 for it in matching if _in_chip(it, s)) for s, _t in SHOWS}
    show = query["show"]
    rows = [it for it in matching if _in_chip(it, show)]
    qs = query_string(query)
    chips = ui.chips(
        ui.Chip(
            text, counts[s], "/proposals" + query_string(query, show=s, offset=0, check=""), current=s == show
        )
        for s, text in SHOWS
    )
    waiting_view = show in ("waiting", "needs_look")
    if waiting_view:
        side = "Waiting ones are grouped by deck, oldest deck first"
    elif query["group"] == "deck":
        which = "Show newest first" if query["order"] != "old" else "Show oldest first"
        side = ui.facts(
            ["Grouped by deck", ui.cap_link(which, "/proposals" + query_string(query, group="", offset=0))],
            html=True,
        )
    else:
        newer = "" if query["order"] == "old" else "old"
        other = "Oldest first" if newer else "Newest first"
        grouped = query_string(query, group="deck", offset=0)
        side = ui.facts(
            [
                "Oldest first" if query["order"] == "old" else "Newest first",
                ui.cap_link(
                    f"Show {other.lower()}", "/proposals" + query_string(query, order=newer, offset=0)
                ),
                ui.cap_link("Group by deck", "/proposals" + grouped),
            ],
            html=True,
        )
    head = (
        f"<div class='list-head'><h2>All proposals <span class='ui-sub'>{counts['all']:,}</span></h2>"
        f"<span class='ui-sub'>{side if not waiting_view else esc(side)}</span></div>"
    )
    parts = [
        ui.assistant_head("/proposals", "Assistant: Proposals", PAGE_SUB),
        notice,
        widgets_html(data, query, csrf, now=now),
        head,
        chips,
        _toolbar(data, query),
    ]
    filtered = bool(query["deck_id"] or query["risk"] or query["from"] or query["when"] or query["q"])
    if waiting_view:
        if rows:
            parts.append(f"<p class='ui-note'>{esc(WAITING_NOTE)}</p>")
            parts.append(_waiting_table(rows, data, csrf=csrf, query=query, now=now, open_id=open_id, qs=qs))
            parts.append(
                f"<script src='{GUARD_SCRIPT}' defer></script>"
                "<script src='/static/proposals.js' defer></script>"
            )
        else:
            none = filtered or show == "needs_look" and counts["waiting"]
            parts.append(_nothing_matches() if none else _nothing_waiting())
    else:
        waiting_href = "/proposals" + query_string(query, show="waiting", offset=0)
        parts.append(
            "<p class='ui-note'>To apply or reject several at once, open "
            + ui.text_link("Waiting", waiting_href)
            + ".</p>"
        )
        if query["order"] == "old":
            rows = list(reversed(rows))
        total = len(rows)
        offset = min(query["offset"], max(0, (total - 1) // ui.PER_PAGE * ui.PER_PAGE))
        page = rows[offset : offset + ui.PER_PAGE]
        if page:
            parts.append(
                _all_table(
                    page,
                    state=state,
                    sub=sub,
                    data=data,
                    csrf=csrf,
                    query=query,
                    now=now,
                    open_id=open_id,
                    qs=qs,
                )
            )
            upto = offset + len(page)
            parts.append(
                ui.load_more(
                    "/proposals" + query_string(query, offset=upto),
                    shown=upto,
                    total=total,
                    into=".pr-table",
                )
                if upto < total
                else ui.load_more("", done=f"{ui.all_shown(total, '')} {_pager_note()}")
            )
        else:
            parts.append(
                _nothing_matches(show)
                if filtered
                else ui.empty("Nothing here yet", "Changes show here once they were answered.")
            )
    return "".join(p for p in parts if p)


def panel_close_href(query: dict[str, Any]) -> str:
    return "/proposals" + query_string(query)


__all__ = [
    "PAGE_SUB",
    "list_html",
    "panel_close_href",
    "query_string",
    "read_query",
]


PROPOSALS_CSS = (
    NUMBER_CSS
    + """
.pr-table label{margin:0;font-weight:inherit;cursor:pointer}
.pr-table{container-type:inline-size}
.ui-table.pr-table .tr > .chk{align-self:start;margin-top:calc((1lh - var(--ctl)) / 2)}
@media (min-width:600px){ @container (min-width:20.01em){
  .ui-table.ui-rows.pr-table .tr:not(.th){align-items:center}
  .ui-table.ui-rows.pr-table .tr:not(.th) > :is(.chk,.act){align-self:center;margin-block:0} } }
@container (max-width:14em){
  .ui-table.ui-rows.pr-table .tr{grid-template-columns:var(--chk-col) minmax(0,1fr)}
  .ui-table.ui-rows.pr-table .tr > .act{grid-column:2;justify-self:end}
  .ui-table.ui-rows.pr-table .tr:not(:has(.chk)){grid-template-columns:minmax(0,1fr)}
  .ui-table.ui-rows.pr-table .tr:not(:has(.chk)) > .act{grid-column:1}
  .ui-table.ui-rows.pr-table .tr:not(.group) > .act:has(> .kebab){flex-direction:row;align-items:center} }
@container (max-width:16em){ .pr-table .sub > .ui-when{flex:1 0 100%} }
.pr-table.when-below .sub > .ui-when{flex:1 0 100%}
.pr-table label.title{display:block}
.pr-table .flag .ui-lbl{margin-right:.25rem}
.pr-table .tr.th{display:grid}
.ui-drawer .apply{background:none;border:0;padding:0;margin-top:1rem}
.ui-drawer details>summary:not(.fold-btn){align-items:center;gap:.4rem}
.ui-drawer details>summary:not(.fold-btn)::before{content:"";border:5px solid transparent;
  border-left:7px solid currentColor;border-right:0;flex:none}
.ui-drawer details[open]>summary:not(.fold-btn)::before{transform:rotate(90deg)}
.ui-drawer form.reject{margin:.75rem 0 .25rem}
.pr-undo{display:inline;margin:0}
.ui-bar button[disabled]{opacity:.55}
.ui-bar [hidden]{display:none}
.ui-bar[data-none]{display:none}
@media (max-width:599.98px){
  .ui-bar{padding:8px;gap:8px}
  .ui-bar .count{flex:1 1 40%;min-width:0}
  .ui-bar button{white-space:normal}
  .ui-bar button[name=action]{flex:1 1 40%;min-width:min-content;align-self:stretch}
}
.ui-drawer .dh .no{color:var(--text-muted)}
.ui-drawer .pr-why{margin:-.25rem 0 .5rem}
.ui-drawer .apply{margin-top:1rem}
.ui-drawer .apply .choice{display:flex;flex-wrap:wrap;gap:.5rem;align-items:center;margin:.75rem 0 .25rem}
.ui-drawer .apply .choice button,.ui-drawer .apply .choice .btn{margin:0}
.ui-drawer .apply .choice > button,.ui-drawer .apply .choice > .btn,.ui-drawer .apply .choice > form,
.ui-drawer .apply .choice > details{flex:1 1 auto}
.ui-drawer .apply .choice > form > button{width:100%}
.ui-drawer .apply .choice{flex-direction:row;align-items:stretch}
.ui-drawer .apply .choice > button:first-of-type{flex-basis:100%}
.ui-drawer .apply .choice > :is(button:not(:first-of-type),.btn){flex:1 1 max(calc(50% - .25rem),9.5em)}
.ui-drawer .pr-tech pre{max-height:22rem;overflow:auto;font-size:.82rem}
.ui-drawer details > summary:not(.fold-btn){min-height:var(--ctl);display:flex;align-items:center;
  cursor:pointer}
.pr-full .ui-split.with-panel{display:block}
.pr-full .ui-split.with-panel .ui-drawer{display:block;position:static;max-height:none;overflow:visible;
  box-shadow:none;border:0;padding:0;max-width:44rem;margin:0 auto}
.pr-full .ui-split.with-panel .page-only{display:block}
.pr-full .panel-only{display:none}
.wdg .det .bar-split{flex:1 1 100%;margin-top:.25rem}
.ui-table .group > *{min-width:0}
.pr-table .title .t{overflow-wrap:break-word}
.wdg .big{display:flex;flex-wrap:wrap;align-items:baseline;column-gap:.35rem}
.wdg .big small{margin-left:0}
"""
)
