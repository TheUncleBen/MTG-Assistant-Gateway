from __future__ import annotations

import calendar
import re
import time
from collections.abc import Sequence
from typing import Any
from urllib.parse import urlencode

from . import localday, ui
from .decks import actor_label, without_tabs_note
from .reports_page import source_label_html
from .theme import esc as _esc
from .theme import icon, plural, time_html
from .waiting_strip import change_words, count_stays

PAGE = ui.PER_PAGE
MAX_OFFSET = 2000
TYPES = (("all", "Everything"), ("changes", "Changes"), ("snapshots", "Snapshots"), ("tests", "Tests"))
OLD_TYPES = {"restores": "changes", "reports": "tests"}
WHENS = (
    ("", "Any time"),
    ("today", "Today"),
    ("7d", "Last 7 days"),
    ("30d", "Last 30 days"),
    ("90d", "Last 90 days"),
    ("year", "This year"),
)
WHEN_DAYS = {"today": 1, "7d": 7, "30d": 30, "90d": 90}
GROUPS = (("day", "Group by day"), ("deck", "Group by deck"))
DEFAULTS = {"type": "all", "group": "day"}
PAGE_SUB_TEXT = (
    "Applied changes, snapshots and tests of your decks and lists. Waiting changes are under Proposals."
)
SNAPSHOT_WORDS = (
    "Restore makes a proposal that puts the deck back to this snapshot; you review and confirm it "
    "before anything changes on Archidekt. Test this version plays the deck as this snapshot recorded "
    "it; the test is filed under the deck, and nothing changes on Archidekt."
)
GONE_DECK_WORDS = (
    "This deck is no longer on your Archidekt account (deleted there?), so the snapshot cannot be "
    "restored onto it. Make a new deck from this proposes a new deck with the snapshot's name, format, "
    "cards, categories, description and bracket; you review and apply it before anything is made on "
    "Archidekt. Test this version plays the deck as this snapshot recorded it; nothing changes on Archidekt."
)
NO_WHO = "Snapshots do not record who made them"
NOTHING_YET = (
    "Nothing yet. The changes applied to your decks, the snapshots taken before them and your tests appear "
    "here."
)


def read_query(params: Any) -> dict[str, Any]:
    kind = (params.get("type") or "all").strip().lower()
    kind = OLD_TYPES.get(kind, kind)
    when = (params.get("when") or "").strip().lower()
    group = (params.get("group") or "day").strip().lower()
    opened = (params.get("open") or "").strip()
    try:
        offset = int(params.get("offset") or 0)
    except ValueError:
        offset = 0
    return {
        "deck_id": (params.get("deck_id") or "").strip()[:40],
        "type": kind if kind in {t for t, _ in TYPES} else "all",
        "when": when if when in {w for w, _ in WHENS} else "",
        "group": group if group in {g for g, _ in GROUPS} else "day",
        "q": (params.get("q") or "").strip()[:120],
        "order": "old" if params.get("order") == "old" else "",
        "offset": max(0, min(offset, MAX_OFFSET)),
        "open": opened if re.fullmatch(r"[spr]-[A-Za-z0-9_-]{1,64}", opened) else "",
    }


def is_filtered(query: dict[str, Any]) -> bool:
    return any(
        v and v != DEFAULTS.get(k, "")
        for k, v in query.items()
        if k not in ("offset", "group", "order", "open")
    )


def _group_select(chosen: str) -> str:
    html = ui.filter_select("group", "Group by", list(GROUPS), chosen)
    for value, words in GROUPS:
        row = words.removeprefix("Group by ").capitalize()
        html = html.replace(f"<option value='{value}'", f"<option value='{value}' data-row='{row}'")
    return html


def when_since(when: str, *, now: int | None = None) -> int | None:
    now = int(time.time()) if now is None else now
    if when == "year":
        return localday.year_start(now)
    days = WHEN_DAYS.get(when)
    if not days:
        return None
    return localday.day_start(now, days - 1)


def query_string(query: dict[str, Any], **override: Any) -> str:
    q = {**query, **override}
    pairs = [(k, v) for k, v in q.items() if v not in ("", 0, None) and v != DEFAULTS.get(k)]
    return "?" + urlencode(pairs) if pairs else ""


def _chip(e: dict[str, Any]) -> str:
    return ui.app_chip(e["app"], client_id=e.get("client"))


def _client(created_by: str | None) -> str | None:
    m = re.fullmatch(r"app: .+ \((.+)\)", created_by or "")
    return m.group(1) if m else None


def _app(created_by: str | None) -> str | None:
    label = created_by or ""
    if label == "browser":
        return "You"
    if label == "administrator":
        return "The administrator"
    if label.startswith("app: "):
        name = re.sub(r" \(.+\)$", "", label[5:])
        return name if name != label[5:] else "An assistant"
    return None


