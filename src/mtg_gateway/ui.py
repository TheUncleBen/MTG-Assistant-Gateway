"""The shared pieces of the dashboard and list pages, as HTML strings for the list and
dashboard pages: status labels, the app a row came from, list dates, notices, widgets, chips with
counts, the search toolbar, the table's header, paging and Load more, the selection bar, the side
panel, and the box (dialog) every pop-up shares (``box``, ``box_opener``; static/box.js).

The look is theme.UI_CSS and theme.BOX_CSS (in the shared site.css); the few behaviours (the dates
in the viewer's own time zone, a filter that applies when it changes, Esc closing the side panel)
are in static/feedback.js, which every page loads. Every argument named ``*_html`` (and every
action or cell given as markup) is trusted markup the caller built; every other text is escaped
here.
"""

from __future__ import annotations

import re
import time
from collections.abc import Callable, Iterable, Mapping, Sequence
from typing import NamedTuple
from urllib.parse import urlsplit

from . import theme
from .theme import (
    ASSISTANT_PAGES,
    SPINNER,
    binder_pages,
    card_size_control,
    esc,
    hub_switch,
    icon,
    natural_key,
)

# re-exported: the one card size switch (R-175) and the names' sort key, theme.card_size_control
# and theme.natural_key
__all__ = ["card_size_control", "natural_key"]


def row_value(value: str) -> str:
    """A list row's trailing value (C17 of the 0.7.48 round 2: one list row on every page): one line,
    ending in "…" only where the row has no room, its whole text in its title; a "·" between two
    parts ("alice · linked") stays with the part before it where the value wraps (a narrow phone,
    where the row stacks it under its label). Empty for no value."""
    if not value:
        return ""
    shown = esc(value).replace(" · ", "\u00a0· ")
    return f"<span class='val' title='{esc(value)}'>{shown}</span>"


# --- status labels: a word, a colour and an icon -------------------------------------------------


class Label(NamedTuple):
    word: str
    colour: str  # orange, green, red, grey or plain (theme.UI_CSS .ui-lbl.<colour>)
    icon: str  # a theme.ICONS name
    meaning: str  # the standard's one line (for docs and tests; pages give their own reason)


# One table for every page, the chat cards' words included. Proposal status, then risk, then the
# Activity pages' extra word ("Refused").
LABELS: dict[str, Label] = {
    "waiting": Label("Waiting", "orange", "clock", "Waiting for your press."),
    "needs_look": Label(
        "Needs a look",
        "red",
        "alert",
        "The deck changed and this change no longer does what was reviewed.",
    ),
    "held": Label("Held", "orange", "pause", "Can't be applied as it stands."),
    "updated": Label(
        "Updated",
        "plain",
        "refresh",
        "The deck changed since this was made, and the change still does exactly what you reviewed.",
    ),
    "applying": Label("Applying", "orange", "spinner", "Being sent now."),
    "applied": Label("Applied", "green", "check", "Done on Archidekt."),
    "rejected": Label("Rejected", "grey", "x", "You said no."),
    "withdrawn": Label("Withdrawn", "grey", "back", "The app took it back."),
    "replaced": Label("Replaced", "grey", "arrows", "A newer change took its place."),
    "expired": Label("Expired", "grey", "hourglass", "Not approved in time."),
    "failed": Label("Failed", "red", "alert", "Archidekt refused it, or something broke."),
    # risk
    "low": Label("Low", "green", "shield", "A small deck or binder change."),
    "high": Label("High", "orange", "triangle", "Bigger, or touches commanders or deck details."),
    "your_press": Label("Your press", "plain", "hand", "An account action. It always waits for you."),
    "delete": Label(
        "Delete", "red", "trash", "Deletes or takes out something for good. It always waits for you."
    ),
    # Activity pages only
    "refused": Label(
        "Refused", "red", "ban", "The gateway turned down a sign-in, an app's access or an approval."
    ),
}
# The codes the database and the board use for the same things.
ALIASES = {
    "pending": "waiting",
    "superseded": "replaced",
    "consent": "your_press",
    "destructive": "delete",
}
STATUS_KEYS = (
    "waiting",
    "needs_look",
    "held",
    "updated",
    "applying",
    "applied",
    "rejected",
    "withdrawn",
    "replaced",
    "expired",
    "failed",
)
RISK_KEYS = ("low", "high", "your_press", "delete")
# no blue: blue is for nothing that is not a link (issue rule IR-15, the owner's 0.7.46 and v39 notes)
COLOURS = ("orange", "green", "red", "grey", "plain")


def label(word: str, colour: str, icon_name: str, *, title: str = "", cls: str = "") -> str:
    """A status label for any status (a report's Running, a watch's Alert sent): the word, the
    colour (orange waiting or running, green done, red failed, grey closed, plain informational) and
    an icon. Use ``status_label`` / ``risk_label`` for the standard's own words."""
    if colour not in COLOURS:
        raise ValueError(f"unknown label colour {colour!r}")
    extra = f" {esc(cls)}" if cls else ""
    tip = f" title='{esc(title)}'" if title else ""
    # a run in progress draws the theme's one animated spinner, not a still icon
    mark = SPINNER if icon_name == "spinner" else icon(icon_name)
    return f"<span class='ui-lbl {colour}{extra}'{tip}>{mark}{esc(word)}</span>"


def label_for(key: str, *, title: str = "", cls: str = "", word: str = "") -> str:
    """The standard's label for ``key`` (a LABELS key or a database code in ALIASES). ``word``
    replaces the word only for counts in a widget ("Delete 1"); the colour and icon stay."""
    lb = LABELS[ALIASES.get(key, key)]
    return label(word or lb.word, lb.colour, lb.icon, title=title, cls=cls)


def status_label(status: str, *, title: str = "", cls: str = "") -> str:
    """A proposal's status label (Waiting, Needs a look, Held, Updated, Applying, Applied, Rejected,
    Withdrawn, Replaced, Expired, Failed). ``pending`` reads Waiting, ``superseded`` Replaced."""
    key = ALIASES.get(status, status)
    if key not in STATUS_KEYS:
        raise KeyError(status)
    return label_for(key, title=title, cls=cls)


NO_RISK = "Risk not judged"


def tag(text: str, *, icon_name: str = "", cls: str = "") -> str:
    """One tag (a deck's or a card's tag, a list's word on a row): the grey pill, one line. A tag
    longer than its row ends in "…", so its whole text is its title too (docs/UI-STANDARD.md)."""
    ic = icon(icon_name) if icon_name else ""
    extra = f" {esc(cls)}" if cls else ""
    return f"<span class='ui-tag{extra}' title='{esc(text)}'>{ic}{esc(text)}</span>"


def no_risk_label() -> str:
    """A closed proposal whose risk could not be judged: nothing shown (a bare dash read as a
    stray mark: polish C2), never High for want of evidence; a screen reader hears why."""
    return f"<span class='ui-none'><span class='sr-only'>{NO_RISK}</span></span>"


