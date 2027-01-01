from __future__ import annotations

import asyncio
import json
import time
from types import SimpleNamespace
from typing import Any

from starlette.requests import Request
from starlette.responses import JSONResponse, RedirectResponse, Response

from . import alerts_push, localday, notify, prefs, profile_page, ui
from .decks import DeckError
from .digits import is_digits
from .pages import (
    browser_session,
    csrf_form_ok,
    csrf_header_ok,
    login_redirect_here,
    read_limited,
    section_href,
)
from .theme import esc, icon

NO_STORE = {"Cache-Control": "no-store"}
BOX_ROWS = 8
SHOW_CHOICES = (("", "All"), ("unread", "Unread"))
ACTIONS = ("read", "unread", "dismiss", "undo", "read_all", "clear_all")
FOOT = (
    "What you read or dismiss here stays as it is on archidekt.com. Dismissed alerts stay 30 days for Undo."
)
ARK_CHOICE = "<a class='btn btn-plain' href='/account/details/email'>Email and alerts on Archidekt</a>"
EMPTY = "You're all caught up."
EMPTY_HINT = (
    "Changes waiting for you, finished reports, price alerts, new assistants and your Archidekt alerts "
    "show here."
)
NO_MATCH = "No alerts match."
DONE_WORDS = {
    "read": "Marked read.",
    "unread": "Marked unread.",
    "dismiss": "Dismissed.",
    "undo": "Back in your alerts.",
    "read_all": "All marked read.",
    "clear_all": "All cleared.",
}
DONE_CODES = frozenset(DONE_WORDS)
COUNTED_WORDS = {
    "read": "marked read.",
    "unread": "marked unread.",
    "dismiss": "dismissed.",
    "undo": "put back in your alerts.",
    "read_all": "marked read.",
    "clear_all": "cleared.",
}
FOR_ALL = ("read_all", "clear_all")
_MIRRORED: dict[str, int] = {}


def done_words(action: str, changed: int | None, newer: int = 0) -> str:
    if changed is None or (changed == 1 and action not in FOR_ALL):
        return DONE_WORDS[action]
    if changed == 0:
        said = f"No alerts were {COUNTED_WORDS[action]}"
    else:
        said = f"{changed:,} alert{'' if changed == 1 else 's'} {COUNTED_WORDS[action]}"
    if newer:
        said += (
            " 1 newer alert came in after this list was read."
            if newer == 1
            else f" {newer:,} newer alerts came in after this list was read."
        )
    return said


def kinds_for(admin: bool) -> list[notify.Kind]:
    return [k for k in notify.KINDS.values() if admin or not k.admin]


def type_choices(admin: bool) -> tuple[tuple[str, str], ...]:
    return (("", "Every type"),) + tuple((k.key, k.name) for k in kinds_for(admin))


def _has_words(q: str, *parts: Any) -> bool:
    return not q or any(q in str(p or "").casefold() for p in parts)


def waiting_rows(waiting: dict[str, tuple[str, int, str]]) -> list[dict[str, Any]]:
    out = []
    for deck_id, (name, count, pid) in sorted(waiting.items(), key=lambda kv: kv[1][0].lower()):
        if count <= 0:
            continue
        title = notify.new_decks_title(count) if deck_id == "new" else notify.waiting_title(count, name)
        if count == 1 and pid:
            href = f"/proposals/{pid}"
        else:
            href = "/proposals" if deck_id == "new" else f"/decks/{deck_id}"
        out.append(
            {
                "id": None,
                "kind": "waiting",
                "title": title,
                "message": notify.waiting_text(count),
                "href": href,
                "created_at": None,
                "read": False,
            }
        )
    return out


def _shown_title(a: dict[str, Any], kind: str) -> str:
    if kind != "summary":
        return a["title"]
    head, sep, rest = a["title"].partition(" \u00b7 ")
    if not sep:
        return a["title"]
    return f"{head} \u00b7 {summary_title(rest, a.get('created_at'))}"