def _taken(text: str) -> int | None:
    try:
        return int(calendar.timegm(time.strptime(str(text), "%Y-%m-%d %H:%M UTC")))
    except (TypeError, ValueError):
        return None


CHANGE_WORDS = {
    "create_deck": "Made the deck",
    "details": "Changed the deck's details",
    "categories": "Changed the deck's categories",
    "lists": "Changed your Archidekt lists",
}


def _said(summary: str, lines: list[str]) -> str:
    done, rest = [], summary
    for line in lines:
        after = rest.removeprefix(line)
        if not line or after == rest or not (after == "" or after.startswith(("; ", " (+"))):
            break
        done.append(change_words(line))
        rest = after.removeprefix("; ")
        if not after.startswith("; "):
            return "; ".join(done) + rest
    if not done and lines and lines[0].startswith(summary):
        return change_words(summary)
    if not done:
        return "; ".join(change_words(x) for x in summary.split("; "))
    return "; ".join([*done, change_words(rest)])


def _change_event(p: dict[str, Any]) -> dict[str, Any]:
    summary = without_tabs_note(str(p.get("summary") or "")).strip()
    lead = CHANGE_WORDS.get(str(p.get("kind") or ""), "Applied a change")
    session = p.get("session") or []
    diff = without_tabs_note(str(p.get("diff_text") or ""))
    if len(session) > 1:
        lines = [
            ln
            for e in session
            for ln in without_tabs_note(str(e.get("diff_text") or "")).splitlines()
            if ln.strip()
        ]
        said = "; ".join(change_words(x) for x in lines[:3])
        said += f" (+{len(lines) - 3} more)" if len(lines) > 3 else ""
        lead = f"{len(session)} edits on the deck page"
        diff = "\n".join(lines)
    else:
        said = _said(summary, diff.splitlines())
    said = count_stays(said)
    line = _esc(f"{lead}: {said}" if said else lead)
    details = (f"<pre class='diff'>{_esc(diff)}</pre>" if diff.strip() else "") + str(
        p.get("before_html") or ""
    )
    return {
        "key": f"p-{p['id']}",
        "panel_actions": [ui.button_link("Open the review page", f"/proposals/{p['id']}")],
        "ts": int(p.get("applied_at") or p.get("created_at") or 0),
        "kind": "change",
        "deck_id": p.get("deck_id"),
        "deck_name": p.get("deck_name") or p.get("deck_id"),
        "line": line,
        "review": f"/proposals/{p['id']}",
        "app": _app(p.get("created_by")),
        "client": _client(p.get("created_by")),
        "who": True,
        "action": "",
        "details": details,
    }


def result_words(r: dict[str, Any]) -> list[str]:
    h = r.get("headline") or {}
    out = []
    turn = h.get("commander_turn")
    if isinstance(turn, (int, float)):
        out.append(f"Commander turn {turn:g}")
    kill = h.get("kill_median_turn")
    if isinstance(kill, (int, float)):
        out.append(f"{'lethal' if out else 'Lethal'} ({h.get('kill_damage') or 40} damage) by turn {kill:g}")
    win = h.get("win") or {}
    if win and win.get("enough", True) and isinstance(win.get("rate"), (int, float)):
        out.append(
            f"Forge won {round(100 * float(win['rate']))}% of {plural(int(win.get('games') or 0), 'game')}"
        )
    elif win:
        out.append(f"{plural(int(win.get('games') or 0), 'Forge game')} so far")
    return out


def _binder_copy_event(x: dict[str, Any], csrf_input: str) -> dict[str, Any]:
    sid = _esc(x["snapshot_id"])
    count = x.get("card_count")
    line = plural(count, "card") if isinstance(count, int) else "Your whole binder"
    line += " as your binder stood just before it was cleared"
    restore_form = (
        "<form method='post' action='/collection/restore' class='hy-restore'>"
        + csrf_input
        + f"<input type='hidden' name='snapshot_id' value='{sid}'>"
        + "<button type='submit' class='btn-plain' data-busy-label='Starting…'>Restore to my binder</button>"
        "</form>"
    )
    csv_link = ui.button_link("Download CSV", f"/collection/snapshots/{sid}.csv", icon_name="download")
    words = (
        "<p>Restore to my binder adds every card in this copy back to your Archidekt binder, with its "
        "finish, condition, language, tags and price paid. It runs on the Binder page, where you can "
        "follow it. Cards already in your binder are added to, not replaced. The CSV is the same "
        "list, ready for Archidekt's own import.</p>"
    )
    review = f"/proposals/{x['proposal_id']}" if x.get("proposal_id") else None
    link = "<p>" + ui.cap_link("The clear it was kept before", review) + "</p>" if review else ""
    return {
        "key": f"s-{x['snapshot_id']}",
        "ts": int(x.get("taken_at") or 0),
        "kind": "snapshot",
        "deck_id": BINDER_ID,
        "deck_name": x.get("deck_name") or "Your binder",
        "line": _esc(line),
        "review": review,
        "backup": None,
        "app": None,
        "who": False,
        "action": restore_form,
        "details": link + words,
        "panel_actions": [restore_form, csv_link],
    }