def risk_label(risk: str, *, title: str = "", cls: str = "") -> str:
    """A proposal's risk label (Low, High, Your press, Delete); the stored codes ``consent`` and
    ``destructive`` read Your press and Delete."""
    key = ALIASES.get(risk, risk)
    if key not in RISK_KEYS:
        raise KeyError(risk)
    return label_for(key, title=title, cls=cls)


# --- the app a row came from ------------------------------------------------------------------

UNNAMED_APP = "Unnamed app"
NO_APP = "No app"


def app_name(name: str | None) -> str:
    """An app's full name as member text ("Claude", "ChatGPT", "Codex"), or "Unnamed app" for an
    app that gave none. Never a client id, never initials."""
    name = (name or "").strip()
    return name or UNNAMED_APP


# The apps whose own mark is shown beside the name (the owner, 22 Oct): the official files in
# static/logos/, byte for byte (docs/THIRD-PARTY-NOTICES.md). The Claude spark has one colour; the
# OpenAI blossom comes as a black and a white file, the page's theme picking one (UI_CSS).
# The mark follows where the app verifiably comes from, never the name it gives itself (N-3,
# review 2026-10-22): its metadata document's own https address (a URL client id, which the
# gateway fetched from that host and whose document names that same address), or, for a
# registered app, sign-in addresses that all send the member back to that company's hosts.
BRAND_HOSTS = {
    "claude": ("claude.ai", "claude.com", "anthropic.com"),
    "openai": ("chatgpt.com", "openai.com"),
}
CLAUDE_LOGO = "/static/logos/claude.svg"
OPENAI_LOGO_LIGHT = "/static/logos/openai-black.svg"  # black on the light theme
OPENAI_LOGO_DARK = "/static/logos/openai-white.svg"  # white on the dark theme


def _no_client_info(_client_id: str) -> Mapping[str, object] | None:
    return None


# A registered app's stored record by client id (the app sets it to its database's lookup at
# start, use_client_info); none until then, so a chip shows the neutral icon.
_client_info = _no_client_info


def use_client_info(lookup: Callable[[str], Mapping[str, object] | None]) -> None:
    """Where ``client_brand`` reads a registered app's record (its redirect addresses)."""
    global _client_info
    _client_info = lookup


def _brand_of_url(url: object) -> str | None:
    """The company whose host an https address is on (the host itself or a subdomain), or None."""
    if not isinstance(url, str):
        return None
    try:
        parts = urlsplit(url)
        host = (parts.hostname or "").casefold()
    except ValueError:
        return None
    if parts.scheme != "https" or not host:
        return None
    for brand, hosts in BRAND_HOSTS.items():
        if any(host == h or host.endswith("." + h) for h in hosts):
            return brand
    return None


def client_brand(client_id: str | None, info: Mapping[str, object] | None = None) -> str | None:
    """ "claude", "openai" or None for an app, by where it verifiably comes from: a URL client id
    (a metadata document) by its own host; a registered app (``info``, else its stored record)
    when every address it signs members back to is on one company's hosts."""
    if not client_id:
        return None
    if client_id.startswith("https://"):
        return _brand_of_url(client_id)
    if info is None:
        try:
            info = _client_info(client_id)
        except Exception:  # a chip never breaks a page
            info = None
    uris = info.get("redirect_uris") if isinstance(info, Mapping) else None
    if not isinstance(uris, list) or not uris:
        return None
    brands = {_brand_of_url(u) for u in uris}
    return brands.pop() if len(brands) == 1 and None not in brands else None


_BRAND_NAMES = {"claude": "Claude’s", "openai": "OpenAI’s"}


def _host_of(url: object) -> str:
    try:
        return (urlsplit(url).hostname or "").casefold() if isinstance(url, str) else ""
    except ValueError:
        return ""


def client_brand_note(client_id: str | None) -> str:
    """Why an app's chip shows its logo or the neutral icon, for the admin's member panel: the
    hosts it sends members back to (never a path or a query), read as ``client_brand`` reads them."""
    if not client_id:
        return "No logo: no app is recorded."
    brand = client_brand(client_id)
    if client_id.startswith("https://"):
        where = _host_of(client_id) or "no host"
        return f"{_BRAND_NAMES.get(brand or '', 'No')} logo: its address is on {esc(where)}."
    try:
        info = _client_info(client_id)
    except Exception:  # a note never breaks a page
        info = None
    if not isinstance(info, Mapping):
        return "No logo: no registration is kept for it."
    uris = info.get("redirect_uris")
    hosts = (
        sorted({_host_of(u) or "an address that is not a web address" for u in uris or []})
        if isinstance(uris, list)
        else []
    )
    if not hosts:
        return "No logo: its registration names no address to send members back to."
    listed = " and ".join(hosts) if len(hosts) < 3 else ", ".join(hosts[:-1]) + " and " + hosts[-1]
    if brand:
        return f"{_BRAND_NAMES[brand]} logo: it sends members back only to {esc(listed)}."
    if any(not str(u).startswith("https://") for u in uris):
        return f"No logo: it sends members back to {esc(listed)}, and not every address is https."
    return f"No logo: it sends members back to {esc(listed)}, not only to one company’s addresses."


def app_logo(brand: str | None) -> str:
    """The logo markup for a verified app (``client_brand``): its own mark (``<img>`` with an empty
    alt, so the name beside it is read once), or the neutral "connected app" icon otherwise."""
    if brand == "claude":
        return f"<img class='logo' src='{CLAUDE_LOGO}' alt='' width='16' height='16'>"
    if brand == "openai":
        # both in one 16 px slot, which their larger pictures overhang (theme.py, .logo-box)
        return (
            "<span class='logo-box'>"
            f"<img class='logo on-light' src='{OPENAI_LOGO_LIGHT}' alt='' width='16' height='16'>"
            f"<img class='logo on-dark' src='{OPENAI_LOGO_DARK}' alt='' width='16' height='16'>"
            "</span>"
        )
    return icon("app")


def app_chip(name: str | None, *, unnamed: bool = False, client_id: str | None = None) -> str:
    """The app a row came from: its full name beside its logo (an app verified by ``client_id`` as
    Anthropic's or OpenAI's, ``client_brand``: the official marks, unmodified, only to tell the
    connected app apart) or the one neutral "connected app" icon for any other app or a row
    without its client id; never initials. A row with no app recorded shows a
    nothing (a screen reader hears "No app"), never a guessed app; where the row *is* an app that
    gave no name (the Users page's connected apps), ``unnamed=True`` reads "Unnamed app" instead."""
    name = (name or "").strip()
    if not name and not unnamed:
        return f"<span class='ui-app none'><span class='sr-only'>{NO_APP}</span></span>"
    cls = "ui-app" if name else "ui-app unnamed"
    logo = app_logo(client_brand(client_id))
    return f"<span class='{cls}'>{logo}<span class='nm'>{esc(app_name(name))}</span></span>"


