from __future__ import annotations

import asyncio
import html
import logging
import time
from typing import TYPE_CHECKING, Any

from starlette.requests import Request
from starlette.responses import RedirectResponse, Response

from . import assistants, prefs, ui
from .busy import outage
from .companion import DECK_CSP
from .companion_decks import NEW_DECK_CSS, NEW_DECK_SCRIPTS, new_deck_box_html
from .deckpage import covers_for, deck_list_held_html, decks_unreadable_html, image_url, reread_href
from .decks import DeckError, is_busy
from .digits import is_digits
from .pages import _csrf, browser_session, login_redirect_here
from .theme import SPINNER, icon, offer_android, render

if TYPE_CHECKING:
    from mcp.server.mcpserver import MCPServer

    from .app import AppState

log = logging.getLogger(__name__)
_esc = html.escape
RECENT = 8
UPDATE_DISMISSED = "update.dismissed"
DECKS_TIMEOUT = 6.0


HOME_CSS = """
.home .ui-head h1{max-width:100%;overflow-wrap:break-word}
.home .needs{margin:0 0 1rem}
.home .needs ul{list-style:none;margin:0;padding:0;display:flex;flex-direction:column;gap:.5rem}
.home .needs li{display:flex;flex-wrap:wrap;align-items:center;gap:.5rem 1rem}
.home .needs li.accent{border-left:4px solid var(--orange)}
.home .needs li svg.i{width:max(20px,1.4286em);height:max(20px,1.4286em);flex:none;color:var(--orange-text)}
.home .needs li .what{flex:1 1 14rem;min-width:0}
.home .needs li .what b{font-variant-numeric:tabular-nums}
.home .needs li .what small{display:block;color:var(--text-muted);overflow-wrap:break-word}
.home .needs li .go{margin:0 0 0 auto;flex:none}
.home .needs li[hidden]{display:none}
.home .home-decks{margin:0 0 1rem}
.home .home-decks > .list-head{align-items:center;margin:0 0 .5rem}
.home .home-decks > .list-head .btn{margin:0}
.home .home-decks > .panel{margin:0}
.home .home-decks .recent .rd{display:flex;flex-direction:column}
.home .home-decks .recent .rd > a{flex:1 0 auto}
.home .home-decks .recent .rd > a span{margin-top:max(var(--ctl) - .15rem,
  clamp(0px,(1rem - 16px)*999,min(56.25%,var(--pic,100%)*.5625)))}
.home .recent{--a:140px;--rail:0px;--room:calc(min(1200px,100vw - var(--rail)) - 58px - var(--side,0px))}
body.app .home .recent{--rail:80px}
@media (min-width:600px) and (max-width:1279.98px) and ((pointer:coarse) or (hover:none)){
  .home .recent{--rail:80px} }
@media (min-width:1280px){ .home .recent{--a:238px} .home .home-grid.side .recent{--side:350px} }
@supports (width:calc(1px * round(down,tan(atan2(9px,2px)),1))){ @media (min-width:600px){
  .home .recent{--fits:max(1,round(down,tan(atan2(var(--room) + 10.6px,var(--a) + 10.5px)),1));
    --pic:calc((var(--room) + 10.5px) / var(--fits) - 10.5px)} } }
.home .connect{margin:0 0 1rem}
.home .connect .det .tx,.home .connect .det .ways{flex:0 0 100%;min-width:0}
.home .connect .det .ways{display:flex;flex-wrap:wrap;gap:.5rem}
.home .connect .wdg .go{justify-content:flex-end}
.home .connect .wdg .go .btn{width:auto}
.home .home-box{container-type:inline-size}
@media (min-width:1280px){ @container (min-width:60em){
  .home .home-grid.side{display:grid;grid-template-columns:minmax(0,1fr) 24rem;grid-template-rows:auto 1fr;
    gap:1rem;align-items:start}
  .home .home-grid.side > .home-decks{grid-column:1;grid-row:1 / span 2;margin:0}
  .home .home-grid.side > .needs,.home .home-grid.side > .connect{grid-column:2;margin:0}
  .home .home-grid.side > .needs > .list-head{min-height:var(--ctl)}
  .home .home-grid .recent{grid-template-columns:repeat(auto-fill,minmax(min(100%,17rem),1fr))}
}}
@media (max-width:599.98px){
  .home .recent{--pic:min(154px,58vw);display:flex;overflow-x:auto;scroll-snap-type:x proximity;gap:.6rem;
    padding:0 0 .35rem;scrollbar-width:none;scroll-padding-inline-start:2.5rem}
  .home .recent::-webkit-scrollbar{display:none}
  .home .recent>*{flex:0 0 var(--pic);scroll-snap-align:start}
}
"""


def _n(n: int, one: str, many: str) -> str:
    return f"{n:,} {one if n == 1 else many}"


