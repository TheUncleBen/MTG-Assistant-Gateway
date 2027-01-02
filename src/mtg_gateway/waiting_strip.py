from __future__ import annotations

import html
import re
import time
from typing import Any

from . import board, ui
from .clickguard import GUARD_SCRIPT

LIST_SCRIPT = "/static/proposals.js"


def change_words(line: str) -> str:
    return re.sub(r"^([+−-])(\d+) (?=\S)", lambda m: f"{'Add' if m[1] == '+' else 'Remove'} {m[2]} ", line)


def count_stays(text: str) -> str:
    return re.sub(r"\b(Add|Remove) (\d+) (?=\S)", "\\1\u00a0\\2\u00a0", text)


def numbered(number: str, words: str) -> str:
    said = count_stays(words)
    if not number:
        return html.escape(said)
    first, space, rest = re.sub(r"^(Add|Remove)\u00a0", r"\1 ", said).partition(" ")
    gap = "" if "\u00a0" in number else " "
    joined = f"<span class='with-no'>{number}{gap}<span>{html.escape(first)}</span></span>"
    return f"<span>{joined}{space}{html.escape(rest)}</span>"


def change_summary(diff: Any) -> str:
    lines = [change_words(x) for x in str(diff or "").splitlines()]
    return (", ".join(lines[:4]) + (f" (+{len(lines) - 4} more)" if len(lines) > 4 else ""))[:300]


def _age(seconds: float) -> str:
    seconds = max(0, int(seconds))
    if seconds < 3600:
        return f"{max(1, seconds // 60)} min"
    if seconds < 2 * 86400:
        return f"{seconds // 3600} h"
    return f"{seconds // 86400} d"


def line_for(db: Any, sub: str, row: dict[str, Any], *, risk: str | None = None) -> dict[str, Any]:
    from .decks import ADMIN_CLIENT, BROWSER_CLIENT, actor_label

    client = row.get("created_by_client")
    name = None if not client or client in (BROWSER_CLIENT, ADMIN_CLIENT) else db.client_name(client)
    return {
        "proposal_id": row["id"],
        "board_no": row.get("board_no"),
        "kind": row.get("kind"),
        "deck_id": str(row.get("deck_id")),
        "deck_name": row.get("deck_name") or str(row.get("deck_id")),
        "summary": count_stays(change_summary(row.get("diff_text"))) or "(no changes listed)",
        "created_at": int(row.get("created_at") or 0),
        "expires_at": int(row.get("expires_at") or 0),
        "created_by": actor_label(client, name) if client else "",
        "version": int(row.get("version") or 1),
        "status": row.get("status"),
        "status_text": board.status_text(db, sub, row) if row.get("status") else "",
        "link_note": board.link_note(db, sub, row),
        **({"risk": risk} if risk else {}),
    }


def waiting_changes(
    db: Any, sub: str, deck_id: int | str, *, own: bool, risk_of: Any = None
) -> list[dict[str, Any]]:
    if db is None:
        return []
    out = []
    for r in db.pending_board(sub, str(deck_id)):
        full = db.get_proposal(r["id"], sub) if risk_of is not None else None
        out.append(line_for(db, sub, r, risk=risk_of(sub, full)[0] if full else None))
    return out


def chips_html(line: dict[str, Any], now: float | None = None) -> str:
    now = time.time() if now is None else now
    status = str(line.get("status") or "")
    tip = str(line.get("status_text") or "")
    out = ui.status_label(status if status in ("needs_look", "held") else "waiting", title=tip)
    if status == "updated":
        out += ui.status_label("updated", title=tip)
    if line.get("risk"):
        out += ui.risk_label(str(line["risk"]))
    left = int(line.get("expires_at") or 0) - now
    if 0 < left < 2 * 86400:
        out += ui.label(f"Expires in {_age(left)}", "orange", "hourglass")
    if int(line.get("version") or 1) > 1:
        out += ui.label(f"Version {int(line['version'])}", "plain", "refresh")
    return out


def _who(label: str) -> str:
    if label.startswith("app: "):
        name = label[5:].rsplit(" (", 1)[0] if label.endswith(")") else ""
        return name or "an assistant"
    return {"browser": "you", "admin": "the administrator"}.get(label, label)


def row_html(line: dict[str, Any], *, now: float | None = None, group: str = "") -> str:
    now = time.time() if now is None else now
    pid = html.escape(line["proposal_id"])
    no = f"#{int(line['board_no'])}" if line.get("board_no") else ""
    why = (
        f"<span class='why'>{html.escape(line['status_text'])}</span>"
        if line.get("status") in ("needs_look", "held") and line.get("status_text")
        else ""
    )
    if line.get("link_note"):
        why += f"<span class='why'>{html.escape(line['link_note'])}</span>"
    who = _who(line.get("created_by") or "")
    return (
        f"<li class='wrow'><label class='pick'><input type='checkbox' name='pick' value='{pid}'"
        + (f" data-group='{html.escape(group)}'" if group else "")
        + (" data-app" if str(line.get("created_by") or "").startswith("app: ") else "")
        + f"><span class='what'>{numbered(f'<b>{html.escape(no)}</b>' if no else '', line['summary'])}</span>"
        f"<span class='chips'>{chips_html(line, now)}</span>"
        f"<span class='by'>{html.escape(who) + ', ' if who else ''}"
        f"{_age(now - int(line.get('created_at') or now))} ago</span>{why}</label>"
        f"<input type='hidden' name='v_{pid}' value='{int(line.get('version') or 1)}'>"
        f"<a class='review' href='/proposals/{pid}' "
        f"aria-label='Review {html.escape(no or 'this change')}'>"
        "Review</a></li>"
    )