# --- list dates ---------------------------------------------------------------------------------

_MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")
RELATIVE_DAYS = 7  # relative up to and including 7 days, then the date


def _gm(ts: int | float | None) -> time.struct_time | None:
    if not ts:
        return None
    try:
        return time.gmtime(int(ts))
    except (TypeError, ValueError, OverflowError, OSError):
        return None


def when_text(ts: int | float | None, *, now: float | None = None) -> str:
    """The one list date format, as plain text in UTC (the page rewrites it in the viewer's time zone):
    "just now", "40 min ago", "2 h ago", "1 day ago" to "7 days ago", then "Oct 12", with the year
    only when it isn't this year ("Oct 12, 2025"). static/feedback.js (MtgText.rel) is its twin."""
    t = _gm(ts)
    if t is None:
        return ""
    now = time.time() if now is None else now
    age = int(now) - int(ts)  # type: ignore[arg-type]
    if age < 60:
        return "just now"
    if age < 3600:
        return f"{age // 60} min ago"
    if age < 86400:
        return f"{age // 3600} h ago"
    if age <= RELATIVE_DAYS * 86400:
        days = age // 86400
        return f"{days} day{'' if days == 1 else 's'} ago"
    short = f"{_MONTHS[t.tm_mon - 1]} {t.tm_mday}"
    return short if t.tm_year == time.gmtime(int(now)).tm_year else f"{short}, {t.tm_year}"


def full_text(ts: int | float | None) -> str:
    """The full date and time in UTC ("Oct 12, 2026, 14:10 UTC"): the tooltip before the page's
    script rewrites it in the viewer's own time zone."""
    t = _gm(ts)
    if t is None:
        return ""
    return f"{_MONTHS[t.tm_mon - 1]} {t.tm_mday}, {t.tm_year}, {t.tm_hour:02d}:{t.tm_min:02d} UTC"


def when(ts: int | float | None, *, now: float | None = None, cls: str = "") -> str:
    """A list date for a list or widget: ``<time data-fmt=rel>`` with the relative text (or the date
    after 7 days) and the full date and time as its tooltip. Without scripts both read in UTC;
    static/feedback.js rewrites them in the viewer's time zone and keeps the relative text current."""
    t = _gm(ts)
    if t is None:
        return ""
    iso = time.strftime("%Y-%m-%dT%H:%M:%SZ", t)
    extra = f" {esc(cls)}" if cls else ""
    return (
        f"<time class='ui-when{extra}' datetime='{iso}' data-fmt='rel' title='{full_text(ts)}'>"
        f"{when_text(ts, now=now)}</time>"
    )


# --- notices --------------------------------------------------------------------------------------

NOTICE_KINDS = ("info", "ok", "warn", "error")


def notice(
    text: str, kind: str = "info", *, html: bool = False, role: str = "", cls: str = "", id: str = ""
) -> str:
    """One notice strip (F8): a tinted strip with a coloured left edge and no border of its own.
    ``kind``: info (neutral grey), ok (green), warn (orange) or error (red). ``html=True`` takes ``text`` as
    markup the caller built. ``role``: "status" for a result the page announces, "alert" for an
    error that needs attention; empty for a strip that is simply part of the page. ``id`` names the
    strip for an ``aria-describedby``."""
    if kind not in NOTICE_KINDS:
        raise ValueError(f"unknown notice kind {kind!r}")
    classes = " ".join(c for c in ("notice", kind if kind != "info" else "", cls) if c)
    i = f" id='{esc(id)}'" if id else ""
    r = f" role='{esc(role)}'" if role else ""
    return f"<div class='{classes}'{i}{r}>{text if html else esc(text)}</div>"


def empty(title: str, text: str, action: str | None = None) -> str:
    """The empty state (docs/UI-STANDARD.md): what a list, a table or a result shows when it holds
    nothing. A panel of its own with one bold line saying what is missing, one muted line saying
    what to do about it, and at most one standard button (``action``: ``button_link`` or
    ``box_opener`` markup). It stands in for the whole table: no column header is drawn over
    nothing. Never put it inside another panel."""
    go = f"<p class='go'>{action}</p>" if action else ""
    return f"<div class='ui-empty panel'><p class='t'>{esc(title)}</p><p class='d'>{esc(text)}</p>{go}</div>"


# --- page head, widgets, chips, toolbar --------------------------------------------------------


def page_head(
    title: str, sub: str = "", *, actions_html: str = "", count_html: str = "", cls: str = ""
) -> str:
    """The title with one line saying what the page holds (the purpose line), and the page's
    actions at the title's end (``actions_html``: buttons or button_links, the one orange button
    among them). ``count_html``: a count after the title, in it (a list's "12 cards"); ``cls``:
    the page's own classes on the head. Render with heading=False."""
    line = f"<p class='ui-sub'>{esc(sub)}</p>" if sub else ""
    names = ["ui-head"] + (["phead"] if actions_html else [])
    names += [c for c in cls.split() if c not in names]
    # the count keeps to the title's last word where the two fit one line, never alone on a line of
    # its own (the owner's pass-4 answer Q5): joined in the page by static/topbar.js, which measures
    # the line (a no-break space here broke the count inside, "1/0", where "collection 10" was wider
    # than a 320 px phone's line at doubled text: loop pass 4, CI's site check)
    h1 = f"<h1>{esc(title)}" + (f" <span class='cn'>{count_html}</span>" if count_html else "") + "</h1>"
    if not actions_html:
        return f"<div class='{' '.join(names)}'>{h1}</div>{line}"
    # with actions the purpose line is in the head, right under the title: a phone shows it before
    # the actions, a wider screen under the title and the actions beside it (theme .ui-head > .ui-sub)
    acts = f"<span class='acts'>{actions_html}</span>"
    return f"<div class='{' '.join(names)}'>{h1}{line}{acts}</div>"


def assistant_head(current: str, title: str, sub: str = "", *, sub_html: str = "") -> str:
    """The head of the Assistant place's pages (Proposals, History, Reports): the place's title,
    Assistant (every page opens with its one visible title, C15; the switch names the part, so the
    title never repeats it), the switch in the middle under it, then the purpose line (``sub`` as
    text, or ``sub_html`` already escaped). ``current``: the page's path, marked in the switch;
    ``title`` is the browser tab's name for the page and is not drawn here."""
    sub_html = sub_html or esc(sub)
    line = f"<p class='ui-sub'>{sub_html}</p>" if sub_html else ""
    switch = hub_switch("Assistant", [(href, text, href) for href, text, _ic in ASSISTANT_PAGES], current)
    return f"<div class='ui-head'><h1>Assistant</h1></div><div class='hubbar'>{switch}</div>{line}"