def build_events(
    restores: list[dict[str, Any]],
    snapshots: list[dict[str, Any]],
    reports: list[dict[str, Any]],
    *,
    csrf_input: str,
    client_names: dict[str, str | None] | None = None,
    oldest_first: bool = False,
) -> list[dict[str, Any]]:
    events: list[dict[str, Any]] = []
    for p in restores:
        if p.get("kind") != "restore":
            events.append(_change_event(p))
            continue
        taken = _taken(p.get("taken") or "")
        when = f"Put back as it stood on {time_html(taken)}" if taken else "Put back as a snapshot had it"
        line = when
        diff = str(p.get("diff_text") or "")
        details = f"<p>{when}.</p>" + (f"<pre class='diff'>{_esc(diff)}</pre>" if diff.strip() else "")
        events.append(
            {
                "key": f"p-{p['id']}",
                "ts": int(p.get("applied_at") or p.get("created_at") or 0),
                "kind": "restore",
                "deck_id": p.get("deck_id"),
                "deck_name": p.get("deck_name") or p.get("deck_id"),
                "line": line,
                "review": f"/proposals/{p['id']}",
                "app": _app(p.get("created_by")),
                "client": _client(p.get("created_by")),
                "who": True,
                "action": "",
                "details": details,
                "panel_actions": [ui.button_link("Open the review page", f"/proposals/{p['id']}")],
            }
        )
    for x in snapshots:
        if str(x.get("deck_id") or "") == BINDER_ID:
            events.append(_binder_copy_event(x, csrf_input))
            continue
        bits: list[str] = []
        count = x.get("card_count")
        if x.get("deck_gone"):
            bits.append("Deleted on Archidekt")
            if count is not None:
                bits.append(plural(count, "card"))
        else:
            summary = "The deck as it stood" if count is not None else "The whole deck as it stood"
            if x.get("stopped_attempt"):
                summary += " just before an apply that stopped before it changed anything"
            elif x.get("proposal_id"):
                summary += " just before a change was applied"
            bits.append(_esc(summary + (f" ({plural(count, 'card')})" if count is not None else "")))
        if x.get("backup_gone"):
            bits.append("its backup copy is no longer on Archidekt")
        restore_form = (
            "<form method='post' action='/history/restore' class='hy-restore'>"
            + csrf_input
            + f"<input type='hidden' name='snapshot_id' value='{_esc(x['snapshot_id'])}'>"
            + "<button type='submit' class='btn-plain'>Restore (review first)</button></form>"
        )
        test_form = (
            f"<form method='post' action='/history/snapshots/{_esc(x['snapshot_id'])}/test' class='hy-test'>"
            + csrf_input
            + "<button type='submit' class='btn-plain' data-busy-label='Testing…'>Test this version</button>"
            "</form>"
        )
        if x.get("deck_gone"):
            new_deck_form = (
                f"<form method='post' action='/history/snapshots/{_esc(x['snapshot_id'])}/new-deck' "
                "class='hy-new-deck'>"
                + csrf_input
                + "<button type='submit' class='btn-plain' data-busy-label='Proposing…'>"
                "Make a new deck from this</button></form>"
            )
            restore = f"<p>{_esc(GONE_DECK_WORDS)}</p>"
            action = new_deck_form
        else:
            restore = f"<p>{_esc(SNAPSHOT_WORDS)}</p>"
            action = restore_form
        backup = ""
        if x.get("backup_gone"):
            backup = (
                "<p>The Archidekt backup copy made with it is no longer on Archidekt (deleted there). "
                "Restore does not need it: it uses this snapshot, kept in the gateway.</p>"
            )
        elif x.get("backup_url"):
            backup = (
                "<p>"
                + ui.cap_link(
                    "Backup copy on Archidekt",
                    str(x["backup_url"]),
                    attrs="target='_blank' rel='noopener noreferrer'",
                )
                + "</p>"
            )
        link = (
            "<p>" + ui.cap_link("The change it was taken before", f"/proposals/{x['proposal_id']}") + "</p>"
            if x.get("proposal_id")
            else ""
        )
        events.append(
            {
                "key": f"s-{x['snapshot_id']}",
                "ts": int(x.get("taken_at") or 0),
                "kind": "snapshot",
                "deck_id": x.get("deck_id"),
                "deck_name": x.get("deck_name") or x.get("deck_id"),
                "line": ui.facts(bits, html=True),
                "review": f"/proposals/{x['proposal_id']}" if x.get("proposal_id") else None,
                "backup": str(x["backup_url"]) if x.get("backup_url") and not x.get("backup_gone") else None,
                "app": None,
                "who": False,
                "action": action + test_form,
                "details": link + backup + restore,
                "panel_actions": [action, test_form],
            }
        )
    for r in reports:
        m = r.get("metrics") or {}
        bits = []
        if m.get("card_count") is not None:
            bits.append(plural(m["card_count"], "card"))
        if m.get("land_count") is not None:
            bits.append(plural(m["land_count"], "land"))
        if m.get("average_mana_value") is not None:
            bits.append(f"average mana value {float(m['average_mana_value']):.1f}")
        if m.get("price_total"):
            bits.append(f"${float(m['price_total']):,.0f}")
        if r.get("bracket_set"):
            bits.append(f"bracket {r['bracket_set']}")
        elif r.get("bracket_estimate"):
            bits.append(f"bracket about {r['bracket_estimate']}")
        results = result_words(r)
        sim = (
            "the solo test is running"
            if r.get("research") == "running"
            else " · ".join(results)
            if results
            else "with a solo test"
            if r.get("has_goldfish")
            else "statistics only"
        )
        if results:
            bits = []
        client = r.get("created_by_client")
        app = (
            _app(actor_label(client, (client_names or {}).get(client) if client else None))
            if client
            else None
        )
        href = f"/history/reports/{r['report_id']}"
        open_report = ui.button_link("Open report", href)
        events.append(
            {
                "key": f"r-{r['report_id']}",
                "ts": int(r.get("taken_at") or 0),
                "kind": "report",
                "deck_id": r.get("deck_id"),
                "deck_name": r.get("deck_name") or r.get("deck_id"),
                "state": r["status"] if r.get("status") and r.get("status") != "complete" else "",
                "line": ui.facts(
                    [
                        source_label_html(r),
                        *(_esc(x) for x in ((", ".join(bits) + f" · {sim}") if bits else sim).split(" · ")),
                    ],
                    html=True,
                ),
                "app": app,
                "client": client,
                "who": True,
                "action": open_report,
                "href": href,
                "details": "",
            }
        )
    events.sort(key=lambda e: e["ts"], reverse=not oldest_first)
    return events