def _span(seconds: float) -> str:
    seconds = max(0, int(seconds))
    if seconds < 3600:
        return f"{max(1, seconds // 60)} min"
    if seconds < 2 * 86400:
        return f"{seconds // 3600} h"
    days = seconds // 86400
    return f"{days} days"


def proposals_line(rows: list[dict[str, Any]], *, now: float) -> str:
    if not rows:
        return "Nothing is waiting."
    tied = [r for r in rows if is_digits(str(r.get("deck_id") or ""))]
    decks = len({str(r["deck_id"]) for r in tied})
    loose = len(rows) - len(tied)
    if tied:
        first = f"{len(tied)} on {decks} deck{'' if decks == 1 else 's'}"
        if loose:
            first += f", {loose} not tied to a deck"
    else:
        first = f"{loose} not tied to a deck"
    parts = [first]
    made = [r["created_at"] for r in rows if r.get("created_at")]
    if made:
        parts.append(f"oldest {_span(now - min(made))}")
    ends = [r["expires_at"] for r in rows if r.get("expires_at")]
    if ends:
        parts.append(f"next expires in {_span(min(ends) - now)}")
    look = sum(1 for r in rows if r.get("status") == "needs_look")
    if look:
        parts.append(f"{look} need{'s' if look == 1 else ''} a look")
    return " · ".join(parts)


def need_row(ic: str, text: str, detail: str, button: str, *, accent: bool = False, attrs: str = "") -> str:
    det = f"<small>{ui.dotted(detail)}</small>" if detail else ""
    mark = SPINNER if ic == "spinner" else icon(ic)
    return (
        f"<li class='ui-card{' accent' if accent else ''}'{attrs}>{mark}<span class='what'>{text}{det}</span>"
        f"<span class='go'>{button}</span></li>"
    )


def running_row(running: list[dict[str, Any]]) -> str:
    if not running:
        return ""
    from .running_view import _live_attrs, step_words

    attrs = _live_attrs("home", running)
    if len(running) == 1:
        one = running[0]
        text, so_far = step_words(one)
        name = one["deck_name"] or "Unnamed deck"
        return need_row(
            "spinner",
            f"<b>1 test running</b>: {_esc(text)}.",
            f"{name} · {so_far}" if so_far else name,
            ui.button_link("Open the report", f"/history/reports/{one['report_id']}"),
            attrs=attrs,
        )
    return need_row(
        "spinner",
        f"<b>{len(running)} tests running</b>: "
        + _esc("; ".join(f"{r['deck_name'] or 'Unnamed deck'}, {r['progress']}" for r in running[:3]))
        + ".",
        "",
        ui.button_link("Open reports", "/reports"),
        attrs=attrs,
    )


def ended_row(ended: list[dict[str, Any]]) -> str:
    if not ended:
        return ""
    from .running_view import ended_words

    words = ended_words(ended)
    head, _, rest = words.partition(".")
    if len(ended) == 1:
        go = ui.button_link("Open the report", f"/history/reports/{ended[0]['report_id']}")
        detail = ended[0].get("deck_name") or "Unnamed deck"
    else:
        go, detail = ui.button_link("Open reports", "/reports"), ""
    text = f"<b>{_esc(head)}</b>." + (f" {_esc(rest.strip())}" if rest.strip() else "")
    return need_row("check", text, str(detail), go)


def needs_you_html(
    *,
    pending: int,
    board: list[dict[str, Any]],
    running: list[dict[str, Any]],
    linked: bool,
    now: float,
) -> str:
    rows = []
    if pending:
        rows.append(
            need_row(
                "proposals",
                f"<b>{_n(pending, 'proposal', 'proposals')}</b> waiting for you",
                proposals_line(board, now=now),
                ui.button_link(
                    "Review it" if pending == 1 else "Review them",
                    "/proposals",
                    kind="primary" if linked else "plain",
                ),
                accent=True,
            )
        )
    if running:
        rows.append(running_row(running))
    rows.append(
        need_row(
            "bell",
            "<b><span data-bell-n>0</span> new <span data-bell-word>alerts</span></b>",
            "",
            f"<a class='btn btn-plain' href='/notifications' data-bell-open>{icon('bell')} Open alerts</a>",
            attrs=" data-bell-row hidden",
        )
    )
    wait = " data-bell-section hidden" if len(rows) == 1 else ""
    return (
        f"<section class='needs' aria-labelledby='needs-h'{wait}>"
        "<div class='list-head'><h2 id='needs-h'>Needs you</h2></div>"
        f"<ul>{''.join(rows)}</ul></section>"
    )


PENDING = "pending"


class Unread(str): ...