def binder_head(
    current: str,
    title: str,
    sub: str = "",
    *,
    actions_html: str = "",
    badges: Mapping[str, int] | None = None,
) -> str:
    """The head of the Binder place's pages (Cards, Lists, Watchlist). With watchlists on (One
    Binder, 0.7.47) they open from the Binder page: "‹ Binder" back, then the page's heading and
    actions. Off, there is no Binder page, so the head is their switch (decision C8 and mockup
    screen 8), which names the page, so the page's heading is for screen readers
    only, the page's actions at the row's end (the one orange button among them), then the purpose
    line. ``current``: the page's path (theme.BINDER_PAGES). ``badges``: a count on a switch part
    (Cards 18, Watchlist 3), by path, when the page knows it cheaply."""
    line = f"<p class='ui-sub'>{esc(sub)}</p>" if sub else ""
    acts = f"<span class='acts'>{actions_html}</span>" if actions_html else ""
    counts = badges or {}
    links = "".join(
        f"<a href='{esc(href)}'{' aria-current=page' if href == current else ''}>{esc(text)}"
        + (
            f"<span class='cn'>{counts[href]:,}</span><span class='sr-only'>, {counts[href]:,}</span>"
            if counts.get(href)
            else ""
        )
        + "</a>"
        for href, text, _ic in binder_pages()
    )
    if theme.WATCHLISTS:
        # One Binder (0.7.47): these pages open from the Binder page, so the head is the way back,
        # then the page's own name (the Binder's word for it) with its count
        name = title.removeprefix("Binder: ")
        name = {"Cards": "Archidekt collection", "Lists": "Archidekt lists"}.get(name, name)
        n = counts.get(current)
        # with the name's last word where both fit one line (as ui.page_head: measured in the page)
        cn = f" <span class='cn'>{n:,}</span>" if n else ""
        if not acts:
            return (
                f"{back_link('Binder', '/binder')}"
                f"<div class='ui-head phead bnhead'><h1>{esc(name)}{cn}</h1></div>{line}"
            )
        # the purpose line right under the title, before the actions (as ui.page_head)
        return (
            f"{back_link('Binder', '/binder')}"
            f"<div class='ui-head phead bnhead'><h1>{esc(name)}{cn}</h1>{line}{acts}</div>"
        )
    switch = f"<nav class='hubseg' aria-label='Binder: {esc(title.removeprefix('Binder: '))}'>{links}</nav>"
    # the place's title with the page's actions at its end, the switch under it (C15)
    return f"<div class='ui-head phead'><h1>Binder</h1>{acts}</div><div class='hubbar'>{switch}</div>{line}"


def list_head(title: str, total: int | None = None, note: str = "", *, note_html: str = "") -> str:
    """The full list's heading with its total count, and an optional note beside it (``note`` as
    text, or ``note_html`` already escaped: the order with its switch, as a capsule)."""
    # the count never parts from the heading's last word (loop pass 4, A23: "Everything counted"
    # over a lone "1" at 200% text)
    count = f"&nbsp;<span class='ui-sub'>{total:,}</span>" if total is not None else ""
    note_html = note_html or esc(note)
    side = f"<span class='ui-sub'>{note_html}</span>" if note_html else ""
    return f"<div class='list-head'><h2>{esc(title)}{count}</h2>{side}</div>"


def order_note(current: str, other: str, href: str) -> str:
    """The list's order beside its heading, with the switch to the other order as a capsule:
    "Newest first · Show oldest first", as facts (``facts``: never a dot left at a line's end)."""
    return facts([esc(current), cap_link(f"Show {other.lower()}", href)], html=True)


BUTTON_KINDS = {
    "plain": "btn-plain",
    "primary": "btn-primary",
    "danger": "btn-outline-danger",  # a red outline: the step before a box's final solid-red button
    "danger-solid": "btn-danger",  # solid red: only the final button inside a delete or remove box
}


def button_link(text: str, href: str, *, kind: str = "plain", cls: str = "", icon_name: str = "") -> str:
    """A link drawn as a button: ``plain`` (bordered, no fill), ``primary`` (the one orange main
    button) or ``danger`` (a red outline)."""
    extra = f" {esc(cls)}" if cls else ""
    ic = icon(icon_name) if icon_name else ""
    return f"<a class='btn {BUTTON_KINDS[kind]}{extra}' href='{esc(href)}'>{ic}{esc(text)}</a>"


def widget(
    title: str,
    icon_name: str,
    big: int | str,
    *,
    unit: str = "",
    detail: str = "",
    detail_html: str = "",
    actions: Sequence[str] = (),
    tone: str = "",
    wide_sm: bool = False,
    big_html: str = "",
) -> str:
    """One dashboard widget: a label with an icon, one big number (``unit`` small beside it), one detail
    line and at most two quick starts (``actions``: button or link markup, see button_link).
    ``tone``: ``accent`` (orange top edge, something waits) or ``alert`` (red, a problem).
    ``wide_sm`` gives it a whole row where widgets go two a row (phones, the open Fold)."""
    if len(actions) > 2:
        raise ValueError("a widget has at most two quick starts")
    if tone not in ("", "accent", "alert"):
        raise ValueError(f"unknown widget tone {tone!r}")
    cls = " ".join(c for c in ("wdg", tone, "wide-sm" if wide_sm else "") if c)
    number = big_html or (
        f"{esc(f'{big:,}' if isinstance(big, int) else big)}"
        + (f"<small>{esc(unit)}</small>" if unit else "")
    )
    det = detail_html or esc(detail)
    go = f"<span class='go'>{''.join(actions)}</span>" if actions else ""
    return (
        f"<div class='{cls}'><span class='lab'>{icon(icon_name)}"
        f"<span class='t'>{esc(_glue_count(title))}</span></span>"
        f"<span class='big'>{number}</span>"
        + (f"<span class='det'>{det}</span>" if det else "")
        + f"{go}</div>"
    )


def facts(parts: Iterable[str], *, html: bool = False) -> str:
    """A widget's detail line of facts set apart by dots ("From 1 member · Website 1 · Other 2"), for
    ``widget``'s ``detail_html``: one span per fact, so a fact is kept whole where it fits and the
    dot drawn before it (theme .ui-dots.balanced) goes with it to the next line. As running text,
    the dot stayed behind at the end of a line when the tile was narrow (re-check S5). Empty
    facts are left out; no facts give "". ``html``: the facts are markup already."""
    kept = [p for p in parts if p]
    if not kept:
        return ""
    inner = "".join(f"<span>{p if html else esc(p)}</span>" for p in kept)
    # the line starts a gap early (the dot's strip, clipped): its frame (.ui-dots-w) holds it
    # inside the box, so it never reaches past a window's edge where the box has no padding
    return f"<span class='ui-dots-w'><span class='tx ui-dots balanced'>{inner}</span></span>"