KIND_LABELS = {
    "change": ("Change", "green", "check"),
    "snapshot": ("Snapshot", "grey", "history"),
    "restore": ("Restore", "green", "undo"),
    "report": ("Test", "plain", "report"),
}
REPORT_STATES = {
    "running": ("Running", "orange", "spinner"),
    "queued": ("Queued", "orange", "clock"),
    "partial": ("Partial", "orange", "alert"),
    "failed": ("Failed", "red", "alert"),
}


def _type_html(e: dict[str, Any]) -> str:
    word, colour, ic = KIND_LABELS[e["kind"]]
    out = ui.label(word, colour, ic)
    st = e.get("state") or ""
    if st:
        w, c, i = REPORT_STATES.get(st, (st.capitalize(), "orange", "clock"))
        out += ui.label(w, c, i)
    return out


def _day_label(day: str, today: str, yesterday: str) -> str:
    if day == today:
        return "Today"
    if day == yesterday:
        return "Yesterday"
    return f"{time.strftime('%A', time.strptime(day, '%Y-%m-%d'))}, {ui.day_text(day, today)}"


COLS = ("minmax(0,1fr) auto",) * 3


def deck_href(deck_id: Any) -> str:
    if str(deck_id) == BINDER_ID:
        return "/collection"
    return "/lists" if str(deck_id) == LISTS_ID else f"/decks/{_esc(str(deck_id))}"


def _row_html(e: dict[str, Any], query: dict[str, Any], *, now: float, under_day: bool = False) -> str:
    name = _esc(e["deck_name"])
    href = e.get("href") or "/history" + query_string(query, open=e["key"])
    word = "Open" if e.get("href") else "Details"
    who = _chip(e) if e["who"] else f"<span class='sr-only'>{_esc(NO_WHO)}</span>"
    when = ui.when_at(e["ts"]) if under_day else ui.when(e["ts"], now=now)
    cls = "tr" + (" open" if query.get("open") == e["key"] else "")
    deck = (
        f" data-deck='{_esc(e['deck_id'])}' data-deck-href='{deck_href(e['deck_id'])}'"
        if e.get("deck_id")
        else ""
    )
    label = f"{KIND_LABELS[e['kind']][0]}: {e['deck_name']}"
    links = (f" data-review='{_esc(e['review'])}'" if e.get("review") else "") + (
        f" data-backup='{_esc(e['backup'])}'" if e.get("backup") else ""
    )
    acts = ui.row_actions(
        ui.row_open(href, word), ui.row_menu(href, label), hidden_html=e.get("action") or ""
    )
    return (
        f"<div class='{cls}'{deck}{links}>"
        f"<span class='title'><a class='t' href='{_esc(href)}'>{name}</a>"
        f"<span class='deck'>{e['line']}</span>"
        f"<span class='sub'>{_type_html(e)}{who}{when}</span></span>{acts}</div>"
    )