def kept_rows(alerts: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [
        {
            "id": a["id"],
            "kind": (kind := a.get("kind") or notify.kind_of(a.get("event") or "")),
            "title": _shown_title(a, kind),
            "message": a["message"],
            "href": f"/notifications/open/{a['id']}",
            "created_at": a["created_at"],
            "read": a.get("read_at") is not None,
            "away": safe_path(a.get("path") or "").startswith(alerts_push.ARCHIDEKT_SITE),
        }
        for a in alerts
    ]


def safe_path(path: str) -> str:
    if path.startswith(alerts_push.ARCHIDEKT_SITE) and "\\" not in path:
        return path
    if path.startswith("/") and not path.startswith("//") and "\\" not in path:
        return "/notifications" if path.startswith("/notifications/open/") else path
    return "/notifications"


def narrow(
    rows: list[dict[str, Any]], *, kind: str = "", show: str = "", q: str = ""
) -> list[dict[str, Any]]:
    q = q.casefold().strip()
    out = []
    for r in rows:
        if kind and r["kind"] != kind:
            continue
        if show == "unread" and r["read"]:
            continue
        if q and not _has_words(
            q, r["title"], r["message"], notify.KINDS.get(r["kind"], notify.KINDS["waiting"]).name
        ):
            continue
        out.append(r)
    return out


def _menu(r: dict[str, Any], csrf_in: str, label: str) -> str:
    rid = int(r["id"])
    read_act = "unread" if r["read"] else "read"
    read_word = "Mark unread" if r["read"] else "Mark read"

    def form(action: str, words: str, ic: str) -> str:
        return (
            f"<form method='post' action='/notifications/act'>{csrf_in}"
            f"<input type='hidden' name='action' value='{action}'>"
            f"<input type='hidden' name='ids' value='{rid}'>"
            f"<button type='submit' role='menuitem'>{icon(ic)}{esc(words)}</button></form>"
        )

    return (
        f"<details class='al-menu'><summary class='kebab' aria-label='{esc('Actions for ' + label)}' "
        f"title='Actions'>{icon('more')}</summary><div class='menu' role='menu'>"
        f"{form(read_act, read_word, 'check' if read_act == 'read' else 'bell')}"
        f"{form('dismiss', 'Dismiss', 'x')}</div></details>"
    )


def split_title(title: str, k: notify.Kind) -> tuple[str, str]:
    head, sep, rest = title.partition(" \u00b7 ")
    if sep and rest.strip() and len(head) <= 40:
        return head, rest
    return k.name, title


_OLD_SUMMARY = {"Today": "Daily", "This week": "Weekly"}


def summary_title(title: str, created_at: float | None, now: float | None = None) -> str:
    text = title.strip()
    span = _OLD_SUMMARY.get(text) or next((w for w in ("Daily", "Weekly") if text.startswith(w + ", ")), None)
    if span is None or not created_at:
        return title
    day = localday.day_of(created_at)
    this_year = localday.day_of(time.time() if now is None else now)[:4]
    return f"{span}, {ui.day_text(day, this_year)}".replace("\u00a0", " ")


def row_html(r: dict[str, Any], *, now: float | None = None, csrf_in: str = "") -> str:
    k = notify.KINDS.get(r["kind"]) or notify.KINDS["waiting"]
    word, title = split_title(r["title"], k)
    if k.key == "summary":
        title = summary_title(title, r["created_at"], now)
    unread = not r["read"]
    when = ui.when_text(r["created_at"], now=now) if r["created_at"] else "Waiting now"
    state = "Unread" if unread else "Read"
    attrs = f" data-alert='{int(r['id'])}' data-read='{0 if unread else 1}'" if r["id"] is not None else ""
    cls = "al-row" + (" unread" if unread else "") + (" live" if r["id"] is None else "")
    dot = "<span class='al-dot' aria-hidden='true'></span>" if unread else ""
    label = f"{word} \u00b7 {title}"
    away = " target='_blank' rel='noopener'" if r.get("away") else ""
    ext = "<span class='sr-only'> (opens Archidekt in a new tab)</span>" if r.get("away") else ""
    return (
        f"<li class='{cls}' data-kind='{esc(k.key)}'{attrs}>"
        f"<a class='al-main' href='{esc(r['href'])}'{away}>"
        f"<span class='al-ic k-{esc(k.key)}' aria-hidden='true'>{icon(k.icon)}</span>"
        "<span class='al-body'>"
        f"<span class='al-meta'><span class='as-one'>{dot}<span class='al-type'>{esc(word)}</span></span>"
        "<span class='sr-only'>, </span>"
        f"<span class='al-when'>{esc(when)}</span><span class='sr-only'>, {state}</span></span>"
        f"<b class='al-title'>{esc(title)}</b>"
        f"<span class='al-text'>{esc(r['message'])}</span>{ext}</span></a>"
        f"{_menu(r, csrf_in, label) if r['id'] is not None else ''}</li>"
    )


def list_html(rows: list[dict[str, Any]], *, filtered: bool, csrf_in: str = "", boxed: bool = False) -> str:
    if not rows:
        if filtered:
            return f"<p class='al-empty muted'>{NO_MATCH}</p>"
        if not boxed:
            return ui.empty(EMPTY, EMPTY_HINT)
        return (
            f"<div class='al-empty'>{icon('check')}<p><b>{EMPTY}</b></p>"
            f"<p class='muted'>{esc(EMPTY_HINT)}</p></div>"
        )
    now = time.time()
    return (
        f"<ul class='al-list' role='list'>{''.join(row_html(r, now=now, csrf_in=csrf_in) for r in rows)}</ul>"
    )


def newest_kept(rows: list[dict[str, Any]]) -> int:
    return max((int(r["id"]) for r in rows if r.get("id") is not None), default=0)


def tools_html(csrf_in: str, *, any_unread: bool, any_rows: bool, newest: int | None = None) -> str:
    upto = "" if newest is None else f"<input type='hidden' name='upto' value='{newest}'>"
    shown_to = "" if newest is None else f" data-upto='{newest}'"

    def form(action: str, words: str, short: str, ic: str, *, disabled: bool) -> str:
        dis = " disabled" if disabled else ""
        return (
            f"<form method='post' action='/notifications/act'>{csrf_in}"
            f"<input type='hidden' name='action' value='{action}'>{upto}"
            f"<button type='submit' class='btn-plain' data-al-all='{action}'{shown_to}{dis}>"
            f"{icon(ic)}<span class='al-long'>{esc(words)}</span><span class='al-short'>{esc(short)}</span>"
            "</button></form>"
        )

    return (
        "<div class='al-acts'>"
        + form("read_all", "Mark all read", "Read all", "check", disabled=not any_unread)
        + form("clear_all", "Clear all", "Clear all", "x", disabled=not any_rows)
        + f"<a class='btn btn-plain' href='{section_href('notifications')}'>{icon('settings')}Settings</a>"
        "</div>"
    )


async def mirror_archidekt(state: Any, sub: str, *, force: bool = False) -> str:
    decks = state.decks
    if not decks.status(sub)["linked"]:
        return ""
    try:
        n = await profile_page.unseen_count(decks, sub)
    except DeckError as exc:
        return str(exc)
    if not force and (n == 0 or _MIRRORED.get(sub) == n):
        return ""
    try:
        got = await profile_page.notification_list(decks, sub)
    except DeckError as exc:
        return str(exc)
    await asyncio.to_thread(alerts_push.mirror, state.db, sub, got.get("notifications") or [])
    _MIRRORED[sub] = 0
    if len(_MIRRORED) > 5000:
        _MIRRORED.clear()
    return ""


def _ids(raw: Any) -> list[int]:
    if isinstance(raw, int | str):
        raw = str(raw).split(",")
    out = []
    for v in raw if isinstance(raw, list) else []:
        s = str(v).strip()
        if is_digits(s) and len(s) <= 12:
            out.append(int(s))
    return out[:500]


def _upto(raw: Any) -> int | None:
    s = str(raw if raw is not None else "").strip()
    return int(s) if is_digits(s) and len(s) <= 12 else None


def act(state: Any, sub: str, action: str, ids: list[int], *, upto: int | None = None) -> list[int]:
    db = state.db
    if action == "read":
        changed = db.set_gateway_alerts_read(sub, ids)
    elif action == "unread":
        changed = db.set_gateway_alerts_read(sub, ids, read=False)
    elif action == "dismiss":
        changed = db.dismiss_gateway_alerts(sub, ids)
    elif action == "undo":
        changed = db.dismiss_gateway_alerts(sub, ids, undo=True)
    elif action == "read_all":
        changed = db.set_gateway_alerts_read(sub, None, upto=upto)
    elif action == "clear_all":
        changed = db.dismiss_gateway_alerts(sub, None, upto=upto)
    else:
        return []
    if action in ("read", "dismiss", "read_all", "clear_all") and changed and state.notifier is not None:
        state.notifier.withdraw_alerts(sub, changed)
    return changed


def kept_counts(state: Any, sub: str) -> dict[str, int]:
    kept = state.db.gateway_alerts(sub)
    return {"kept": len(kept), "kept_unread": sum(1 for a in kept if a.get("read_at") is None)}


def add_alerts_routes(server: Any, state: Any, h: SimpleNamespace) -> None:
    decks = h.decks
    page = h.page
    s = h.s

    def is_admin(sub: str) -> bool:
        user = state.db.get_user(sub) or {}
        return bool(s.admin_group and s.admin_group in (user.get("groups") or []))

    async def waiting_of(sub: str) -> dict[str, tuple[str, int, str]]:
        try:
            return await asyncio.to_thread(decks.waiting_by_deck, sub)
        except Exception:
            return {}

    @server.custom_route("/notifications/count", methods=["GET"], include_in_schema=False)
    async def count(request: Request) -> Response:
        sub, _sid = browser_session(state, request)
        if not sub:
            return JSONResponse({"ok": False}, status_code=401, headers=NO_STORE)
        await mirror_archidekt(state, sub)
        n = state.db.unseen_gateway_alerts(sub)
        return JSONResponse({"ok": True, "unseen": n}, headers=NO_STORE)

    @server.custom_route("/notifications", methods=["GET"], include_in_schema=False)
    async def notifications(request: Request) -> Response:
        sub, sid = browser_session(state, request)
        if not sub:
            return login_redirect_here(request, "/notifications")
        wants_json = "application/json" in (request.headers.get("accept") or "")
        cross_site = not prefs.from_this_site(request)
        error = ""
        if not cross_site:
            error = await mirror_archidekt(state, sub, force=True)
        unseen = state.db.unseen_gateway_alerts(sub)
        live = notify.prefs(state.db, sub)["deliver"].get("waiting") != "off"
        rows = (waiting_rows(await waiting_of(sub)) if live else []) + kept_rows(state.db.gateway_alerts(sub))
        if not cross_site:
            state.db.mark_gateway_alerts_seen(sub)
        unread = sum(1 for r in rows if not r["read"])
        from .pages import _csrf

        csrf = _csrf(s, sid)
        csrf_in = f"<input type='hidden' name='csrf' value='{esc(csrf)}'>" if csrf else ""
        err = (
            ui.notice(f"Archidekt's alerts couldn't be read: {error}", "warn", role="status") if error else ""
        )
        if wants_json:
            shown = rows[:BOX_ROWS]
            body = err + list_html(shown, filtered=False, csrf_in=csrf_in, boxed=True)
            return JSONResponse(
                {
                    "ok": True,
                    "unseen": unseen,
                    "unread": unread,
                    "total": len(rows),
                    "html": body,
                    "newest": newest_kept(rows),
                    **kept_counts(state, sub),
                },
                headers=NO_STORE,
            )
        qp = request.query_params
        admin = is_admin(sub)
        kinds = type_choices(admin)
        kind = qp.get("type") if qp.get("type") in {v for v, _ in kinds} else ""
        show = qp.get("show") if qp.get("show") in {v for v, _ in SHOW_CHOICES} else ""
        q = (qp.get("q") or "").strip()[:100]
        shown = narrow(rows, kind=kind, show=show, q=q)
        tools = ui.toolbar(
            "/notifications",
            search_label="Search alerts",
            placeholder="Search alerts|Search",
            q=q,
            filters=[
                ui.filter_select("type", "Type", kinds, kind),
                ui.filter_select("show", "Show", SHOW_CHOICES, show),
            ],
        )
        done = qp.get("done")
        note = (
            ui.notice(
                done_words(done, _upto(qp.get("n")), _upto(qp.get("newer")) or 0),
                "ok",
                role="status",
                cls="once",
            )
            if done in DONE_CODES and not cross_site
            else ""
        )
        link_note = ""
        if not decks.status(sub)["linked"] and not cross_site:
            link_note = (
                "<div class='al-linknote'><p class='muted'>Link your Archidekt account to see its alerts "
                "here.</p><a class='btn btn-plain' href='/account/details/archidekt'>Link Archidekt</a></div>"
            )
        if cross_site:
            body_list = f"<p><a class='btn' href='/notifications'>{icon('bell')} Show my alerts</a></p>"
        else:
            body_list = err + list_html(shown, filtered=bool(kind or show or q), csrf_in=csrf_in)
        tag = f" <span class='ui-tag bell-badge' title='{unread} unread'>{unread} unread</span>"
        badge = tag if unread and not cross_site else ""
        kept_any = any(r["id"] is not None for r in rows)
        any_unread = any(not r["read"] and r["id"] is not None for r in rows)
        head_tools = (
            ""
            if cross_site
            else tools_html(csrf_in, any_unread=any_unread, any_rows=kept_any, newest=newest_kept(rows))
        )
        return page(
            "Alerts",
            "<div class='bell-page'>"
            f"<div class='ui-head phead al-head'>{ui.title(f'Alerts{badge}')}"
            "<p class='ui-sub'>What needs you and what happened, from this gateway and from Archidekt.</p>"
            f"{head_tools}</div>"
            f"{note}{tools}{link_note}<div class='card al-card' data-al-page>{body_list}</div>"
            f"<div class='al-foot'><p class='muted small bell-foot'>{esc(FOOT)}</p>{ARK_CHOICE}</div></div>",
            sub=sub,
            sid=sid,
            current="/notifications",
            heading=False,
            main_class="ui-narrow",
        )

    @server.custom_route("/notifications/open/{alert_id}", methods=["GET"], include_in_schema=False)
    async def open_alert(request: Request) -> Response:
        sub, _sid = browser_session(state, request)
        raw = request.path_params.get("alert_id", "")
        if not sub:
            return login_redirect_here(request, f"/notifications/open/{raw}")
        if not is_digits(str(raw)) or len(str(raw)) > 12:
            return RedirectResponse("/notifications", 303)
        a = state.db.gateway_alert(sub, int(raw))
        if a is None:
            return RedirectResponse("/notifications", 303)
        if prefs.from_this_site(request) and a.get("read_at") is None:
            await asyncio.to_thread(act, state, sub, "read", [a["id"]])
        path = safe_path(a["path"])
        return RedirectResponse(path, 303)

    @server.custom_route("/notifications/act", methods=["POST"], include_in_schema=False)
    async def act_route(request: Request) -> Response:
        sub, sid = browser_session(state, request)
        as_json = "application/json" in (request.headers.get("content-type") or "")
        if not sub:
            if as_json:
                return JSONResponse({"ok": False, "error": "unauthenticated"}, 401, headers=NO_STORE)
            return login_redirect_here(request, "/notifications")
        raw = await read_limited(request, 16_384)
        if as_json:
            if not csrf_header_ok(s, sid, request):
                return JSONResponse(
                    {"ok": False, "error": "csrf", "message": "Reload the page and try again."},
                    403,
                    headers=NO_STORE,
                )
            try:
                body = json.loads(raw or b"{}")
                if not isinstance(body, dict):
                    raise ValueError
            except ValueError:
                return JSONResponse(
                    {"ok": False, "error": "invalid", "message": "Send JSON."}, 400, headers=NO_STORE
                )
        else:
            from urllib.parse import parse_qs

            fields = parse_qs((raw or b"").decode("utf-8", "replace"))
            body = {k: v[0] for k, v in fields.items()}
            if not csrf_form_ok(s, sid, body):
                return page("Alerts", h.EXPIRED, sub=sub, sid=sid, status=403)
        action = str(body.get("action") or "")
        if action not in ACTIONS:
            if as_json:
                return JSONResponse(
                    {"ok": False, "error": "invalid", "message": "That is not something this page can do."},
                    400,
                    headers=NO_STORE,
                )
            return RedirectResponse("/notifications", 303)
        ids = _ids(body.get("ids"))
        upto = _upto(body.get("upto")) if action in FOR_ALL else None
        changed = await asyncio.to_thread(act, state, sub, action, ids, upto=upto)
        newer = (
            sum(
                1
                for a in state.db.gateway_alerts(sub)
                if a["id"] > upto and (action == "clear_all" or a.get("read_at") is None)
            )
            if upto is not None
            else 0
        )
        if as_json:
            return JSONResponse(
                {
                    "ok": True,
                    "changed": changed,
                    "message": done_words(action, len(changed), newer),
                    "unseen": state.db.unseen_gateway_alerts(sub),
                    **kept_counts(state, sub),
                },
                headers=NO_STORE,
            )
        said = "" if len(changed) == 1 and action not in FOR_ALL else f"&n={len(changed)}"
        said += f"&newer={newer}" if newer else ""
        return RedirectResponse(f"/notifications?done={action}{said}", 303)


def assistant_view(state: Any, sub: str, limit: int = 30) -> list[dict[str, Any]]:
    out = []
    kinds = tuple(k for k in notify.KINDS if k not in ("archidekt", "waiting"))
    for a in state.db.gateway_alerts(sub, kinds=kinds)[:limit]:
        k = notify.KINDS.get(a.get("kind") or "")
        out.append(
            {
                "type": k.name if k else "Gateway",
                "title": a["title"],
                "text": a["message"],
                "when": int(a["created_at"]),
                "read": a.get("read_at") is not None,
            }
        )
    return out