def dotted(text: str) -> str:
    """Plain text whose facts are set apart by " · " ("10 entries · 2 added this week"), as
    ``facts``: the dot goes with the fact after it to the next line, never left at the end of a
    line or the start of one (confirmation P-15). Text with no dot is only escaped."""
    parts = text.split(" · ")
    return facts(parts) if len(parts) > 1 else esc(text)


def counted(n: int, limit: int | str) -> str:
    """A count against its limit ("7 / 150"), kept on one line so the "/" never ends or starts
    one (confirmation P-15); counters that scripts update write the same spaces."""
    return f"{n}\u00a0/\u00a0{limit}"


def _glue_count(text: str) -> str:
    """A number and the word it counts share a line ("30 days", "7 days"): never "PROPOSALS, 30 /
    DAYS" (the owner's pass-4 answer Q4: a number glued to its unit; settled item 46)."""
    return re.sub(r"(\d) (?=\w)", "\\1\u00a0", text)


def widgets(items: Iterable[str], *, label: str = "At a glance", line: str = "") -> str:
    """The row of 3 to 6 widgets (two a row on the open Fold). On a phone the row is folded
    behind one line (``line``, or the label) so the list comes first on the screen (re-audit
    N11); the fold is a tick box and its label, which works without scripts, and the widgets
    show whole from 600 px, where the tick box and its label are hidden (theme.py)."""
    fid = "glance-" + "".join(c if c.isalnum() else "-" for c in label.casefold())
    return (
        f"<input type='checkbox' class='glance-tgl' id='{fid}'>"
        f"<label class='glance-lbl' for='{fid}'>{icon('stats')}<span>{dotted(line or label)}</span>"
        f"{icon('chev')}</label>"
        f"<section class='ui-widgets' aria-label='{esc(label)}'>{''.join(items)}</section>"
    )


class Chip(NamedTuple):
    text: str
    count: int | None
    href: str
    current: bool = False


def chips(items: Iterable[Chip], *, label: str = "Show") -> str:
    """Quick-filter chips with counts ("Waiting 8", "All 51"); the current one is marked."""
    out = []
    for c in items:
        n = f" <span class='n'>{c.count:,}</span>" if c.count is not None else ""
        cur = " aria-current='true'" if c.current else ""
        out.append(f"<a class='ui-chip' href='{esc(c.href)}'{cur}>{esc(c.text)}{n}</a>")
    return f"<nav class='ui-chips' aria-label='{esc(label)}'>{''.join(out)}</nav>"


def filter_select(name: str, label: str, options: Sequence[tuple[str, str]], selected: str = "") -> str:
    """One filter drop-down for the toolbar: ``options`` are (value, text); the first is "any"."""
    opts = "".join(
        f"<option value='{esc(v)}'{' selected' if v == selected else ''}>{esc(t)}</option>"
        for v, t in options
    )
    return f"<span class='f'><select name='{esc(name)}' aria-label='{esc(label)}'>{opts}</select></span>"


def search_field(
    name: str,
    *,
    label: str = "",
    value: str = "",
    placeholder: str = "",
    input_id: str = "",
    submit_label: str = "",
    attrs: str = "",
    cls: str = "",
) -> str:
    """The one search field (docs/UI-STANDARD.md): a search box with the magnifier inside it at
    its left. ``label`` names it for screen readers (not shown); leave it out where a visible
    ``<label for=input_id>`` does. ``submit_label``: the field's form submits (a search page), so
    the magnifier is that form's submit button, named this ("Search decks"); without it the
    magnifier is plain (a list's filter: it filters as you type, and Enter submits its form).
    ``placeholder`` as ``hint_attrs`` takes it; ``attrs``: more attributes for the box (with their
    leading space); ``cls``: more classes for the field."""
    classes = f"ui-search {esc(cls)}" if cls else "ui-search"
    box_id = f" id='{esc(input_id)}'" if input_id else ""
    box = (
        f"<input{box_id} type='search' name='{esc(name)}' value='{esc(value)}'"
        f"{hint_attrs(placeholder)}{attrs}>"
    )
    if submit_label:
        # the box first, so the keyboard reaches it before its button; the button is drawn over
        # the field's left end
        named = (
            f"<label class='sr-only' for='{esc(input_id)}'>{esc(label)}</label>" if label and input_id else ""
        )
        go = (
            f"<button type='submit' class='go' aria-label='{esc(submit_label)}' "
            f"title='{esc(submit_label)}'>{icon('search')}</button>"
        )
        return f"{named}<span class='{classes}'>{box}{go}</span>"
    if not label:
        return f"<span class='{classes}'>{icon('search')}{box}</span>"
    return f"<label class='{classes}'><span class='sr-only'>{esc(label)}</span>{icon('search')}{box}</label>"


def toolbar(
    action: str,
    *,
    search_label: str,
    placeholder: str = "",
    q: str = "",
    name: str = "q",
    filters: Sequence[str] = (),
    keep: Mapping[str, str] | None = None,
) -> str:
    """The list's search box and filters, as a GET form to ``action``. ``filters`` are
    filter_select markup; ``keep`` are other query values to carry (the current chip). A filter
    applies as soon as it changes (static/feedback.js); without scripts a Search button shows."""
    hidden = "".join(
        f"<input type='hidden' name='{esc(k)}' value='{esc(v)}'>" for k, v in (keep or {}).items() if v
    )
    # .nN says how many filters there are: three share one row on a phone, as two do (audit D31),
    # and the row the search takes follows the toolbar's width and that count (theme.py, polish R5)
    cls = f"ui-tools n{len(filters)}" if len(filters) >= 2 else "ui-tools"
    return (
        f"<form class='{cls}' role='search' method='get' action='{esc(action)}'>{hidden}"
        f"{search_field(name, label=search_label, value=q, placeholder=placeholder, cls='search')}"
        f"{''.join(filters)}"
        "<noscript><button type='submit' class='btn-plain'>Search</button></noscript></form>"
    )


# --- the table ---------------------------------------------------------------------------------


class Column(NamedTuple):
    text: str  # the header's words ("" for the tick box or action column)
    cls: str = ""  # md-hide (folds at 600-899 px), sm-hide (gone below 600 px)
    html: str = ""  # header markup instead of text (a check-all box, a sort button)


def table_open(cols: str, cols_md: str, cols_sm: str, *, cls: str = "", label: str = "") -> str:
    """The table's opening tag with its three grid layouts: ``cols`` from 900 px, ``cols_md`` at
    600-899 px (and beside an open side panel), ``cols_sm`` below 600 px. Close it with ``</div>``.
    Cells marked md-hide fold into the row's .sub line; sm-hide ones leave below 600 px."""
    extra = f" {esc(cls)}" if cls else ""
    aria = f" role='region' aria-label='{esc(label)}'" if label else ""
    style = f"--cols:{cols};--cols-md:{cols_md};--cols-sm:{cols_sm}"
    return f"<div class='ui-table{extra}'{aria} style='{esc(style)}'>"