def events_html(
    events: list[dict[str, Any]],
    *,
    now: int | None = None,
    group: str = "day",
    query: dict[str, Any] | None = None,
    more: bool = False,
    prev_ts: int | None = None,
    next_ts: int | None = None,
) -> str:
    query = query or {}
    now = int(time.time()) if now is None else now
    before = bool(query.get("offset"))
    out = [ui.table_open(*COLS, cls="hy-table ui-rows", label="History")]
    if group == "deck":
        order: list[str] = []
        by_deck: dict[str, list[dict[str, Any]]] = {}
        for e in events:
            key = str(e.get("deck_id") or e.get("deck_name") or "")
            if key not in by_deck:
                order.append(key)
                by_deck[key] = []
            by_deck[key].append(e)
        for key in order:
            rows = by_deck[key]
            name = _esc(rows[0].get("deck_name") or key)
            deck_id = rows[0].get("deck_id")
            heading = f"<a href='{deck_href(deck_id)}'>{name}</a>" if deck_id else name
            count = "" if before or more else f"<small>{plural(len(rows), 'entry', 'entries')}</small>"
            extra = ""
            if deck_id and not query.get("deck_id"):
                own = query_string({**query, "offset": 0, "open": ""}, deck_id=str(deck_id))
                extra = ui.cap_link("Only this deck", f"/history{own}")
            out.append(
                f"<div class='tr group hy-group nochk'><span class='m'>{heading}"
                f"{count}</span>"
                f"<span class='act'>{extra}</span></div>"
            )
            out += [_row_html(e, query, now=now) for e in rows]
    else:
        today = localday.day_of(now)
        yesterday = localday.day_of(localday.day_start(now) - 1)
        days: list[tuple[str, list[dict[str, Any]]]] = []
        for e in events:
            day = localday.day_of(e["ts"])
            if not days or days[-1][0] != day:
                days.append((day, []))
            days[-1][1].append(e)
        for i, (day, rows) in enumerate(days):
            cut = (before and i == 0 and (prev_ts is None or localday.day_of(prev_ts) == day)) or (
                more and i == len(days) - 1 and (next_ts is None or localday.day_of(next_ts) == day)
            )
            label = _day_label(day, today, yesterday)
            out.append(ui.day_row(label if cut else f"{label}\u00a0·\u00a0{len(rows):,}"))
            out += [_row_html(e, query, now=now, under_day=True) for e in rows]
    out.append("</div><i hidden data-local-days></i>")
    return "".join(out)


DELETED_NOTICES = {"report": "The report was deleted.", "snapshot": "The snapshot was deleted."}


def delete_box_html(
    what: str,
    action: str,
    csrf_input: str,
    *,
    box_id: str,
    held: str = "",
    open: bool = False,
    close_href: str,
    in_menu: bool = False,
) -> tuple[str, str]:
    opener_href = close_href + ("&" if "?" in close_href else "?") + "box=delete"
    opener = (
        ui.menu_opener("Delete…", opener_href, box_id, icon_name="trash", danger=True)
        if in_menu
        else ui.box_opener("Delete…", opener_href, box_id, kind="danger")
    )
    if held:
        body = f"<p>{_esc(held)}</p>"
        actions = [ui.box_button("Close", cancel=True)]
    else:
        gone = (
            "Its numbers leave your Reports and History pages and any deck trend it was part of."
            if what == "report"
            else "Restore can no longer put the deck back to it."
        )
        body = (
            f"<form id='{box_id}f' class='inbox' method='post' action='{_esc(action)}'>{csrf_input}"
            f"<p>{gone} This can't be undone. Nothing changes on Archidekt.</p></form>"
        )
        actions = [
            ui.box_button("Keep it", cancel=True),
            ui.box_button(f"Delete {what}", kind="danger-solid", form=f"{box_id}f"),
        ]
    box = ui.box(box_id, f"Delete this {what}?", body, actions=actions, open=open, close_href=close_href)
    return opener, box


def details_panel(
    e: dict[str, Any], query: dict[str, Any], *, extra_html: str = "", extra_actions: Sequence[str] = ()
) -> str:
    word = KIND_LABELS[e["kind"]][0]
    actions = [*e.get("panel_actions", ()), *extra_actions]
    acts = f"<div class='ui-actions'>{''.join(actions)}</div>" if actions else ""
    body = (
        f"<div class='pills'>{_type_html(e)}</div>"
        f"<p class='ui-why'>{e['line']}</p>"
        + ui.meta(
            [
                (
                    {LISTS_ID: "Lists", BINDER_ID: "Binder"}.get(str(e["deck_id"]), "Deck"),
                    f"<a href='{deck_href(e['deck_id'])}'>{_esc(e['deck_name'])}</a>",
                )
                if e.get("deck_id")
                else ("Deck", _esc(e["deck_name"])),
                ("By", _chip(e) if e["who"] else "<span class='muted'>Not recorded</span>"),
                ("When", time_html(e["ts"])),
            ]
        )
        + e["details"]
        + acts
        + extra_html
    )
    return ui.side_panel(
        _esc(f"{word}: {e['deck_name']}"),
        body,
        label=f"{word} details",
        close_href="/history" + query_string(query, open=""),
        back_text="History",
        page_title=f"{word}: {e['deck_name']}",
        merge_title=True,
    )


