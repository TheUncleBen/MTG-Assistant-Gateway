from __future__ import annotations

import re
import time
from collections.abc import Callable, Iterable, Mapping, Sequence
from typing import NamedTuple
from urllib.parse import urlsplit

from . import localday, theme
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

__all__ = ["card_size_control", "natural_key"]


_GLUED = re.compile(
    r"(?P<open>[(“]?)(?P<box><a\b[^>]*><(?:code|kbd)\b[^>]*>[^<]*</(?:code|kbd)></a>|"
    r"<(?:code|kbd)\b[^>]*>[^<]*</(?:code|kbd)>)(?P<mark>[;:,.)!?”]*)"
)


def glue_boxes(body: str) -> str:

    def one(m: re.Match[str]) -> str:
        if not (m["open"] or m["mark"]):
            return m[0]
        side = "glue" + (" led" if m["open"] else "") + (" shut" if m["mark"] else "")
        side += " words" if len(m["box"].split("</", 1)[0].rsplit(">", 1)[-1].split()) > 1 else ""
        return f"<span class='{side}'>{m['open']}{m['box']}{m['mark']}</span>"

    return _GLUED.sub(one, body)


def row_value(value: str) -> str:
    if not value:
        return ""
    shown = esc(value).replace(" · ", "\u00a0· ")
    return f"<span class='val' title='{esc(value)}'>{shown}</span>"


class Label(NamedTuple):
    word: str
    colour: str
    icon: str
    meaning: str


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
    "low": Label("Low", "green", "shield", "A small deck or binder change."),
    "high": Label("High", "orange", "triangle", "Bigger, or touches commanders or deck details."),
    "your_press": Label("Your press", "plain", "hand", "An account action. It always waits for you."),
    "delete": Label(
        "Delete", "red", "trash", "Deletes or takes out something for good. It always waits for you."
    ),
    "refused": Label(
        "Refused", "red", "ban", "The gateway turned down a sign-in, an app's access or an approval."
    ),
}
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
COLOURS = ("orange", "green", "red", "grey", "plain")


def label(word: str, colour: str, icon_name: str, *, title: str = "", cls: str = "") -> str:
    if colour not in COLOURS:
        raise ValueError(f"unknown label colour {colour!r}")
    extra = f" {esc(cls)}" if cls else ""
    tip = f" title='{esc(title)}'" if title else ""
    mark = SPINNER if icon_name == "spinner" else icon(icon_name)
    return f"<span class='ui-lbl {colour}{extra}'{tip}>{mark}{esc(word)}</span>"


def label_for(key: str, *, title: str = "", cls: str = "", word: str = "") -> str:
    lb = LABELS[ALIASES.get(key, key)]
    return label(word or lb.word, lb.colour, lb.icon, title=title, cls=cls)


def status_label(status: str, *, title: str = "", cls: str = "") -> str:
    key = ALIASES.get(status, status)
    if key not in STATUS_KEYS:
        raise KeyError(status)
    return label_for(key, title=title, cls=cls)


NO_RISK = "Risk not judged"


def tag(text: str, *, icon_name: str = "", cls: str = "") -> str:
    ic = icon(icon_name) if icon_name else ""
    extra = f" {esc(cls)}" if cls else ""
    return f"<span class='ui-tag{extra}' title='{esc(text)}'>{ic}{esc(text)}</span>"


def no_risk_label() -> str:
    return f"<span class='ui-none'><span class='sr-only'>{NO_RISK}</span></span>"


def risk_label(risk: str, *, title: str = "", cls: str = "") -> str:
    key = ALIASES.get(risk, risk)
    if key not in RISK_KEYS:
        raise KeyError(risk)
    return label_for(key, title=title, cls=cls)


UNNAMED_APP = "Unnamed app"
NO_APP = "No app"


def app_name(name: str | None) -> str:
    name = (name or "").strip()
    return name or UNNAMED_APP


BRAND_HOSTS = {
    "claude": ("claude.ai", "claude.com", "anthropic.com"),
    "openai": ("chatgpt.com", "openai.com"),
}
CLAUDE_LOGO = "/static/logos/claude.svg"
OPENAI_LOGO_LIGHT = "/static/logos/openai-black.svg"
OPENAI_LOGO_DARK = "/static/logos/openai-white.svg"


def _no_client_info(_client_id: str) -> Mapping[str, object] | None:
    return None


_client_info = _no_client_info