def table_header(columns: Sequence[Column]) -> str:
    """The header row (hidden below 600 px), one cell per column, in the list's column order."""
    cells = []
    for c in columns:
        attr = f" class='{esc(c.cls)}'" if c.cls else ""
        cells.append(f"<span{attr}>{c.html or esc(c.text)}</span>")
    return f"<div class='tr th'>{''.join(cells)}</div>"


def check_cell(name: str, value: str, label: str, *, checked: bool = False, form: str = "") -> str:
    """A row's tick box: the whole 44 px cell is the target; ``label`` is read out for it."""
    f = f" form='{esc(form)}'" if form else ""
    on = " checked" if checked else ""
    return (
        f"<label class='chk'><input type='checkbox' name='{esc(name)}' value='{esc(value)}'"
        f" aria-label='{esc(label)}'{f}{on}></label>"
    )


def group_row(title_html: str, meta_html: str = "", *, check_html: str = "", action_html: str = "") -> str:
    """A group's row in the table (a deck's waiting changes): a tick box cell, the title, a meta
    line. With ``action_html`` (a row list, ``.ui-rows``): the meta line sits under the title and
    the action (Open deck, a standard button: ui.button_link) ends the row."""
    chk = check_html or "<span></span>"
    if action_html:
        small = f"<small>{meta_html}</small>" if meta_html else ""
        return (
            f"<div class='tr group'>{chk}<span class='m'>{title_html}{small}</span>"
            f"<span class='act'>{action_html}</span></div>"
        )
    meta = f"<span class='meta'>{meta_html}</span>" if meta_html else ""
    return f"<div class='tr group'>{chk}<span>{title_html}</span>{meta}</div>"


def row_menu(href: str, name: str) -> str:
    """A row's ⋮ (the menu static/menus.js opens; a right-click or a hold on the row opens it
    too): a 44 px button at the row's end, beside its main action. Without scripts it is a link to
    ``href``, the row's own page, where the same actions are."""
    return (
        f"<a class='kebab' href='{esc(href)}' aria-label='Menu for {esc(name)}' aria-haspopup='menu' "
        f"title='Menu'>{icon('more')}</a>"
    )


def row_open(href: str, word: str, *, cls: str = "", attrs: str = "", label: str = "") -> str:
    """A row list's main action (Review, Details, Open): the word in a standard button from 600 px; on a
    phone a 44 px chevron, so the title keeps its line at any text size (the word stays for
    screen readers). ``label``: the action's name where the word alone does not say enough
    ("Details of Sol Ring"); ``cls`` and ``attrs``: a page's hook for the button and its own
    attributes (a row that opens in place: aria-expanded, aria-controls)."""
    extra = f" {esc(cls)}" if cls else ""
    more = f" {attrs}" if attrs else ""
    return (
        f"<a class='btn{extra}' href='{esc(href)}' aria-label='{esc(label or word)}'{more}>"
        f"<span class='sm-hide'>{esc(word)}</span>"
        "<span class='sm-only chev' aria-hidden='true'>›</span></a>"
    )


def row_actions(main_html: str, menu_html: str, *, hidden_html: str = "") -> str:
    """A row list's action cell: the one main action (row_open), then the ⋮
    (row_menu). ``hidden_html``: forms the menu submits (a snapshot's Restore) that the row no
    longer shows; the row's page has them in view."""
    hid = f"<span class='acts' hidden>{hidden_html}</span>" if hidden_html else ""
    return f"<span class='act'>{hid}{main_html}{menu_html}</span>"


def day_row(text: str) -> str:
    """A quiet day heading between rows ("Today", "Oct 12", "October 2026 · 3"): its facts in a
    row of their own (.ui-dots), the dots in the gaps, from the row's own edge."""
    parts = [p for p in text.split(" · ") if p]
    if len(parts) < 2:
        return f"<div class='tr daygroup'>{esc(text)}</div>"
    inner = "".join(f"<span>{esc(p)}</span>" for p in parts)
    return f"<div class='tr daygroup'><span class='ui-dots'>{inner}</span></div>"


def cap_link(text: str, href: str, *, icon_name: str = "", attrs: str = "") -> str:
    """A small action or way to go in a row (Why, Group by deck, a crumb): the theme's grey capsule,
    36 px inside a 44 px tap area. Never inside a sentence: there it is ``text_link`` (owner's
    pass-4 answer Q6)."""
    ic = icon(icon_name) if icon_name else ""
    extra = f" {attrs}" if attrs else ""
    return f"<a class='ui-cap' href='{esc(href)}'{extra}>{ic}{esc(text)}</a>"


def text_link(text: str, href: str, *, attrs: str = "") -> str:
    """A link inside a sentence: plain underlined text in the link colour (owner's pass-4 answer
    Q6; WCAG 2.5.8 exempts a link in a sentence from the target size, the underline meets 1.4.1).
    Where it is a card's main action it is a button below the sentence instead (``button_link``)."""
    extra = f" {attrs}" if attrs else ""
    return f"<a class='tlink' href='{esc(href)}'{extra}>{esc(text)}</a>"


def open_link(href: str, text: str) -> str:
    """The row's open action: the word in a standard button from 600 px, a 44 px chevron on phones."""
    return (
        f"<a class='act btn' href='{esc(href)}' aria-label='{esc(text)}'>"
        f"<span class='sm-hide'>{esc(text)}</span><span class='sm-only chev' aria-hidden='true'>›</span></a>"
    )


# --- paging, the selection bar, the side panel ------------------------------------------------

PER_PAGE = 25
NEWER = "\u2190 Newer"
OLDER = "Older \u2192"


def pager(
    offset: int,
    total: int,
    *,
    newer_href: str | None,
    older_href: str | None,
    per_page: int = PER_PAGE,
    note: str = "",
) -> str:
    """Paging under a list: "1–25 of 51", "← Newer" and "Older →", the end that has nothing more
    disabled. ``note`` says anything that caps the list ("past proposals are kept 30 days"), so
    nothing is capped silently. Empty when the list is."""
    if total <= 0:
        return ""
    if newer_href is None and older_href is None and offset <= 0:
        # one page: the list's heading already counts it, and two dead buttons under a short list
        # read as broken ("1–1 of 1 ← Newer Older →": the 0.7.47 UI sweep); a cap note still shows
        return f"<p class='ui-pager-note muted small'>{esc(note)}</p>" if note else ""
    start = max(0, offset) + 1
    end = min(total, max(0, offset) + per_page)
    info = f"{start:,}–{end:,} of {total:,}" + (f" · {esc(note)}" if note else "")

    def btn(text: str, href: str | None, rel: str) -> str:
        if href is None:
            return f"<button class='btn-plain' type='button' disabled>{text}</button>"
        return f"<a class='btn btn-plain' href='{esc(href)}' rel='{rel}'>{text}</a>"

    return (
        f"<nav class='ui-pager' aria-label='Pages'><span class='info'>{info}</span><span class='btns'>"
        f"{btn(NEWER, newer_href, 'prev')}{btn(OLDER, older_href, 'next')}</span></nav>"
    )


