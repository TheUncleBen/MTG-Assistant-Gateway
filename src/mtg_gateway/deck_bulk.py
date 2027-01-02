from __future__ import annotations

import contextlib
import logging
import secrets
import time
from typing import TYPE_CHECKING, Any
from urllib.parse import parse_qs

from starlette.requests import Request
from starlette.responses import RedirectResponse, Response

from . import refusals, ui
from .companion_folders import own_words
from .decks import DeckError, current_client, may_have_changed
from .digits import is_digits
from .pages import BROWSER_CLIENT_ID, browser_session, csrf_form_ok, login_redirect_here, read_limited
from .theme import esc, icon

if TYPE_CHECKING:
    from mcp.server.mcpserver import MCPServer

    from .app import AppState

log = logging.getLogger(__name__)

MAX_BULK_DECKS = 50
NOTICE_TTL = 300.0
NOTICES_MAX = 2_000
BULK_FORM = "decks-bulk"
VISIBILITIES = (("public", "Public"), ("unlisted", "Unlisted"), ("private", "Private"))
STOP_KINDS = ("not_linked", "auth", "writes_disabled", "unavailable", "rate_limited", "busy")

BULK_CSS = """
.decks-bulkform{display:none}
ul.decklist .deck{position:relative}
body.decks-selectable:not(.decks-selecting) ul.decklist .deck .chk{display:none}
ul.decklist .deck .chk{position:absolute;top:0;left:0;z-index:2;border-radius:var(--radius) 0 var(--radius) 0;
  background:var(--surface)}
ul.decklist .deck.sel a{outline:3px solid var(--orange-ctl);outline-offset:-3px}
ul.decklist.grid .deck .chk ~ a .thumb{padding-left:0}

body.decks-selecting ul.decklist .deck .thumb .views{left:calc(44px + .4rem)}
.decks-select[aria-pressed=true]{background:var(--orange-tint);color:var(--orange-text)}
.decks-bulk-notice form.inline{display:inline-flex;margin:0 0 0 .5rem;vertical-align:middle}
#decks-bulk-vis .body .ui-checks{margin-top:calc((var(--ctl) - var(--tick)) / 2 + .25rem)}
"""


def tick_html(deck_id: str, name: str) -> str:
    return ui.check_cell("deck_id", deck_id, f"Select {name}", form=BULK_FORM)


def select_button_html() -> str:
    return (
        "<button type='button' class='btn decks-select' aria-pressed='false' hidden>"
        f"{icon('check')}Select</button>"
    )


def bulk_html(csrf: str, folders: dict[str, Any] | None, here: str) -> str:
    form = (
        f"<form method='post' action='/decks/bulk' id='{BULK_FORM}' class='decks-bulkform'>{ui.NO_ENTER}"
        f"<input type='hidden' name='csrf' value='{esc(csrf)}'>"
        f"<input type='hidden' name='next' value='{esc(here)}'></form>"
    )
    actions = ["<button type='button' class='btn decks-all'>Select all</button>"]
    more = [
        ui.menu_opener("Move to folder…", "/decks?bulk=move", "decks-bulk-move", icon_name="moveto"),
        ui.menu_opener("Visibility…", "/decks?bulk=vis", "decks-bulk-vis", icon_name="user"),
    ]
    bar = ui.selection_bar(
        "0 selected", actions, label="Selected decks", hidden=True, cancel_cls="decks-clear", more=more
    )
    places = [("", 1, "No folder", "decks")] + [
        (str(f["id"]), int(f["depth"]), str(f["name"]), "folder")
        for f in (folders or {}).get("folders", [])
        if f.get("depth") and not f.get("backup")
    ]
    rows = "".join(
        f"<label style='padding-left:calc(min(.4rem, 2cqi) + {depth - 1} * min(1.2rem, 18px, 5cqi))'>"
        f"<input type='radio' name='folder_id' value='{esc(value)}' form='{BULK_FORM}'"
        f"{'' if value else ' checked'}>{icon(ic)}<span class='nm'>{esc(name)}</span></label>"
        for value, depth, name, ic in places
    )
    move = ui.box(
        "decks-bulk-move",
        "Move to a folder",
        "<p><span data-bulk-count>The selected decks</span> go into this folder on Archidekt.</p>"
        f"<div class='tree' role='radiogroup' aria-label='Folders'>{rows}</div>",
        actions=[
            ui.box_button("Cancel", cancel=True),
            ui.box_button(
                "Move", kind="primary", form=BULK_FORM, name="do", value="move", icon_name="moveto"
            ),
        ],
        label="Move to a folder",
    )
    radios = "".join(
        f"<label><input type='radio' name='visibility' value='{v}' form='{BULK_FORM}'"
        f"{' checked' if v == 'private' else ''}> {label}</label>"
        for v, label in VISIBILITIES
    )
    vis = ui.box(
        "decks-bulk-vis",
        "Set who can see them",
        "<p><span data-bulk-count>The selected decks</span> get this visibility on Archidekt. Unlisted "
        "decks open by their link but are not listed; private ones are yours alone.</p>"
        f"<div class='ui-checks' role='radiogroup' aria-label='Visibility'>{radios}</div>",
        actions=[
            ui.box_button("Cancel", cancel=True),
            ui.box_button("Set visibility", kind="primary", form=BULK_FORM, name="do", value="visibility"),
        ],
        label="Set who can see them",
    )
    return form + bar + move + vis