def use_client_info(lookup: Callable[[str], Mapping[str, object] | None]) -> None:
    global _client_info
    _client_info = lookup


def _brand_of_url(url: object) -> str | None:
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
    if not client_id:
        return None
    if client_id.startswith("https://"):
        return _brand_of_url(client_id)
    if info is None:
        try:
            info = _client_info(client_id)
        except Exception:
            info = None
    uris = info.get("redirect_uris") if isinstance(info, Mapping) else None
    if not isinstance(uris, list) or not uris:
        return None
    brands = {_brand_of_url(u) for u in uris}
    return brands.pop() if len(brands) == 1 and None not in brands else None


_BRAND_NAMES = {"claude": "Claude's", "openai": "OpenAI's"}


def _host_of(url: object) -> str:
    try:
        return (urlsplit(url).hostname or "").casefold() if isinstance(url, str) else ""
    except ValueError:
        return ""


def client_brand_note(client_id: str | None) -> str:
    if not client_id:
        return "No logo: no app is recorded."
    brand = client_brand(client_id)
    if client_id.startswith("https://"):
        where = _host_of(client_id) or "no host"
        return f"{_BRAND_NAMES.get(brand or '', 'No')} logo: its address is on {esc(where)}."
    try:
        info = _client_info(client_id)
    except Exception:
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
    return f"No logo: it sends members back to {esc(listed)}, not only to one company's addresses."


def app_logo(brand: str | None) -> str:
    if brand == "claude":
        return f"<img class='logo' src='{CLAUDE_LOGO}' alt='' width='16' height='16'>"
    if brand == "openai":
        return (
            "<span class='logo-box'>"
            f"<img class='logo on-light' src='{OPENAI_LOGO_LIGHT}' alt='' width='16' height='16'>"
            f"<img class='logo on-dark' src='{OPENAI_LOGO_DARK}' alt='' width='16' height='16'>"
            "</span>"
        )
    return icon("app")


def app_chip(name: str | None, *, unnamed: bool = False, client_id: str | None = None) -> str:
    name = (name or "").strip()
    if not name and not unnamed:
        return f"<span class='ui-app none'><span class='sr-only'>{NO_APP}</span></span>"
    cls = "ui-app" if name else "ui-app unnamed"
    person = name in ("You", "The administrator")
    logo = icon("user") if person else app_logo(client_brand(client_id))
    return f"<span class='{cls}'>{logo}<span class='nm'>{esc(app_name(name))}</span></span>"


_MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")
RELATIVE_DAYS = 7


def _gm(ts: int | float | None) -> time.struct_time | None:
    if not ts:
        return None
    try:
        return time.gmtime(int(ts))
    except (TypeError, ValueError, OverflowError, OSError):
        return None


def day_text(day: str | None, today: str = "") -> str:
    m = re.fullmatch(r"(\d{4})-(\d{2})-(\d{2})", (day or "")[:10])
    if not m or not 1 <= int(m[2]) <= 12:
        return day or ""
    short = f"{_MONTHS[int(m[2]) - 1]}\u00a0{int(m[3])}"
    return short if m[1] == (today or localday.day_of(time.time()))[:4] else f"{short},\u00a0{m[1]}"


SAVES_AT_ONCE = "Changes are saved at once."


def spark_days(first: str, last: str) -> str:
    days = "".join(f"<span>{esc(day_text(d))}</span>" for d in (first, last))
    return f"<span class='spark-days'>{days}</span>"


def when_text(ts: int | float | None, *, now: float | None = None) -> str:
    t = _gm(ts)
    if t is None:
        return ""
    now = time.time() if now is None else now
    age = int(now) - int(ts)
    if age < 60:
        return "just now"
    if age < 3600:
        return f"{age // 60} min ago"
    if age < 86400:
        return f"{age // 3600} h ago"
    if age <= RELATIVE_DAYS * 86400:
        days = age // 86400
        return f"{days} day{'' if days == 1 else 's'} ago"
    return day_text(time.strftime("%Y-%m-%d", t), time.strftime("%Y-%m-%d", time.gmtime(int(now))))


def full_text(ts: int | float | None) -> str:
    t = _gm(ts)
    if t is None:
        return ""
    return f"{_MONTHS[t.tm_mon - 1]} {t.tm_mday}, {t.tm_year}, {t.tm_hour:02d}:{t.tm_min:02d} UTC"