def hint_attrs(hint: str) -> str:
    """A text box's ``placeholder`` attribute (with its leading space; "" for no hint). ``hint`` may
    list shorter hints after the full one, separated by "|" ("Set name or code|Set or code|Set"):
    static/topbar.js shows the longest that fits the box at its size, so a hint is never cut at
    large text on a phone (confirmation P-5, P-19)."""
    if not hint:
        return ""
    full, *shorter = hint.split("|")
    return f" placeholder='{esc(full)}'" + (f" data-ph='{esc('|'.join(shorter))}'" if shorter else "")


def whole_tokens(text: str, marks: str = "_@./") -> str:
    """``text`` escaped, each of its words that holds one of ``marks`` in a box of its own (.brk,
    theme) with a break chance after each mark inside it: the word moves to the next line whole
    where it fits there, and breaks at its marks only where it is longer than its whole line
    (loop pass 5, P4; UI-STANDARD Text: "A word breaks inside itself only when it is longer than its
    whole line"). A break chance alone was taken wherever the word ran past the line's end, so
    "MTG_WATCHLISTS_ENABLED" broke after "MTG_" though it fit the next line."""
    out = []
    for part in re.split(r"(\s+)", text):
        if not part or part.isspace() or not any(m in part for m in marks):
            out.append(esc(part))
            continue
        w = esc(part)
        for mark in marks:
            w = w.replace(esc(mark), esc(mark) + "<wbr>")
        # a mark that ends the word needs no break after it
        w = w.removesuffix("<wbr>")
        out.append(f"<span class='brk'>{w}</span>")
    return "".join(out)


def breakable(text: str) -> str:
    """``text`` escaped, each word with a "_", "@", "." or "/" kept whole where it fits its line and
    broken after those marks only where it does not (a variable's name, an e-mail address, a file's
    path: confirmation P-14, loop pass 5, P4): :func:`whole_tokens`."""
    return whole_tokens(text)


def all_shown(n: int, one: str, many: str = "") -> str:
    """The line under a list loaded whole: "All 12 entries shown.", and "1 entry shown." for one
    (never "All 1", confirmation P-6). ``many`` defaults to ``one`` with an "s"; with no ``one``,
    "All 12 shown." and "1 shown."."""
    if not one:
        return "1 shown." if n == 1 else f"All {n:,} shown."
    if n == 1:
        return f"1 {one} shown."
    return f"All {n:,} {many or one + 's'} shown."


def load_more(
    href: str,
    *,
    text: str = "Load more",
    shown: int | None = None,
    total: int | None = None,
    done: str = "",
    into: str = "",
) -> str:
    """ "Load more" under a list that grows in place (the standard's Load more button; the owner: a button,
    never endless scrolling). ``href`` is the next page's address (the link works without scripts;
    a page's script may fetch it and append the rows). ``shown`` of ``total`` gives the line under
    it ("25 of 112"); ``done`` is the line shown instead when there is no more ("That is every
    card."). ``into``: the selector of the table whose rows the next page adds to, for the shared
    static/loadmore.js (a page with its own script leaves it out). The script comes with every
    button: it keeps the pages added on the history entry and says when one could not be read
    (MtgLoadMore), for the page's own script too."""
    if done:
        return f"<div class='loadmore'><p class='muted'>{esc(done)}</p></div>"
    line = ""
    if shown is not None and total is not None:
        line = f"<p class='muted'>{shown:,} of {total:,}</p>"
    target = f" data-into='{esc(into)}'" if into else ""
    script = "<script src='/static/loadmore.js' defer></script>"
    return (
        f"<div class='loadmore'><a class='btn btn-plain' href='{esc(href)}' rel='next' "
        f"data-load-more{target}>{esc(text)}</a>{line}</div>{script}"
    )


def selection_bar(
    count_text: str,
    actions: Sequence[str],
    *,
    label: str,
    hidden: bool = False,
    cancel_cls: str = "",
    more: Sequence[str] = (),
    end: Sequence[str] = (),
) -> str:
    """The sticky action bar while a list has a selection: the count ("2 checked on 1 deck"), then
    the actions (plain, then the red-outline one, then the one orange main button).

    The slim form (final audit F01: one row on a phone): ``cancel_cls`` draws a × Cancel button
    with that class at the left, ``more`` (menu items, see ``menu_opener``) goes into a ⋯ menu
    after the actions, and ``end`` follows the menu (the one red action)."""
    h = " hidden" if hidden else ""
    slim = " slim" if (cancel_cls or more or end) else ""
    count = esc(count_text)
    if slim and count_text.endswith(" selected"):
        # "12 selected": the word folds away on a narrow bar (the scripts update .n)
        count = f"<span class='n'>{esc(count_text[:-9])}</span> <span class='lbl'>selected</span>"
    cancel = (
        f"<button type='button' class='btn icon-only bar-x {esc(cancel_cls)}' aria-label='Cancel' "
        f"title='Cancel'>{icon('x')}</button>"
        if cancel_cls
        else ""
    )
    menu = (
        "<details class='dd bar-more'><summary class='btn icon-only' aria-label='More actions' "
        f"title='More actions' aria-haspopup='menu'>{icon('more')}</summary>"
        f"<div class='menu'>{''.join(more)}</div></details>"
        if more
        else ""
    )
    return (
        f"<div class='ui-bar{slim}' role='group' aria-label='{esc(label)}'{h}>{cancel}"
        f"<span class='count' aria-live='polite'>{count}</span>{''.join(actions)}{menu}"
        f"{''.join(end)}</div>"
    )


def menu_opener(text: str, href: str, box_id: str, *, icon_name: str = "") -> str:
    """A menu item (for a ``details.dd`` menu) that opens the box ``box_id``, as ``box_opener``: a
    real link to ``href`` without scripts."""
    ic = f"{icon(icon_name)} " if icon_name else ""
    return f"<a href='{esc(href)}' {box_open_attr(box_id)}>{ic}{esc(text)}</a>"


def back_link(text: str, href: str, *, cls: str = "", attrs: str = "", line: bool = True) -> str:
    """The way back a level, one look on every page (docs/UI-STANDARD.md): the grey capsule with
    the back arrow, in a line of its own at the page's top left, above the title. ``text`` is the
    name of the place it goes back to, and only that ("Binder", "Proposals", "Deck": C5 of the
    0.7.48 round 2, as an iOS back button names the screen before). ``cls``: more classes for the line.
    ``line=False``: the capsule alone, for a row that has other ways to go beside it (a report's
    Open the deck, Deck history, Reports)."""
    extra = f" {attrs}" if attrs else ""
    link = f"<a class='ui-cap ui-back' href='{esc(href)}'{extra}>{icon('back')}<span>{esc(text)}</span></a>"
    if not line:
        return link
    return f"<p class='{f'ui-back-line {cls}' if cls else 'ui-back-line'}'>{link}</p>"