async def recent_decks(state: AppState, sub: str, *, wait: float | None) -> list[dict[str, Any]] | str | None:
    try:
        rows = await asyncio.wait_for(state.decks.list_decks_quick(sub, wait=wait), DECKS_TIMEOUT)
    except (DeckError, TimeoutError) as exc:
        why = Unread(str(exc) if isinstance(exc, DeckError) else outage("timeout"))
        if isinstance(exc, DeckError) and not is_busy(exc):
            return why
        try:
            rows = state.decks.last_deck_list(sub)
        except DeckError:
            return why
        if rows is None:
            return why
    except Exception:
        log.exception("home: listing decks failed")
        return Unread(outage("unavailable"))
    if rows is None:
        return PENDING
    rows.sort(key=lambda d: d.get("updated_at") or "", reverse=True)
    return rows


def recent_panel_inner(
    decks: list[dict[str, Any]] | None,
    covers: dict[str, dict[str, Any]],
    *,
    unreadable: bool = False,
    last_read: float | None = None,
    why: str | None = None,
) -> str:
    note = (
        decks_unreadable_html(some_shown=bool(decks), panel=False, again=reread_href("/"))
        if unreadable
        else ""
    ) + (deck_list_held_html(last_read) if last_read is not None else "")
    if decks:
        return decks_head(len(decks)) + f"<div class='panel'>{note}{recent_html(decks, covers)}</div>"
    if note:
        return decks_head() + f"<div class='panel'>{note}</div>"
    if decks is None:
        return decks_head() + (
            f"<div class='panel'><p class='muted'>{html.escape(why or outage('unavailable'))} "
            "<a href='/decks'>Open the deck list</a> to try again.</p></div>"
        )
    return decks_head() + (
        "<div class='panel'><p class='muted'>No decks yet. "
        "<a href='/decks/new' data-box-open='newdeck'>Create one</a>, or <a href='/scan'>scan a pile of "
        "cards</a>.</p></div>"
    )


def decks_head(total: int | None = None) -> str:
    return ui.list_head("My decks", total, note_html=ui.button_link("All decks", "/decks"))


def recent_skeleton() -> str:
    return (
        decks_head() + "<div class='panel'>"
        "<div class='recent skeleton' aria-hidden='true'>" + "<span></span>" * RECENT + "</div>"
        "<p class='sr-only' role='status'>Loading your decks</p>"
        "<noscript><p class='muted'><a href='/'>Reload</a> to see your decks (this page fills itself "
        "with scripts on).</p></noscript></div>"
    )


def recent_html(decks: list[dict[str, Any]], covers: dict[str, dict[str, Any]]) -> str:
    out = []
    for d in decks[:RECENT]:
        did = _esc(str(d["id"]))
        art = image_url((covers.get(str(d["id"])) or {}).get("scryfall_uid"), "art_crop")
        style = f" style=\"background-image:url('{_esc(art)}')\"" if art else ""
        name = _esc(d.get("name") or "Unnamed deck")
        out.append(
            f"<a href='/decks/{did}' data-deck-id='{did}' data-deck-name='{name}'>"
            f"<i class='cover'{style}></i><span title='{name}'>{name}</span></a>"
        )
    return "<div class='recent'>" + "".join(out) + "</div>"


def home_grid(needs: str, recent: str, connect: str) -> str:
    side = " side" if recent and (needs or connect) else ""
    return f"<div class='home-box'><div class='home-grid{side}'>{needs}{recent}{connect}</div></div>"


def connect_html(mcp_url: str) -> str:
    copy = (
        f"<button type='button' class='btn btn-plain' data-copy-text='{_esc(mcp_url)}' "
        f"data-copy-said='Connector address copied.'>{icon('copy')}Copy address</button>"
    )
    detail = (
        "<span class='tx'>Claude or ChatGPT can read your decks, research cards and propose edits you "
        "approve here.</span>"
        "<span class='ways'>"
        + ui.cap_link("Assistant skill", "/install?for=skill", icon_name="report")
        + (
            ui.cap_link("Android app", "/install?for=android", icon_name="download")
            if offer_android()
            else ""
        )
        + "</span>"
    )
    return (
        "<section class='connect' aria-label='Connect an AI assistant'>"
        + ui.widget(
            "AI assistant",
            "link",
            "Not connected",
            detail_html=detail,
            actions=[ui.button_link("Guided setup", "/install"), copy],
        )
        + "</section>"
    )