def when(ts: int | float | None, *, now: float | None = None, cls: str = "") -> str:
    t = _gm(ts)
    if t is None:
        return ""
    iso = time.strftime("%Y-%m-%dT%H:%M:%SZ", t)
    extra = f" {esc(cls)}" if cls else ""
    return (
        f"<time class='ui-when{extra}' datetime='{iso}' data-fmt='rel' title='{full_text(ts)}'>"
        f"{when_text(ts, now=now)}</time>"
    )


def when_at(ts: int | float | None) -> str:
    return theme.time_html(ts, day=False).replace(
        "<time ", f"<time class='ui-when' title='{full_text(ts)}' ", 1
    )


NOTICE_KINDS = ("info", "ok", "warn", "error")


def notice(
    text: str, kind: str = "info", *, html: bool = False, role: str = "", cls: str = "", id: str = ""
) -> str:
    if kind not in NOTICE_KINDS:
        raise ValueError(f"unknown notice kind {kind!r}")
    classes = " ".join(c for c in ("notice", kind if kind != "info" else "", cls) if c)
    i = f" id='{esc(id)}'" if id else ""
    r = f" role='{esc(role)}'" if role else ""
    return f"<div class='{classes}'{i}{r}>{text if html else esc(text)}</div>"


def empty(title: str, text: str, action: str | None = None) -> str:
    go = f"<p class='go'>{action}</p>" if action else ""
    return f"<div class='ui-empty panel'><p class='t'>{esc(title)}</p><p class='d'>{esc(text)}</p>{go}</div>"


def title(html: str, *, id: str = "", cls: str = "") -> str:
    at = (f" id='{esc(id)}'" if id else "") + (f" class='{esc(cls)}'" if cls else "")
    return f"<h1{at}>{html}</h1>"


def page_head(
    title_text: str,
    sub: str = "",
    *,
    actions_html: str = "",
    count_html: str = "",
    cls: str = "",
    id: str = "",
    title_html: str = "",
) -> str:
    line = f"<p class='ui-sub'>{esc(sub)}</p>" if sub else ""
    names = ["ui-head"] + (["phead"] if actions_html else [])
    names += [c for c in cls.split() if c not in names]
    count = f" <span class='cn'>{count_html}</span>" if count_html else ""
    h1 = title((title_html or esc(title_text)) + count, id=id)
    if not actions_html:
        return f"<div class='{' '.join(names)}'>{h1}</div>{line}"
    acts = f"<span class='acts'>{actions_html}</span>"
    return f"<div class='{' '.join(names)}'>{h1}{line}{acts}</div>"


def assistant_head(current: str, title: str, sub: str = "", *, sub_html: str = "") -> str:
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
        name = title.removeprefix("Binder: ")
        name = {"Cards": "Archidekt collection", "Lists": "Archidekt lists"}.get(name, name)
        n = counts.get(current)
        cn = f" <span class='cn'>{n:,}</span>" if n else ""
        if not acts:
            return (
                f"{back_link('Binder', '/binder')}"
                f"<div class='ui-head{'' if line else ' phead'} bnhead'><h1>{esc(name)}{cn}</h1></div>{line}"
            )
        return (
            f"{back_link('Binder', '/binder')}"
            f"<div class='ui-head phead bnhead'><h1>{esc(name)}{cn}</h1>{line}{acts}</div>"
        )
    switch = f"<nav class='hubseg' aria-label='Binder: {esc(title.removeprefix('Binder: '))}'>{links}</nav>"
    return f"<div class='ui-head phead'><h1>Binder</h1>{acts}</div><div class='hubbar'>{switch}</div>{line}"


def list_head(title: str, total: int | None = None, note: str = "", *, note_html: str = "") -> str:
    count = f"&nbsp;<span class='ui-sub'>{total:,}</span>" if total is not None else ""
    note_html = note_html or esc(note)
    side = f"<span class='ui-sub'>{note_html}</span>" if note_html else ""
    return f"<div class='list-head'><h2>{esc(title)}{count}</h2>{side}</div>"


def order_note(current: str, other: str, href: str) -> str:
    turn = cap_link(f"Show {other.lower()}", href)
    return f"<span class='tx ui-dots'><span>{esc(current)}</span><span>{turn}</span></span>"


BUTTON_KINDS = {
    "plain": "btn-plain",
    "primary": "btn-primary",
    "danger": "btn-outline-danger",
    "danger-solid": "btn-danger",
}