COLLECTION_ID = "collection"
COLLECTION_LABEL = "Your binder"
LISTS_ID = "lists"
BINDER_ID = "collection"
LISTS_LABEL = "Your Archidekt lists"


def deck_filter_groups(
    seen: dict[str, str],
    live: list[dict[str, Any]] | None,
    *,
    listed: set[str] | None,
    own: set[str],
) -> tuple[dict[str, str], dict[str, str]]:
    names = {str(d["id"]): str(d.get("name") or "") for d in live or []}
    current: dict[str, str] = {}
    gone: dict[str, str] = {}
    for did, recorded in seen.items():
        if did == "new":
            continue
        if did == COLLECTION_ID:
            current[did] = COLLECTION_LABEL
        elif did == LISTS_ID:
            current[did] = LISTS_LABEL
        elif did in names:
            current[did] = names[did] or recorded
        elif listed is not None and did not in listed and did in own:
            gone[did] = recorded
        else:
            current[did] = recorded
    return current, gone


def toolbar_html(query: dict[str, Any], decks: dict[str, str], *, gone: dict[str, str] | None = None) -> str:

    def by_name(group: dict[str, str]) -> list[tuple[str, str]]:
        return [
            (did, name or did) for did, name in sorted(group.items(), key=lambda kv: (kv[1] or kv[0]).lower())
        ]

    gone = gone or {}
    deck_items = [("", "All decks"), *by_name(decks)]
    if query["deck_id"] and query["deck_id"] not in decks and query["deck_id"] not in gone:
        deck_items.append((query["deck_id"], query["deck_id"]))
    deck_select = ui.filter_select("deck_id", "Deck", deck_items, query["deck_id"])
    if gone:
        opts = "".join(
            f"<option value='{_esc(v)}'{' selected' if v == query['deck_id'] else ''}>{_esc(t)}</option>"
            for v, t in by_name(gone)
        )
        deck_select = deck_select.replace(
            "</select>", f"<optgroup label='No longer on Archidekt'>{opts}</optgroup></select>", 1
        )
    return ui.toolbar(
        "/history",
        search_label="Search history",
        placeholder="Deck name|Deck",
        q=query["q"],
        filters=[
            deck_select,
            ui.filter_select("when", "When", list(WHENS), query["when"]),
            _group_select(query["group"]),
        ],
        keep={"type": query["type"] if query["type"] != "all" else "", "order": query["order"]},
    )


def _copy_ts(d: dict[str, Any]) -> int | None:
    raw = str(d.get("updated_at") or d.get("created_at") or "")[:19]
    for fmt in ("%Y-%m-%dT%H:%M:%S", "%Y-%m-%d"):
        try:
            return int(calendar.timegm(time.strptime(raw[: 19 if "T" in fmt else 10], fmt)))
        except ValueError:
            continue
    return None


def backup_copies_html(
    copies: list[dict[str, Any]] | None,
    *,
    folder: str,
    deck_id: str | None = None,
    names: dict[str, str] | None = None,
    now: float | None = None,
) -> str:
    head = "<h2 id='backups' class='ui-section hy-backups'>Backup copies on Archidekt</h2>"
    if copies is None:
        return (
            head + "<p class='muted'>Your Archidekt decks are still being read; reload the page to see "
            "the backup copies.</p>"
        )
    if not copies:
        return ""
    where = "this deck" if deck_id else "your decks"
    rows = [
        ui.table_open(
            "minmax(0,1fr) 7rem 12rem",
            "minmax(0,1fr) auto",
            "minmax(0,1fr) auto",
            cls="hy-copies stk",
            label="Backup copies",
        ),
        ui.table_header([ui.Column("Copy"), ui.Column("Made", "md-hide"), ui.Column("")]),
    ]
    for d in copies:
        did = _esc(str(d.get("id", "")))
        name = _esc(str(d.get("name", "")))
        url = f"https://archidekt.com/decks/{did}"
        of = ""
        if d.get("backup_of") and not deck_id:
            of_name = (names or {}).get(str(d["backup_of"])) or "this deck"
            of = f" · copy of <a href='/decks/{_esc(str(d['backup_of']))}'>{_esc(of_name)}</a>"
        ts = _copy_ts(d)
        when = ui.when(ts, now=now) if ts else ""
        rows.append(
            f"<div class='tr'><span class='title'><a class='t' href='{url}' target='_blank' "
            f"rel='noopener noreferrer'>{name}</a>"
            f"<span class='deck'>In &ldquo;{_esc(folder)}&rdquo;{of}</span>"
            f"<span class='sub'>{when}</span></span>"
            + ui.cell("Made", when, cls="md-hide")
            + f"<span class='act'><a class='btn btn-plain sm-hide' href='{url}' target='_blank' "
            f"rel='noopener noreferrer'>{icon('external')}Open on Archidekt</a>"
            f"<a class='sm-only chev' href='{url}' target='_blank' rel='noopener noreferrer' "
            f"aria-label='Open on Archidekt'>{icon('external')}</a></span></div>"
        )
    rows.append("</div>")
    return (
        head + f"<p class='ui-note'>Full copies of {where} as they were before a change, kept in the "
        f"&ldquo;{_esc(folder)}&rdquo; folder of your Archidekt account. They stay out of Home and My "
        "decks; Restore here uses the gateway's own snapshots.</p>" + "".join(rows)
    )