def add_home_routes(server: MCPServer, state: AppState) -> None:
    s = state.settings

    @server.custom_route("/home/dismiss", methods=["POST"], include_in_schema=False)
    async def dismiss(request: Request) -> Response:
        sub, sid = browser_session(state, request)
        if sub is None:
            return login_redirect_here(request, "/")
        from urllib.parse import parse_qs

        from .pages import csrf_form_ok, read_limited

        raw = await read_limited(request, 4096)
        data = {k: v[0] for k, v in parse_qs((raw or b"").decode("utf-8", "replace")).items()}
        if csrf_form_ok(s, sid, data) and data.get("what") == "assistant":
            key = (data.get("key") or "")[:200]
            state.db.mark_assistant_opened(sub, key)
            ids = [
                a["id"]
                for a in state.db.gateway_alerts(sub, kinds=("account",))
                if str(a["ukey"] or "").startswith(assistants.alert_prefix(key))
            ]
            if ids:
                state.db.set_gateway_alerts_read(sub, ids)
                if state.notifier is not None:
                    state.notifier.withdraw_alerts(sub, ids)
        elif csrf_form_ok(s, sid, data) and data.get("what") == "update":
            state.db.set_pref(sub, UPDATE_DISMISSED, (data.get("key") or "")[:20])
        back = data.get("next") if str(data.get("next") or "").startswith("/") else "/"
        if back.startswith("//"):
            back = "/"
        return RedirectResponse(back, 303)

    @server.custom_route("/", methods=["GET"], include_in_schema=False)
    async def index(request: Request) -> Response:
        sub, sid = browser_session(state, request)
        if sub is None:
            return login_redirect_here(request, "/")
        if request.query_params.get("reread"):
            if prefs.from_this_site(request):
                state.decks.reread_deck_list(sub)
            return RedirectResponse("/", 303)
        user = state.db.get_user(sub) or {}
        admin = bool(s.admin_group and s.admin_group in (user.get("groups") or []))
        who = user.get("name") or user.get("preferred_username") or user.get("email") or "there"
        link = state.decks.status(sub)
        pending = state.db.count_pending_proposals(sub)

        decks: list[dict[str, Any]] | str | None = None
        if link["linked"]:
            decks = await recent_decks(state, sub, wait=state.decks.deck_list_wait)
        covers = (
            covers_for(decks, state.db.deck_covers([str(d["id"]) for d in decks]))
            if isinstance(decks, list) and decks
            else {}
        )

        now = time.time()
        board = state.db.pending_board(sub) if pending else []
        new_deck_cls = "btn" if pending else "btn btn-primary"
        linked = bool(link["linked"])
        hero = ui.page_head(
            f"Hi {who}",
            f"Archidekt account {link['archidekt_username'] or ''} is linked."
            if linked
            else "Link your Archidekt account to see and edit your decks here.",
            actions_html=(
                f"<a class='{new_deck_cls}' href='/decks/new' data-box-open='newdeck'>"
                f"{icon('plus')} New deck</a>"
                if linked
                else "<a class='btn btn-primary' href='/account/details/archidekt'>"
                f"{icon('account')} Link Archidekt</a>"
            ),
        )
        running = state.reports.running(sub) if state.reports is not None else []
        needs = needs_you_html(
            pending=pending,
            board=board,
            running=running,
            linked=linked,
            now=now,
        )
        if decks == PENDING:
            recent = (
                "<section class='home-decks' data-decks-src='/api/decks/mine?shape=recent' aria-busy='true'>"
                + recent_skeleton()
                + "</section>"
            )
        elif link["linked"]:
            why = decks if isinstance(decks, Unread) else None
            shown = None if isinstance(decks, str) else decks
            unreadable = bool(getattr(shown, "unreadable", 0))
            recent = (
                "<section class='home-decks'>"
                + recent_panel_inner(
                    shown, covers, unreadable=unreadable, last_read=getattr(shown, "last_read", None), why=why
                )
                + "</section>"
            )
        else:
            recent = ""
        connect = connect_html(s.mcp_url) if not state.db.user_clients(sub) else ""
        joined = assistants.home_notice(
            state.db, sub, state.decks.mode_of(sub), now=now, csrf=_csrf(s, sid) or ""
        )
        csrf = _csrf(s, sid)
        newdeck = ""
        if linked and csrf:
            try:
                folders = await state.decks.folder_view(sub, wait=0.0, last_read_ok=True)
            except DeckError:
                folders = None
            except Exception:
                log.exception("home: reading folders failed")
                folders = None
            newdeck = new_deck_box_html(csrf, None, back="/", folders=folders)
        resp = render(
            "Home",
            hero + joined + home_grid(needs, recent, connect) + newdeck,
            site=s.server_name,
            signed_in=True,
            csrf=csrf,
            admin=admin,
            sub=sub,
            wide=True,
            current="/",
            heading=False,
            body_class="home",
            head_extra=f"<style>{HOME_CSS}{assistants.HOME_CSS if joined else ''}"
            f"{NEW_DECK_CSS if newdeck else ''}</style>"
            "<script src='/static/decks.js' defer></script>"
            + ("<script src='/static/running-live.js' defer></script>" if running else "")
            + "".join(
                f"<script src='/static/{n}' defer></script>" for n in (NEW_DECK_SCRIPTS if newdeck else ())
            ),
        )
        resp.headers["Content-Security-Policy"] = DECK_CSP
        return resp