def named(text: str) -> str:
    return f"<span>{whole_tokens(text, '_')}</span>"


def button_link(
    text: str, href: str, *, kind: str = "plain", cls: str = "", icon_name: str = "", holds_name: bool = False
) -> str:
    extra = (f" {esc(cls)}" if cls else "") + (" named" if holds_name else "")
    ic = icon(icon_name) if icon_name else ""
    words = named(text) if holds_name else esc(text)
    return f"<a class='btn {BUTTON_KINDS[kind]}{extra}' href='{esc(href)}'>{ic}{words}</a>"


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
    if len(actions) > 2:
        raise ValueError("a widget has at most two quick starts")
    if tone not in ("", "accent", "alert"):
        raise ValueError(f"unknown widget tone {tone!r}")
    cls = " ".join(c for c in ("wdg", tone, "wide-sm" if wide_sm else "") if c)
    number = big_html or (
        f"{esc(f'{big:,}' if isinstance(big, int) else big)}"
        + (f"<small>{esc(unit)}</small>" if unit else "")
    )
    det = detail_html or (f"<span class='tx'>{esc(detail)}</span>" if detail else "")
    go = f"<span class='go'>{''.join(actions)}</span>" if actions else ""
    return (
        f"<div class='{cls}'><span class='lab'>{icon(icon_name)}"
        f"<span class='t'>{esc(_glue_count(title))}</span></span>"
        f"<span class='big'>{number}</span>"
        + (f"<span class='det'>{det}</span>" if det else "")
        + f"{go}</div>"
    )


def facts(parts: Iterable[str], *, html: bool = False) -> str:
    kept = [p for p in parts if p]
    if not kept:
        return ""
    inner = "".join(f"<span>{p if html else esc(p)}</span>" for p in kept)
    return f"<span class='ui-dots-w'><span class='tx ui-dots balanced'>{inner}</span></span>"


def dotted(text: str) -> str:
    parts = text.split(" · ")
    return facts(parts) if len(parts) > 1 else esc(text)


def counted(n: int, limit: int | str) -> str:
    return f"{n}\u00a0/\u00a0{limit}"


def _glue_count(text: str) -> str:
    return re.sub(r"(\d) (?=\w)", "\\1\u00a0", text)


def widgets(items: Iterable[str], *, label: str = "At a glance", line: str = "") -> str:
    fid = "glance-" + "".join(c if c.isalnum() else "-" for c in label.casefold())
    return (
        f"<input type='checkbox' class='glance-tgl' id='{fid}'>"
        f"<label class='glance-lbl{' long' if line else ''}' for='{fid}'>{icon('stats')}"
        f"<span>{dotted(line or label)}</span>"
        f"{icon('chev')}</label>"
        f"<section class='ui-widgets' aria-label='{esc(label)}'>{''.join(items)}</section>"
    )


class Chip(NamedTuple):
    text: str
    count: int | None
    href: str
    current: bool = False


def chips(items: Iterable[Chip], *, label: str = "Show") -> str:
    out = []
    for c in items:
        n = f" <span class='n'>{c.count:,}</span>" if c.count is not None else ""
        cur = " aria-current='true'" if c.current else ""
        out.append(f"<a class='ui-chip' href='{esc(c.href)}'{cur}>{esc(c.text)}{n}</a>")
    return f"<nav class='ui-chips' aria-label='{esc(label)}'>{''.join(out)}</nav>"


def filter_select(name: str, label: str, options: Sequence[tuple[str, str]], selected: str = "") -> str:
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
    classes = f"ui-search {esc(cls)}" if cls else "ui-search"
    box_id = f" id='{esc(input_id)}'" if input_id else ""
    box = (
        f"<input{box_id} type='search' name='{esc(name)}' value='{esc(value)}'"
        f"{hint_attrs(placeholder)}{attrs}>"
    )
    if submit_label:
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
    hidden = "".join(
        f"<input type='hidden' name='{esc(k)}' value='{esc(v)}'>" for k, v in (keep or {}).items() if v
    )
    cls = f"ui-tools n{len(filters)}" if len(filters) >= 2 else "ui-tools"
    return (
        f"<form class='{cls}' role='search' method='get' action='{esc(action)}'>{hidden}"
        f"{search_field(name, label=search_label, value=q, placeholder=placeholder, cls='search')}"
        f"{''.join(filters)}"
        "<noscript><button type='submit' class='btn-plain'>Search</button></noscript></form>"
    )