class Unsure(Exception):
    pass


def _decks(n: int) -> str:
    return f"{n} deck" if n == 1 else f"{n} decks"


def add_bulk_routes(server: MCPServer, state: AppState) -> None:
    s = state.settings
    decks = state.decks
    notices: dict[str, tuple[str, float, str, str]] = {}

    def keep(sub: str, kind: str, text: str) -> str:
        now = time.monotonic()
        for k in [k for k, (_, t, _, _) in notices.items() if now - t > NOTICE_TTL]:
            notices.pop(k, None)
        while len(notices) >= NOTICES_MAX:
            notices.pop(next(iter(notices)))
        token = secrets.token_urlsafe(12)
        notices[token] = (sub, now, kind, text)
        return f"{'ok' if kind == 'ok' else 'err'}=bulk&t={token}"

    def notice_html(sub: str, token: str | None) -> str:
        hit = notices.pop(token or "", None)
        if hit is None or hit[0] != sub or time.monotonic() - hit[1] > NOTICE_TTL:
            return ""
        kind = "ok" if hit[2] == "ok" else "error"
        return ui.notice(hit[3], kind, role="status" if kind == "ok" else "alert", cls="decks-bulk-notice")

    state.deck_bulk_notice = notice_html

    async def form(request: Request) -> dict[str, list[str]]:
        raw = await read_limited(request, 200_000)
        if raw is None:
            return {}
        return parse_qs(raw.decode("utf-8", "replace"), keep_blank_values=True)

    async def move(sub: str, deck_id: str, folder_id: int | None) -> bool:
        written: dict[str, Any] = {}
        try:
            return bool((await decks.move_deck(sub, deck_id, folder_id, progress=written))["changed"])
        except DeckError as exc:
            if written.get("answer_lost") or (written.get("deck_written") and exc.kind in STOP_KINDS):
                raise Unsure(exc) from exc
            raise

    def deck_name(sub: str, deck_id: str) -> str:
        with contextlib.suppress(DeckError):
            for d in decks.last_deck_list(sub) or []:
                if str(d.get("id")) == deck_id:
                    return str(d.get("name") or "Unnamed deck")
        return f"deck {deck_id}"

    async def set_visibility(sub: str, deck_id: str, want: str) -> bool:
        private = want == "private"
        unlisted = want == "unlisted"
        try:
            p = await decks.propose_deck_details(sub, deck_id, {"private": private, "unlisted": unlisted})
        except DeckError as exc:
            if exc.kind == "invalid" and "nothing would change" in str(exc):
                return False
            raise
        pid = p["proposal_id"]
        try:
            result = await decks.apply(sub, pid, via="browser")
        except DeckError as exc:
            row = state.db.get_proposal(pid, sub) or {}
            result = row.get("result") or {}
            unsure = result.get("answer_lost") or (
                exc.kind in STOP_KINDS and (may_have_changed(result) or result.get("deck_written"))
            )
            with contextlib.suppress(DeckError):
                decks.reject(sub, pid, via="browser")
            if unsure:
                raise Unsure(exc) from exc
            raise own_words(exc, result) from exc
        if result.get("state") != "applied":
            raise DeckError("failed", "Archidekt has not taken the change yet; see the deck's review page.")
        return True

    @server.custom_route("/decks/bulk", methods=["POST"], include_in_schema=False)
    async def decks_bulk(request: Request) -> Response:
        sub, sid = browser_session(state, request)
        if not sub:
            return login_redirect_here(request, "/decks")
        data = await form(request)
        flat = {k: v[0] for k, v in data.items() if v}
        back = "/decks"
        nxt = flat.get("next") or ""
        if nxt.startswith("/decks") and "//" not in nxt and "\\" not in nxt:
            back = nxt[:300]
        sep = "&" if "?" in back else "?"
        if not csrf_form_ok(s, sid, flat):
            return RedirectResponse(f"{back}{sep}err=expired", status_code=303)
        doing = flat.get("do", "")
        ids = [d for d in data.get("deck_id", []) if is_digits(d) and len(d) <= 12]
        if doing not in ("move", "visibility"):
            return RedirectResponse(f"{back}{sep}err=invalid", status_code=303)
        if not ids:
            return RedirectResponse(f"{back}{sep}{keep(sub, 'error', 'Tick a deck first.')}", status_code=303)
        if len(ids) > MAX_BULK_DECKS:
            text = (
                f"Select changes at most {MAX_BULK_DECKS} decks at a time. Tick fewer and go on with "
                "the rest after."
            )
            return RedirectResponse(f"{back}{sep}{keep(sub, 'error', text)}", status_code=303)
        folder_id: int | None = None
        folder_name = "the top level"
        want = flat.get("visibility", "")
        if doing == "move":
            raw = flat.get("folder_id", "")
            if raw:
                if not is_digits(raw):
                    return RedirectResponse(f"{back}{sep}err=invalid", status_code=303)
                folder_id = int(raw)
        elif want not in {v for v, _ in VISIBILITIES}:
            return RedirectResponse(f"{back}{sep}err=invalid", status_code=303)
        current_client.set(BROWSER_CLIENT_ID)
        done = there = 0
        failed: list[str] = []
        try:
            if folder_id is not None:
                _info, folder = await decks._folder_in(sub, folder_id)
                folder_name = f"“{folder['name']}”"
            for deck_id in ids:
                try:
                    if doing == "move":
                        changed = await move(sub, deck_id, folder_id)
                    else:
                        changed = await set_visibility(sub, deck_id, want)
                    done += changed
                    there += not changed
                except DeckError as exc:
                    if exc.kind in STOP_KINDS:
                        raise
                    failed.append(f"“{deck_name(sub, deck_id)}” ({str(exc).rstrip('.')})")
        except (DeckError, Unsure) as exc:
            unsure = isinstance(exc, Unsure)
            text = str(exc)
            if done or there or failed or unsure:
                text = f"{_decks(done)} changed, then it stopped: {refusals.sentence(text)}"
                if unsure:
                    text += (
                        f" “{deck_name(sub, deck_id)}” was being sent when it stopped, so it may have gone "
                        f"through{' too' if done else ''}."
                    )
                text += refusals.could_not_change(failed)
                decks.reread_deck_list(sub)
            return RedirectResponse(f"{back}{sep}{keep(sub, 'error', text)}", status_code=303)
        was = "was" if there == 1 else "were"
        if doing == "move":
            text = f"{_decks(done)} moved to {folder_name}."
            already = f"{_decks(there)} {was} already there."
        else:
            text = f"Visibility set on {_decks(done)}."
            already = f"{_decks(there)} {was} {want} already."
        if there and not done:
            text = f"Nothing was changed: {already}"
        elif there:
            text = f"{text} {already}"
        text += refusals.could_not_change(failed)
        decks.reread_deck_list(sub)
        return RedirectResponse(
            f"{back}{sep}{keep(sub, 'ok' if done or there else 'error', text)}", status_code=303
        )