HISTORY_CSS_A = ""


def _trend_value(value: Any, unit: str) -> str:
    if not isinstance(value, (int, float)) or isinstance(value, bool):
        return "–"
    if unit == "$":
        return f"${value:,.2f}"
    if unit == "%":
        return f"{value:g}%"
    if unit == "turn":
        return f"turn {value:g}"
    return f"{round(value, 2):g}"


def _trend_change(change: float, unit: str) -> str:
    if not change:
        return "no change"
    size = abs(change)
    if unit == "$":
        amount = f"${size:,.2f}"
    elif unit == "%":
        amount = f"{size:g} percentage {'point' if size == 1 else 'points'}"
    elif unit == "turn":
        amount = f"{size:g} {'turn' if size == 1 else 'turns'}"
    else:
        amount = f"{round(size, 2):g}"
    return f"{'up' if change > 0 else 'down'} {amount}"


def _day(ts: Any) -> str:
    return ui.day_text(localday.day_of(int(ts or 0)))


def _trend_svg(values: list[Any], label: str, *, width: int = 120, height: int = 32) -> str:
    points = [(i, float(v)) for i, v in enumerate(values) if isinstance(v, (int, float))]
    lo, hi = min(v for _, v in points), max(v for _, v in points)
    span = (hi - lo) or 1.0
    step = (width - 8) / max(1, len(values) - 1)

    def xy(i: int, v: float) -> str:
        y = height / 2 if hi == lo else height - 4 - (v - lo) / span * (height - 8)
        return f"{4 + i * step:.1f},{y:.1f}"

    coords = " ".join(xy(i, v) for i, v in points)
    return (
        f"<svg class='tspark' viewBox='0 0 {width} {height}' preserveAspectRatio='none' role='img' "
        f"aria-label='{_esc(label)}'><polyline points='{coords}' vector-effect='non-scaling-stroke'/></svg>"
    )


def settings_text(settings: Any) -> str:
    if not isinstance(settings, dict):
        return "–"
    bits = []
    mode = {"commander": "Commander", "constructed": "60-card"}.get(str(settings.get("mode")))
    if mode:
        bits.append(mode)
    if settings.get("games") is not None:
        bits.append(plural(settings["games"], "game"))
    if settings.get("until_turn") is not None:
        bits.append(f"to turn {settings['until_turn']}")
    if settings.get("seed") is not None:
        bits.append(f"seed {settings['seed']}")
    engines = settings.get("engines") or []
    bits.append("Forge" if "forge" in engines else "without the rules engine")
    return " · ".join(bits)