class Column(NamedTuple):
    text: str
    cls: str = ""
    html: str = ""


def table_open(cols: str, cols_md: str, cols_sm: str, *, cls: str = "", label: str = "") -> str:
    extra = f" {esc(cls)}" if cls else ""
    aria = f" role='region' aria-label='{esc(label)}'" if label else ""
    style = f"--cols:{cols};--cols-md:{cols_md};--cols-sm:{cols_sm}"
    return f"<div class='ui-table{extra}'{aria} style='{esc(style)}'>"


def table_header(columns: Sequence[Column]) -> str:
    cells = []
    named = False
    for c in columns:
        cls = f"{c.cls} cel".strip() if c.text and named else c.cls
        named = named or bool(c.text)
        attr = f" class='{esc(cls)}'" if cls else ""
        cells.append(f"<span{attr}>{c.html or esc(c.text)}</span>")
    return f"<div class='tr th'>{''.join(cells)}</div>"


def cell(label: str, value_html: str, *, cls: str = "", attrs: str = "") -> str:
    extra = f" {attrs}" if attrs else ""
    shown = re.sub(r"<span class='sr-only'>[^<]*</span>", "", value_html)
    bare = "" if "<svg" in shown or re.sub(r"<[^<>]*>", "", shown).strip() else " bare"
    return (
        f"<span class='{esc(f'{cls} cel{bare}'.strip())}'{extra}><span class='cl'>{esc(label)}</span>"
        f"<span class='cv'>{value_html}</span></span>"
    )


def check_cell(name: str, value: str, label: str, *, checked: bool = False, form: str = "") -> str:
    f = f" form='{esc(form)}'" if form else ""
    on = " checked" if checked else ""
    return (
        f"<label class='chk'><input type='checkbox' name='{esc(name)}' value='{esc(value)}'"
        f" aria-label='{esc(label)}'{f}{on}></label>"
    )


def group_row(title_html: str, meta_html: str = "", *, check_html: str = "", action_html: str = "") -> str:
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
    return (
        f"<a class='kebab' href='{esc(href)}' aria-label='Menu for {esc(name)}' aria-haspopup='menu' "
        f"title='Menu'>{icon('more')}</a>"
    )


def row_open(href: str, word: str, *, cls: str = "", attrs: str = "", label: str = "") -> str:
    extra = f" {esc(cls)}" if cls else ""
    more = f" {attrs}" if attrs else ""
    return (
        f"<a class='btn{extra}' href='{esc(href)}' aria-label='{esc(label or word)}'{more}>"
        f"<span class='sm-hide'>{esc(word)}</span>"
        "<span class='sm-only chev' aria-hidden='true'>›</span></a>"
    )


def row_actions(main_html: str, menu_html: str, *, hidden_html: str = "") -> str:
    hid = f"<span class='acts' hidden>{hidden_html}</span>" if hidden_html else ""
    return f"<span class='act'>{hid}{main_html}{menu_html}</span>"


def day_row(text: str) -> str:
    parts = [p for p in text.split(" · ") if p]
    if len(parts) < 2:
        return f"<div class='tr daygroup'>{esc(text)}</div>"
    inner = "".join(f"<span>{esc(p)}</span>" for p in parts)
    return f"<div class='tr daygroup'><span class='ui-dots'>{inner}</span></div>"


def cap_link(text: str, href: str, *, icon_name: str = "", attrs: str = "") -> str:
    ic = icon(icon_name) if icon_name else ""
    extra = f" {attrs}" if attrs else ""
    return f"<a class='ui-cap' href='{esc(href)}'{extra}>{ic}{esc(text)}</a>"


def text_link(text: str, href: str, *, attrs: str = "") -> str:
    extra = f" {attrs}" if attrs else ""
    return f"<a class='tlink' href='{esc(href)}'{extra}>{esc(text)}</a>"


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
    if total <= 0:
        return ""
    if newer_href is None and older_href is None and offset <= 0:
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
    if not hint:
        return ""
    full, *shorter = hint.split("|")
    return f" placeholder='{esc(full)}'" + (f" data-ph='{esc('|'.join(shorter))}'" if shorter else "")