def side_panel(
    heading_html: str,
    body_html: str,
    *,
    label: str,
    close_href: str,
    back_text: str,
    page_title: str = "",
    merge_title: bool = False,
) -> str:
    """One item opened from a list: from 1100 px a panel beside the list with a × that
    closes it (Esc too); narrower, the same markup is the item's own page with a back link. The
    × and the back link both go to ``close_href`` (the list); put the result in ``split``.
    ``page_title`` (plain text): the page title the item has as its own page; beside the list the
    list's page has the title, so it is not shown there. ``merge_title``: the page title says what
    the panel's heading says, so as its own page the heading is not drawn a second time."""
    title = f"<h1 class='page-only'>{esc(page_title)}</h1>" if page_title else ""
    dh = "dh panel-only" if page_title and merge_title else "dh"
    return (
        f"<aside class='ui-drawer' aria-label='{esc(label)}'>"
        f"{back_link(back_text, close_href, cls='page-only')}{title}"
        f"<div class='{dh}'><h2>{heading_html}</h2><a class='close btn panel-only' href='{esc(close_href)}'"
        f" aria-label='Close' title='Close'>{icon('x')}</a></div>{body_html}</aside>"
    )


def split(list_html: str, panel_html: str = "") -> str:
    """The list, with the side panel beside it when one is open (``panel_html`` from side_panel).
    Use with render(main_class='ui-wide')."""
    if not panel_html:
        return f"<div class='ui-split'>{list_html}</div>"
    return f"<div class='ui-split with-panel'><div class='list-only'>{list_html}</div>{panel_html}</div>"


def meta(rows: Iterable[tuple[str, str]]) -> str:
    """Key and value rows in a panel (``.ui-meta``); the values are markup."""
    return "<dl class='ui-meta'>" + "".join(f"<dt>{esc(k)}</dt><dd>{v}</dd>" for k, v in rows) + "</dl>"


# --- the box (dialog) every pop-up shares: static/box.js, theme.BOX_CSS ------------------------


def box_open_attr(box_id: str) -> str:
    """The attribute that makes any button, link or menu item open the page's box ``box_id``
    (``data-box-open``). On a link, keep ``href`` as the old page address: without scripts the link
    still goes there."""
    return f"data-box-open='{esc(box_id)}'"


def box_opener(
    text: str, href: str, box_id: str, *, kind: str = "plain", cls: str = "", icon_name: str = ""
) -> str:
    """A button that opens the box ``box_id`` the page holds (see ``box``): a real link to ``href``,
    the old page address, so it works without scripts and in a new tab; with scripts the box opens
    on this page instead. ``kind`` as button_link (plain, primary, danger)."""
    extra = f" {esc(cls)}" if cls else ""
    ic = icon(icon_name) if icon_name else ""
    return (
        f"<a class='btn {BUTTON_KINDS[kind]}{extra}' href='{esc(href)}' {box_open_attr(box_id)}>"
        f"{ic}{esc(text)}</a>"
    )


def box_button(
    text: str,
    *,
    kind: str = "plain",
    cancel: bool = False,
    name: str = "",
    value: str = "",
    form: str = "",
    icon_name: str = "",
    disabled: bool = False,
    attrs: str = "",
) -> str:
    """A button for a box's action row. ``cancel=True`` is the Cancel (or Keep it) button: it closes
    the box and is not shown without scripts. Otherwise a submit button for the form in the box's
    body (``form``: that form's id when the button sits outside it), ``primary`` the one orange
    button, ``danger-solid`` the final solid-red button of a delete or remove box."""
    classes = {"plain": "btn-plain", "primary": "primary", "danger": "btn-outline-danger"}
    cls = classes.get(kind) or {"danger-solid": "danger"}[kind]
    ic = icon(icon_name) if icon_name else ""
    if cancel:
        return f"<button type='button' class='{cls}' data-cancel>{ic}{esc(text)}</button>"
    a = "".join(
        (
            f" name='{esc(name)}'" if name else "",
            f" value='{esc(value)}'" if value else "",
            f" form='{esc(form)}'" if form else "",
            " disabled" if disabled else "",
            f" {attrs}" if attrs else "",
        )
    )
    return f"<button type='submit' class='{cls}'{a}>{ic}{esc(text)}</button>"


def box(
    box_id: str,
    title: str,
    body_html: str,
    *,
    actions: Sequence[str] = (),
    wide: bool = False,
    open: bool = False,
    close_href: str = "",
    label: str = "",
    cls: str = "",
) -> str:
    """A box the page holds, hidden until something with ``box_open_attr(box_id)`` opens it (or the
    page's script calls ``MtgBox.openElement(box_id)``). ``body_html`` is the box's content, as a
    rule a form posting to the route the old page posted to, so what the box does needs no new
    route; ``actions`` are its buttons (box_button: Cancel first, the main one last). ``wide`` is
    the Export box's width. ``open=True`` draws it open: the old page address renders its page with
    the box open, and without scripts the box is then a plain panel at the top of the page (its
    Cancel buttons hidden); ``close_href`` is the page without the box (the × points there, and
    closing the box puts that address in the bar). Put it anywhere in the page body."""
    classes = " ".join(c for c in ("ui-box mtgbox", "wide" if wide else "", cls) if c)
    hid = "" if open else " hidden"
    opened = " data-open" if open else ""
    aria = f" aria-label='{esc(label)}'" if label else ""
    tid = f"{box_id}-title"
    x = f"<a class='bx' href='{esc(close_href or '#')}' aria-label='Close' title='Close'>{icon('x')}</a>"
    acts = f"<div class='acts'>{''.join(actions)}</div>" if actions else "<div class='acts'></div>"
    return (
        f"<div class='{classes}' id='{esc(box_id)}' role='dialog' aria-modal='true' "
        f"aria-labelledby='{esc(tid)}'{aria}{hid}{opened}>"
        f"<div class='bh'><h2 id='{esc(tid)}'>{esc(title)}</h2>{x}</div>"
        f"<div class='body'>{body_html}</div>{acts}</div>"
    )


def thumb_size_css(selector: str, width: str, height: str = "") -> str:
    """The rule that makes a page's own list thumbnails follow the card size (R-175): ``width`` and
    ``height`` are their M sizes ("40px"); S and L multiply them by the theme's --thumb-scale."""
    # the scale is set on the thumbnails, not on <html>, so the switch restyles only them
    h = f";height:calc({height} * var(--thumb-scale,1))" if height else ""
    return (
        f"html[data-card-size=s] {selector}{{--thumb-scale:.75}}"
        f"html[data-card-size=l] {selector}{{--thumb-scale:1.35}}"
        f"html[data-card-size] {selector}{{width:calc({width} * var(--thumb-scale,1)){h}}}"
    )