def action_bar() -> str:
    return (
        "<div class='wbar inline' role='group' aria-label='Checked changes'>"
        "<div class='wtop'><span class='count' aria-live='polite'></span>"
        "<button type='button' class='btn-plain clear' hidden>Clear</button></div>"
        "<button type='submit' name='action' value='reject' class='btn-outline-danger' data-label='Reject'>"
        "Reject checked</button>"
        "<button type='submit' name='action' value='apply' class='btn-primary' data-label='Apply'>"
        "Apply checked</button></div>"
    )


def deck_box_html(lines: list[dict[str, Any]], *, csrf: str | None, deck_id: str) -> str:
    if not csrf:
        return ""
    did = html.escape(deck_id)
    every = (
        f"<a class='yall' href='/proposals?deck_id={did}'>All proposals for this deck{ui.icon('chev')}</a>"
    )
    if not lines:
        body = f"<p class='muted'>Nothing is waiting for this deck.</p>{every}"
    else:
        now = time.time()
        rows = "".join(row_html(x, now=now, group=deck_id) for x in lines)
        body = (
            "<form method='post' action='/proposals/select' class='wform ybox'>"
            + ui.NO_ENTER
            + f"<input type='hidden' name='csrf' value='{html.escape(csrf)}'>"
            f"<input type='hidden' name='back' value='/decks/{did}'>"
            "<div class='ylist'>"
            f"<label class='pick all'><input type='checkbox' class='all' data-all='{did}'>"
            f"<span>{'The 1' if len(lines) == 1 else f'All {len(lines)}'} waiting</span></label>"
            f"<ul class='wlist'>{rows}</ul></div>" + action_bar() + every + "</form>"
            f"<script src='{GUARD_SCRIPT}' defer></script><script src='{LIST_SCRIPT}' defer></script>"
        )
    return ui.box("proposals", "Proposals for this deck", body, close_href=f"/decks/{did}", cls="propbox")


NUMBER_CSS = """
.with-no{white-space:nowrap}
.with-no > span:last-child{white-space:normal}
"""

LIST_CSS = (
    NUMBER_CSS
    + """
form.guarded button[data-guard][aria-disabled=true]{opacity:1;cursor:wait}
.ui-box button[data-guard][aria-disabled=true]{opacity:.5;cursor:wait}
.ui-box .guard-hint[hidden]{display:flex !important;visibility:hidden}
.wlist{list-style:none;margin:0;padding:0}
.wrow{display:flex;flex-wrap:wrap;align-items:stretch;column-gap:.5rem;border-top:1px solid var(--surface-2)}
.wrow:first-child{border-top:0}
.pick{display:flex;align-items:flex-start;gap:.6rem;flex:1 1 12em;min-width:0;min-height:var(--ctl);
  padding:.55rem .25rem;cursor:pointer;flex-wrap:wrap}
.pick .what{flex:1 1 14rem;min-width:0;overflow-wrap:break-word}
.pick .chips{display:flex;flex-wrap:wrap;gap:.3rem}
.pick .by{color:var(--text-muted);font-size:.86rem;flex:0 1 auto}
.pick .why{flex:1 1 100%;font-size:.88rem;color:var(--text-muted);padding-left:1.85rem}
.pick.all{border-bottom:1px solid var(--border-soft);font-weight:700}
.wrow .review{display:flex;align-items:center;padding:0 .6rem;min-width:var(--ctl);min-height:var(--ctl);
  justify-content:center;white-space:nowrap}
.wbar{display:flex;flex-wrap:wrap;align-items:center;gap:.5rem;padding:.6rem .75rem;margin:.75rem 0 0;
  background:var(--surface);border:1px solid var(--border);border-radius:var(--radius-panel)}
.wbar .count{flex:1 1 auto;font-weight:700}
.wbar button{margin:0;width:auto}
.wbar[data-none] button[name=action]{opacity:.6}
.wbar .wtop{display:flex;align-items:center;gap:.5rem;flex:1 1 auto;min-width:0}
.results li > a{display:inline-flex;align-items:center;min-height:var(--ctl)}
.ybox .ylist{background:var(--surface);border:1px solid var(--border-soft);border-radius:14px;
  padding:0 .75rem;margin:0 0 .5rem}
.ybox .wrow .review::after{content:'›';margin-left:.3rem;font-size:1.2em;line-height:1}
.ybox .wbar{margin:.5rem 0}
.ybox .ylist .wlist{margin:0;padding:0}
.ybox .ylist .pick.all{display:flex}
.ybox .wbar .wtop{flex-basis:100%}
.ybox .wbar button[name=action]{flex:1 1 7em;min-width:min-content}
.propbox .yall{display:flex;align-items:center;justify-content:space-between;min-height:var(--ctl);
  margin:.5rem 0 0;
  padding:0 .75rem;border-radius:14px;border:1px solid var(--border-soft);background:var(--surface);
  color:var(--text);text-decoration:none;font-weight:700}
.propbox .yall svg.i{transform:rotate(-90deg);width:max(16px, 1.1429em);height:max(16px, 1.1429em);
  color:var(--text-muted)}
.order{margin:0 0 1rem;padding-left:1.4rem}
.order li{margin:.3rem 0;overflow-wrap:break-word}
.order .held{display:block;font-size:.9rem;margin-top:.2rem}
.skips li,.results li{margin:.35rem 0;overflow-wrap:break-word}
@media (max-width:700px){
  .wbar button[name=action]{flex:1 1 7em;min-width:min-content}
  .pick .by{flex-basis:100%;padding-left:1.85rem}
  .wrow .review{padding:0 .4rem}
}
"""
)