def trend_html(trend: dict[str, Any] | None) -> str:
    if not trend or trend.get("reports", 0) < 2 or not trend.get("metrics"):
        return ""
    series = trend["series"]
    items = []
    for m in trend["metrics"]:
        unit = m["unit"]
        latest, first = _trend_value(m["latest"], unit), _trend_value(m["first"], unit)
        change = _trend_change(m["change"], unit)
        said = (
            f"{m['label']} over {m['reports']} reports: {first} on {_day(m['first_at'])}, "
            f"{latest} on {_day(m['latest_at'])}, {change}."
        )
        values = [p.get(m["key"]) for p in series]
        broke = ""
        if m.get("left_out"):
            since = next((i for i, p in enumerate(series) if p["report_id"] == m.get("since_report_id")), 0)
            values = [None] * since + values[since:]
            many = m["left_out"] != 1
            broke = (
                f"<p class='delta'>{m['left_out']} earlier report{'s' if many else ''} ran with other "
                f"settings (game or turns) and {'are' if many else 'is'} left out.</p>"
            )
        items.append(
            f"<li class='tmetric'><h3>{_esc(m['label'])}</h3>"
            f"{_trend_svg(values, said)}"
            f"<p class='now'><b>{_esc(latest)}</b> <span>latest, {time_html(m['latest_at'])}</span></p>"
            f"<p class='delta'>{_esc(change[:1].upper() + change[1:])} since {_esc(first)} on "
            f"{time_html(m['first_at'])}</p>{broke}</li>"
        )
    shown = trend["metrics"]
    turns = any(isinstance(p.get("until_turn"), int) for p in series)
    head = "".join(f"<th scope='col'>{_esc(m['label'])}</th>" for m in shown)
    head += "<th scope='col'>Turns played</th>" if turns else ""
    head += "<th scope='col'>Settings</th>"
    rows = []
    for p in series:
        cells = "".join(f"<td>{_esc(_trend_value(p.get(m['key']), m['unit']))}</td>" for m in shown)
        if turns:
            cells += f"<td>{_esc(p.get('until_turn') if p.get('until_turn') is not None else '–')}</td>"
        cells += f"<td class='settings'>{_esc(settings_text(p.get('settings')))}</td>"
        rows.append(
            f"<tr><th scope='row'><a href='/history/reports/{_esc(p['report_id'])}'>"
            f"{time_html(p['taken_at'])}</a></th>{cells}</tr>"
        )
    n = trend["reports"]
    changed = (
        "<p class='notice warn'>The run settings changed between these reports (see Settings in the "
        "numbers by report). A solo test number is only compared across reports run the same way.</p>"
        if trend.get("settings_changes")
        else ""
    )
    return (
        "<section class='card trend' aria-labelledby='trend-h'><h2 id='trend-h'>Report trends</h2>"
        f"<p class='muted'>How this deck's {n} most recent stored reports moved, oldest to newest, from "
        f"{time_html(trend['first_at'])} to {time_html(trend['latest_at'])}. The solo test numbers come "
        "from the reports that ran a solo test.</p>"
        + changed
        + f"<ul class='plain tmetrics'>{''.join(items)}</ul>"
        "<details class='tdata'><summary class='fold-btn'>The numbers by report</summary>"
        "<div class='tbl' role='region' aria-label='Report numbers, oldest first' tabindex='0'>"
        f"<table><caption class='sr-only'>Each report's numbers, oldest first</caption><thead><tr>"
        f"<th scope='col'>Report</th>{head}</tr></thead><tbody>{''.join(rows)}</tbody></table></div>"
        "</details></section>"
    )


HISTORY_CSS_C = ""


HISTORY_CSS = (
    """
.hy-table .title .deck a{font-weight:400}
.hy-table .ui-lbl + .ui-lbl{margin-left:.25rem}
.hy-table .title .deck{overflow-wrap:break-word;min-width:0}
.hy-table .title .sub{min-width:0}
@container (max-width:18.4em) or ((min-width:20.1em) and (max-width:26.2em) and (min-width:500px)){
  .hy-table .sub > .ui-when{flex:1 0 100%} }
@container (min-width:20.1em) and (max-width:599.98px){
  .hy-table .title .deck:not(:empty) + .sub{margin-right:-92px} }
.ui-tools.n3 .msel-btn .msel-txt{line-height:1.15}
.hy-copies .act .btn{align-items:center;gap:.35rem;margin:0}
.hy-copies .act .chev svg.i{width:max(20px,1.4286em);height:max(20px,1.4286em)}
.ui-table .group > *{min-width:0}
.wdg .big{display:flex;flex-wrap:wrap;align-items:baseline;column-gap:.35rem}
.wdg .big small{margin-left:0}
.ui-drawer pre.diff{max-height:16rem;overflow:auto}
.hy-empty p{margin:0}
.trend > p.muted{margin:.2rem 0 .75rem}
.tmetrics{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,13rem),1fr));gap:.75rem;margin:0}
.tmetric{border:1px solid var(--border);border-radius:var(--radius-panel);padding:.6rem .75rem;min-width:0}
.tmetric h3{margin-top:0}
.tspark{display:block;width:100%;height:36px;color:var(--orange-text)}
.tspark polyline{fill:none;stroke:currentColor;stroke-width:2;stroke-linejoin:round;stroke-linecap:round}
.tmetric p{margin:.3rem 0 0;font-size:.88rem;overflow-wrap:break-word}
.tmetric .now b{font-size:1.2rem;font-variant-numeric:tabular-nums}
.tmetric .now span,.tmetric .delta{color:var(--text-muted)}
.tdata{margin-top:.75rem}
.tdata .tbl{overflow-x:auto;max-width:100%;margin-top:.4rem}
.tdata table{border-collapse:collapse;font-size:.86rem;font-variant-numeric:tabular-nums}
.tdata th,.tdata td{padding:.3rem .5rem;border-bottom:1px solid var(--border-soft);text-align:right;
  vertical-align:top}
.tdata thead th{min-width:6rem}
.tdata th[scope=row],.tdata thead th:first-child{text-align:left;min-width:0;white-space:nowrap}
"""
    + HISTORY_CSS_A
    + HISTORY_CSS_C
)

__all__ = [
    "HISTORY_CSS",
    "PAGE",
    "backup_copies_html",
    "build_events",
    "deck_filter_groups",
    "details_panel",
    "events_html",
    "is_filtered",
    "query_string",
    "read_query",
    "toolbar_html",
    "trend_html",
    "when_since",
]