def whole_tokens(text: str, marks: str = "_@./") -> str:
    out = []
    for part in re.split(r"(\s+)", text):
        if not part or part.isspace() or not any(m in part for m in marks):
            out.append(esc(part))
            continue
        w = esc(part)
        for mark in marks:
            w = w.replace(esc(mark), esc(mark) + "<wbr>")
        w = w.removesuffix("<wbr>")
        out.append(f"<span class='brk'>{w}</span>")
    return "".join(out)


def breakable(text: str) -> str:
    return whole_tokens(text)


def all_shown(n: int, one: str, many: str = "") -> str:
    if not one:
        return "1 shown." if n == 1 else f"All {n:,} shown."
    if n == 1:
        return f"1 {one} shown."
    if n == 2:
        return f"Both {many or one + 's'} shown."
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


NO_ENTER = "<button type='submit' formmethod='dialog' hidden></button>"
ENTER_SAVES = "<button type='submit' hidden></button>"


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
    h = " hidden" if hidden else ""
    slim = " slim" if (cancel_cls or more or end) else ""
    count = esc(count_text)
    if slim and count_text.endswith(" selected"):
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


def need_row(
    icon_name: str,
    text_html: str,
    detail: str,
    button_html: str,
    *,
    tag: str = "li",
    cls: str = "",
    attrs: str = "",
) -> str:
    small = f"<small>{dotted(detail)}</small>" if detail else ""
    mark = SPINNER if icon_name == "spinner" else icon(icon_name)
    return (
        f"<{tag} class='ui-card ui-need{f' {cls}' if cls else ''}'{attrs}><span class='mk'>{mark}</span>"
        f"<span class='what'>{text_html}{small}</span><span class='go'>{button_html}</span></{tag}>"
    )


def menu_opener(text: str, href: str, box_id: str, *, icon_name: str = "", danger: bool = False) -> str:
    ic = f"{icon(icon_name)} " if icon_name else ""
    red = " class='danger'" if danger else ""
    return f"<a{red} href='{esc(href)}' {box_open_attr(box_id)}>{ic}{esc(text)}</a>"


def back_link(text: str, href: str, *, cls: str = "", attrs: str = "", line: bool = True) -> str:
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
    title = f"<h1 class='page-only'>{esc(page_title)}</h1>" if page_title else ""
    dh = "dh panel-only" if page_title and merge_title else "dh"
    return (
        f"<aside class='ui-drawer' aria-label='{esc(label)}'>"
        f"{back_link(back_text, close_href, cls='page-only')}{title}"
        f"<div class='{dh}'><h2>{heading_html}</h2><a class='close btn panel-only' href='{esc(close_href)}'"
        f" aria-label='Close' title='Close'>{icon('x')}</a></div>{body_html}</aside>"
    )


def split(list_html: str, panel_html: str = "") -> str:
    if not panel_html:
        return f"<div class='ui-split'>{list_html}</div>"
    return f"<div class='ui-split with-panel'><div class='list-only'>{list_html}</div>{panel_html}</div>"


def meta(rows: Iterable[tuple[str, str]]) -> str:
    return "<dl class='ui-meta'>" + "".join(f"<dt>{esc(k)}</dt><dd>{v}</dd>" for k, v in rows) + "</dl>"


def box_open_attr(box_id: str) -> str:
    return f"data-box-open='{esc(box_id)}'"


def box_opener(
    text: str, href: str, box_id: str, *, kind: str = "plain", cls: str = "", icon_name: str = ""
) -> str:
    extra = f" {esc(cls)}" if cls else ""
    ic = icon(icon_name) if icon_name else ""
    return (
        f"<a class='btn {BUTTON_KINDS[kind]}{extra}' href='{esc(href)}' {box_open_attr(box_id)}>"
        f"{ic}{esc(text)}</a>"
    )


def all_panes_without_scripts(box_id: str) -> str:
    at = f"#{box_id}"
    return (
        f"<noscript><style>{at} [role=tablist],{at} [data-copy]{{display:none!important}}"
        f"{at} [data-pane][hidden]{{display:grid!important;grid-template-columns:minmax(0,1fr)}}"
        f"{at} [data-pane-btn][hidden]:not([data-copy]){{display:inline-flex!important}}</style></noscript>"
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
    h = f";height:calc({height} * var(--thumb-scale,1))" if height else ""
    return (
        f"html[data-card-size=s] {selector}{{--thumb-scale:.75}}"
        f"html[data-card-size=l] {selector}{{--thumb-scale:1.35}}"
        f"html[data-card-size] {selector}{{width:calc({width} * var(--thumb-scale,1)){h}}}"
    )
