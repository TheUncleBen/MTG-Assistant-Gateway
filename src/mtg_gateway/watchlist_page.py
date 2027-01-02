from __future__ import annotations

import re
import time
from collections.abc import Callable
from dataclasses import dataclass, replace
from typing import Any
from urllib.parse import quote, urlencode

from . import page_read, prices, ui
from .archidekt import shown_name
from .deckpage import image_url
from .decks import DeckError
from .digits import is_digits
from .history_view import _trend_svg
from .prices import ALERT_KINDS, MAX_LIST_NAME, NO_LIST, alert_band, money, set_line
from .reports_page import PHONE_WIDGETS_CSS
from .saves import form_number
from .theme import UNPRICED_HTML, esc, icon, in_app, natural_key, plural, stack_css
from .watch_undo import names_or_count

PAGE = ui.PER_PAGE
FINISH_WORDS = {"nonfoil": "Normal", "foil": "Foil", "etched": "Etched"}
CHIPS = (
    ("", "All"),
    ("alert", "With a price alert"),
    ("up", "Up this week"),
    ("down", "Down this week"),
    ("decks", "Decks"),
)
SORTS = (
    ("", "Name"),
    ("price", "Price: high to low"),
    ("d1", "Biggest change, 1 day"),
    ("d7", "Biggest change, 7 days"),
    ("d30", "Biggest change, 30 days"),
)
CHANGE_KEYS = (("1 day", "change_1d_pct"), ("7 days", "change_7d_pct"), ("30 days", "change_30d_pct"))
SHORT_DAYS = 30
NO_LIST_WORD = "Not in a list"
DECKS_WORD = "Decks"
BOXES = ("add", "deck", "defaults", "newlist", "rename", "delete", "alerts", "move", "stop")
DEFAULTS_SAVED = "Price alert defaults saved. They apply to every card you watch from now on."
OK_NOTES = {
    "card_added": "Added to your watchlist.",
    "card_updated": "Price alert saved.",
    "card_watched": "You already watch this card.",
    "card_removed": "Removed from your watchlist.",
    "deck_added": "Deck added to your watchlist.",
    "deck_removed": "Deck removed from your watchlist.",
    "defaults_saved": DEFAULTS_SAVED,
    "list_created": "List created.",
    "list_renamed": "List renamed.",
    "list_deleted": "List deleted. Its cards stay on your watchlist.",
    "moved": "Moved to the list.",
    "unlisted": "The selected cards are not in a list now.",
    "alerts_set": "Price alert saved on the selected cards.",
    "removed": "The selected cards are no longer watched.",
    "rewatched": "The cards are watched again.",
    "undone": "Undone.",
}
PART_NOTES = {
    "moved": "Moved {n} to the list.",
    "unlisted": "{n} {are} not in a list now.",
    "alerts_set": "Price alert saved on {n}.",
}
CARD_HINT = (
    "A name alone follows the cheapest printing of the card, checked daily; add a set code and number "
    "to follow one printing."
)
SEARCH_HINT = (
    "You can also watch a card from Card search: <span class='h-touch'>press and hold it</span>"
    "<span class='h-mouse'>right-click it</span>."
)


def search_hint(app: bool) -> str:
    return "You can also watch a card from Card search: press and hold it." if app else SEARCH_HINT


ALERT_HINT = (
    "Checked once a day. Leave a field empty for no alert. You find price alerts under Alerts, and as "
    "push notifications if you turned them on (Account)."
)
OWN_CURRENCY_HINT = "Prices are in each card's own currency."
DEFAULTS_HINT = (
    "Applied to every card you watch from now on, and to the cards that follow them. Change one "
    "card's price alert from its row, or "
    "several at once with Select."
)
DECK_HINT = (
    "A watched deck is read again once a day, so its value follows its cards. Its value uses "
    "Scryfall's prices, so it can differ from the deck page's estimated cost, which uses Archidekt's."
)
ALERT_FIELDS = (
    ("drop", "alert_drop", "Below the price when added", "%"),
    ("rise", "alert_rise", "Above the price when added", "%"),
    ("pct", "alert_pct", "A move in one day of more than", "%"),
    ("above", "alert_above", "Price rises above", "$ or €"),
    ("below", "alert_below", "Price falls below", "$ or €"),
)
DEFAULT_FIELDS = (*ALERT_FIELDS, ("floor", "alert_floor", "Ignore moves smaller than", "$"))
DEFAULT_NAMES = tuple(key for key, *_rest in DEFAULT_FIELDS)
DEFAULT_WORDS = {key: f"“{label}”" for key, _name, label, _unit in DEFAULT_FIELDS}
ALERT_WORDS = {**{k: DEFAULT_WORDS[k] for k in ALERT_KINDS}, "list": "the list"}
NEW_LIST_HINT = (
    "A list groups cards: wants for one deck, cards to trade for, anything you like. "
    "Use Select to put cards in it."
)


@dataclass(frozen=True)
class Query:
    show: str = ""
    q: str = ""
    finish: str = ""
    sort: str = ""
    upto: int = 0
    open: str = ""
    dupto: int = 0
    list: str = ""
    box: str = ""

    @classmethod
    def parse(cls, qp: Any) -> Query:
        def get(k: str, n: int) -> str:
            return str(qp.get(k) or "").strip()[:n]

        def number(k: str) -> int:
            try:
                return max(0, min(int(qp.get(k) or 0), 10_000))
            except ValueError:
                return 0

        upto = number("upto") or (number("offset") + PAGE if number("offset") else 0)
        show, finish, sort, box = get("show", 10), get("finish", 10), get("sort", 10), get("box", 10)
        return cls(
            show=show if show in dict(CHIPS) else "",
            q=get("q", 100),
            finish=finish if finish in FINISH_WORDS else "",
            sort=sort if sort in dict(SORTS) else "",
            upto=upto,
            open=get("open", 64),
            dupto=number("dupto"),
            list=get("list", MAX_LIST_NAME),
            box=box if box in BOXES else "",
        )

    def href(self, **change: Any) -> str:
        values = {
            "show": self.show,
            "q": self.q,
            "finish": self.finish,
            "sort": self.sort,
            "list": self.list,
            "upto": self.upto,
            "dupto": self.dupto,
            **change,
        }
        params = {k: v for k, v in values.items() if v}
        return "/watchlist" + (f"?{urlencode(params)}" if params else "")


def _check_moment(day: str, hhmm: str) -> int | None:
    import calendar

    try:
        y, m, d = (int(x) for x in day.split("-"))
        return int(calendar.timegm((y, m, d, int(hhmm[:2]), 0, 0)))
    except (ValueError, OverflowError):
        return None


def day_text(day: str | None, today: str) -> str:
    if not day:
        return ""
    return "today" if day == today else ui.day_text(day, today)


def change_html(v: float | None) -> str:
    if v is None:
        return UNPRICED_HTML
    if not v:
        return "<span class='dl'>no change</span>"
    up = v > 0
    return (
        f"<span class='dl {'up' if up else 'down'}'><span aria-hidden='true'>{'↑' if up else '↓'}</span>"
        f"{'up' if up else 'down'} {abs(v):g}%</span>"
    )


def changes_html(view: dict[str, Any]) -> str:
    kept = [(label, view.get(key)) for label, key in CHANGE_KEYS if view.get(key) is not None]
    return "".join(f"<span>{label} {change_html(v)}</span>" for label, v in kept)


def alert_text(
    alerts: dict[str, Any], currency: str, added: float | None = None, floor: float | None = None
) -> str:
    parts = []
    floor = float(floor if floor is not None else alerts.get("floor") or 0)
    if added is not None and (alerts.get("drop") is not None or alerts.get("rise") is not None):
        under, over = alert_band(added, alerts.get("drop"), alerts.get("rise"), floor)
        if under is not None:
            parts.append(f"under {money(under, currency)}")
        if over is not None:
            parts.append(f"over {money(over, currency)}")
    else:
        if alerts.get("drop") is not None:
            parts.append(f"drops {alerts['drop']:g}% below the price when added")
        if alerts.get("rise") is not None:
            parts.append(f"rises {alerts['rise']:g}% above the price when added")
    if alerts.get("pct") is not None:
        parts.append(f"moves more than {alerts['pct']:g}%")
    if alerts.get("above") is not None:
        parts.append(f"above {money(alerts['above'], currency)}")
    if alerts.get("below") is not None:
        parts.append(f"below {money(alerts['below'], currency)}")
    long = added is None and any(k in alerts and alerts[k] is not None for k in ("drop", "rise"))
    if parts and floor and added is None:
        parts.append(f"moves under {money(floor, currency)} ignored")
        long = True
    text = (", " if long else " · ").join(parts)
    return text[:1].upper() + text[1:]


def alert_pills(
    alerts: dict[str, Any], currency: str, added: float | None = None, floor: float = 0.0
) -> list[tuple[str, str]]:
    out: list[tuple[str, str]] = []
    under, over = alert_band(added, alerts.get("drop"), alerts.get("rise"), floor)
    at = money(added, currency) if added is not None else ""
    least = f", at least {money(floor, currency)}" if floor else ""
    if alerts.get("drop") is not None:
        out.append(
            (
                f"Under {money(under, currency)}",
                f"Under {money(under, currency)}: {alerts['drop']:g}% below the {at} it was added at{least}",
            )
            if under is not None
            else (
                f"−{alerts['drop']:g}% below added price",
                f"Drops {alerts['drop']:g}% below the price when added",
            )
        )
    if alerts.get("rise") is not None:
        out.append(
            (
                f"Over {money(over, currency)}",
                f"Over {money(over, currency)}: {alerts['rise']:g}% above the {at} it was added at{least}",
            )
            if over is not None
            else (
                f"+{alerts['rise']:g}% above added price",
                f"Rises {alerts['rise']:g}% above the price when added",
            )
        )
    if alerts.get("pct") is not None:
        out.append((f"±{alerts['pct']:g}%", f"Moves more than {alerts['pct']:g}%"))
    if alerts.get("above") is not None:
        out.append((f"Above {money(alerts['above'], currency)}",) * 2)
    if alerts.get("below") is not None:
        out.append((f"Below {money(alerts['below'], currency)}",) * 2)
    return out


def alert_label(v: dict[str, Any]) -> str:
    alerts = v.get("alerts") or {}
    if not alerts:
        return "<span class='none'>No price alert</span>"
    return "".join(
        ui.label(short, "plain", "tag", title="" if short == full else full)
        for short, full in alert_pills(
            alerts, v.get("currency") or "usd", v.get("added_price"), float(v.get("floor") or 0)
        )
    )


def owned_label(v: dict[str, Any]) -> str:
    n = int(v.get("owned") or 0)
    if n <= 0:
        return ""
    tip = f"In your Binder: {n} cop{'y' if n == 1 else 'ies'}"
    return ui.label(f"You own\u00a0{n}", "green", "collection", cls="has-copy", title=tip)


def where_text(v: dict[str, Any]) -> str:
    where = set_line(v.get("set"), v.get("collector_number"))
    if not where:
        low = v.get("cheapest") or {}
        now_at = set_line(low.get("set"), low.get("collector_number"))
        where = f"Cheapest printing (now {now_at})" if now_at else "Cheapest printing"
    return f"{where} · {FINISH_WORDS.get(v.get('finish') or '', v.get('finish') or '')}"


def _priced(hist: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [h for h in hist if h.get("price") is not None]


def list_word(name: str) -> str:
    return name if name else NO_LIST_WORD


def chart_html(hist: list[dict[str, Any]], currency: str, label: str, today: str) -> str:
    pts = _priced(hist)
    if len(pts) < 2:
        return "<p class='ui-hint'>The chart shows once there are two days of prices.</p>"
    values = [float(h["price"]) for h in pts]
    lo, hi = min(values), max(values)
    span = (hi - lo) or 1.0
    w, h = 600, 160
    step = w / (len(values) - 1)
    coords = " ".join(
        f"{i * step:.1f},{(h / 2 if hi == lo else h - 6 - (v - lo) / span * (h - 12)):.1f}"
        for i, v in enumerate(values)
    )
    said = (
        f"{label}: {money(values[0], currency)} on {pts[0]['day']}, "
        f"{money(values[-1], currency)} on {pts[-1]['day']}."
    )
    ys = [hi, (hi + lo) / 2, lo] if hi != lo else [hi]
    n = len(pts)
    picks = sorted({round(i * (n - 1) / 4) for i in range(5)}) if n >= 5 else list(range(n))
    xs = "".join(f"<span>{esc(day_text(pts[i]['day'], today))}</span>" for i in picks)
    return (
        f"<div class='chart-scroll' role='region' aria-label='{esc(label)}, chart'>"
        "<div class='pc'><div class='pc-y' aria-hidden='true'>"
        + "".join(f"<span>{esc(money(y, currency))}</span>" for y in ys)
        + f"</div><svg class='pcl' viewBox='0 0 {w} {h}' preserveAspectRatio='none' role='img' "
        f"aria-label='{esc(said)}'><polyline points='{coords}' vector-effect='non-scaling-stroke'/></svg>"
        f"<div class='pc-x' aria-hidden='true'>{xs}</div></div></div>"
    )


def table_html(hist: list[dict[str, Any]], currency: str, what: str) -> str:
    pts = _priced(hist)
    if not pts:
        return ""
    rows = "".join(
        f"<tr><th scope='row'>{esc(h['day'])}</th><td>{esc(money(h['price'], currency))}</td></tr>"
        for h in reversed(pts)
    )
    return (
        "<details class='rv-det wx-tbl'><summary class='fold-btn'>Price history table</summary>"
        f"<div class='tbl' role='region' aria-label='{esc(what)}, newest first' tabindex='0'>"
        "<table><thead><tr><th scope='col'>Day (UTC)</th><th scope='col'>Price</th></tr></thead>"
        f"<tbody>{rows}</tbody></table></div></details>"
    )


def spark_html(hist: list[dict[str, Any]], currency: str, what: str) -> str:
    pts = _priced(hist)
    if len(pts) < 2:
        return "<span class='none'>–</span>"
    said = (
        f"{what}: {money(pts[0]['price'], currency)} on {pts[0]['day']}, "
        f"{money(pts[-1]['price'], currency)} on {pts[-1]['day']}."
    )
    return _trend_svg([h["price"] for h in pts], said)


def _range_buttons(full_days: int) -> str:
    full = (
        "<button type='button' data-range='full' aria-pressed='false'>"
        f"Full history ({full_days} days)</button>"
        if full_days > SHORT_DAYS
        else ""
    )
    return (
        "<span class='ui-seg' role='group' aria-label='Range'>"
        f"<button type='button' data-range='30' aria-pressed='true'>30 days</button>{full}</span>"
    )


TABLE_COLS = "var(--chk-col) max(56px,var(--w-pic)) minmax(0,1fr) 7rem 10.5rem 120px minmax(0,12rem) 8.5rem"
TABLE_MD = "var(--chk-col) max(56px,var(--w-pic)) minmax(0,1fr) 8.5rem"
TABLE_SM = "var(--chk-col) var(--w-pic) minmax(0,1fr) auto"
BULK_FORM = "w-bulk"


def _thumb(name: str, uid: str | None, *, deck: bool = False) -> str:
    src = image_url(uid, "small") if uid else None
    if src:
        return (
            f"<span class='thumb' aria-hidden='true'><img src='{esc(src)}' alt='' loading='lazy' "
            "decoding='async' width='48' height='67'></span>"
        )
    return (
        f"<span class='thumb{' deckart' if deck else ''}' aria-hidden='true'>"
        f"<span class='ph'>{esc(name)}</span></span>"
    )


def _row(
    *,
    key: str,
    check: str,
    thumb: str,
    title: str,
    line: str,
    view: dict[str, Any],
    today: str,
    what: str,
    alert: str,
    is_open: bool,
    details: str,
    more_label: str,
    query: Query,
    attrs: str = "",
    price_word: str = "Price",
) -> str:
    cur = view.get("currency") or "usd"
    price = view.get("price")
    px = esc(money(price, cur)) if price is not None else UNPRICED_HTML
    when = day_text(view.get("day"), today) if price is not None else "No price yet"
    row_hist = view.get("history") or []
    short = row_hist[-SHORT_DAYS:]
    sub = (
        f"<b class='px'>{px}</b>"
        + (f"<span class='kv'>{esc(when)}</span>" if price is not None else "")
        + "".join(
            f"<span class='chg'>{change_html(view.get(key))}<span class='kv'>in {label}</span></span>"
            for label, key in CHANGE_KEYS
            if view.get(key) is not None
        )
        + alert
    )
    href = f"{query.href(open=key)}#wr-{esc(key)}"
    return (
        f"<div class='tr{' open' if is_open else ''}' id='wr-{esc(key)}'{attrs}>{check}{thumb}"
        f"<span class='title'><span class='t'>{title}</span><span class='deck'>{ui.dotted(line)}</span>"
        f"<span class='sub'>{sub}</span></span>"
        + ui.cell(price_word, f"{px}<small>{esc(when)}</small>", cls="px md-hide")
        + ui.cell("Change", changes_html(view), cls="md-hide chgs")
        + ui.cell("30 days", spark_html(short, cur, what), cls="md-hide spark")
        + (ui.cell("Price alert", alert, cls="md-hide lbls") if alert else "<span class='md-hide'></span>")
        + "<span class='act'>"
        + ui.row_open(
            href,
            "Close" if is_open else "Details",
            cls="btn-plain more",
            label=more_label,
            attrs=f"role='button' aria-expanded='{'true' if is_open else 'false'}' "
            f"aria-controls='wx-{esc(key)}'",
        )
        + "</span></div>"
        f"<div class='wx' id='wx-{esc(key)}'{'' if is_open else ' hidden'}>{details}</div>"
    )


def _wx_chart(view: dict[str, Any], today: str, what: str, heading: str, *, extra: str = "") -> str:
    cur = view.get("currency") or "usd"
    hist = view.get("history") or []
    full_days = int(view.get("full_days") or len(_priced(hist)))
    short = hist[-SHORT_DAYS:]
    return (
        f"<p class='wx-chg'>{changes_html(view)}</p>"
        f"<div class='wx-chart'{extra}><div class='wx-h'><h3>{esc(heading)}</h3>"
        f"{_range_buttons(full_days)}</div>"
        f"<div class='wx-draw'>{chart_html(short, cur, what, today)}</div>"
        f"<div class='wx-table'>{table_html(short, cur, what)}</div></div>"
    )


def number_text(v: Any) -> str:
    if v is None or v == "":
        return ""
    return f"{v:.10g}" if isinstance(v, (int, float)) else str(v)


def alert_form(v: dict[str, Any]) -> dict[str, str]:
    alerts = v.get("alerts") or {}
    return {**{k: number_text(alerts.get(k)) for k in ALERT_KINDS}, "list": v.get("list") or ""}


def default_form(defaults: dict[str, float]) -> dict[str, str]:
    return {k: number_text(defaults.get(k)) for k in DEFAULT_NAMES}


def as_number(text: str) -> str:
    raw = text.strip().lstrip("$")
    try:
        return number_text(float(raw))
    except ValueError:
        return raw


def default_typed(data: dict[str, str], had: dict[str, float]) -> dict[str, float]:
    kept_if_not_shown = {"above", "below", "floor"}
    names = [k for k in DEFAULT_NAMES if f"alert_{k}" in data or k not in kept_if_not_shown]
    typed = {k: as_number(data.get(f"alert_{k}") or "") for k in names}
    there = default_form(had)
    got = {
        **there,
        **page_read.merged(typed, page_read.read(data), there, DEFAULT_WORDS, then=page_read.SHOWN_NOW),
    }
    values = prices._alerts(*(got[k] or None for k in ALERT_KINDS))
    out = {k: v for k, v in zip(ALERT_KINDS, values, strict=True) if v is not None}
    if got["floor"]:
        try:
            floor = round(float(got["floor"]), 2)
        except ValueError as exc:
            raise DeckError("invalid", "The smallest move must be an amount, such as 0.50.") from exc
        if not 0 <= floor <= 1000:
            raise DeckError("invalid", "The smallest move must be from 0 to 1,000.")
        if floor:
            out["floor"] = floor
    return out


def alert_fields_html(
    values: dict[str, Any],
    *,
    suffix: str,
    form: str = "",
    currency: str = "",
    fields: tuple[tuple[str, str, str, str], ...] = ALERT_FIELDS,
) -> str:
    f = f" form='{esc(form)}'" if form else ""

    sign = {"usd": "$", "eur": "€"}.get(currency, "")
    return "".join(
        f"<div class='field'><label for='{key}-{esc(suffix)}'>{label}</label>"
        f"<span class='ui-unit has-u{' lead' if unit == '$' else ''}'>"
        f"<input id='{key}-{esc(suffix)}' name='{name}' inputmode='decimal' "
        f"maxlength='10' "
        f"value='{esc(number_text(values.get(key)))}' aria-describedby='{key}-{esc(suffix)}-u'{f}>"
        f"<span class='unit' id='{key}-{esc(suffix)}-u'>{unit if unit in ('%', '$') else sign or unit}</span>"
        "</span></div>"
        for key, name, label, unit in fields
    )


def list_select_html(lists: list[str], current: str, *, id_: str, form: str = "", new: bool = True) -> str:
    f = f" form='{esc(form)}'" if form else ""
    options = f"<option value=''{' selected' if not current else ''}>{NO_LIST_WORD}</option>" + "".join(
        f"<option value='{esc(name)}'{' selected' if name == current else ''}>{esc(name)}</option>"
        for name in lists
    )
    out = (
        f"<div class='field'><label for='{esc(id_)}'>List</label>"
        f"<select id='{esc(id_)}' name='list'{f}>{options}</select></div>"
    )
    return out + (or_new_list_html(id_, f) if new else "")


def or_new_list_html(id_: str, attrs: str = "") -> str:
    return (
        f"<div class='field'><label for='{esc(id_)}-new'>Or a new list</label>"
        f"<input id='{esc(id_)}-new' name='new_list' maxlength='{MAX_LIST_NAME}' autocomplete='off' "
        f"placeholder='Name'{attrs}></div>"
    )


def new_list_html(id_: str) -> str:
    return (
        f"<div class='field'><label for='{esc(id_)}'>Name</label><input id='{esc(id_)}' name='name' "
        f"maxlength='{MAX_LIST_NAME}' autocomplete='off' required></div>"
        f"<p class='ui-hint'>{NEW_LIST_HINT}</p>"
    )


def rename_list_html(id_: str, name: str) -> str:
    return (
        f"<div class='field'><label for='{esc(id_)}'>New name</label><input id='{esc(id_)}' name='new_name' "
        f"maxlength='{MAX_LIST_NAME}' value='{esc(name)}' autocomplete='off' required></div>"
    )


def card_row(
    v: dict[str, Any],
    uid: str | None,
    csrf_in: str,
    today: str,
    *,
    query: Query,
    lists: list[str] | None = None,
) -> str:
    wid = v["watch_id"]
    name = v["name"]
    shown = shown_name(name)
    alerts = v.get("alerts") or {}
    cur = v.get("currency") or "usd"
    typed = v.get("typed") or alert_form(v)
    fields = alert_fields_html(
        {k: typed.get(k, "") for k in ALERT_KINDS}, suffix=wid, currency=v.get("currency") or ""
    )
    on = " " + ui.label("On", "plain", "tag") if alerts else ""
    added = v.get("added_price")
    added_line = (
        f"<p class='ui-hint'>Added at {esc(money(added, v.get('added_currency') or cur))}.</p>"
        if added is not None
        else ""
    )
    details = _wx_chart(
        v,
        today,
        shown,
        "Price, last 30 days",
        extra=f" data-card='{esc(name)}' data-watch='{esc(wid)}' data-currency='{esc(cur)}'",
    ) + (
        f"<form method='post' class='wx-alert'>{csrf_in}<input type='hidden' name='action' value='alerts'>"
        f"<input type='hidden' name='watch_id' value='{esc(wid)}'>"
        f"{page_read.field(alert_form(v))}<h3>Price alert{on}</h3>"
        f"<div class='af'>{fields}</div>{added_line}<p class='ui-hint'>{ALERT_HINT}</p>"
        f"<div class='af wl'>"
        f"{list_select_html(lists or [], typed.get('list') or '', id_=f'l-{wid}', new=False)}</div>"
        "<div class='ui-actions'><button class='btn-plain' type='submit'>Save price alert</button>"
        f"<a class='btn btn-plain' href='/cards?q={quote(name)}'>Open card</a>"
        f"<button class='btn-outline-danger' type='submit' form='rm-{esc(wid)}' "
        f"aria-label='Remove {esc(shown)} from your watchlist'>Remove</button></div></form>"
        f"<form method='post' id='rm-{esc(wid)}' class='rm'>{csrf_in}"
        "<input type='hidden' name='action' value='remove_card'>"
        f"<input type='hidden' name='watch_id' value='{esc(wid)}'></form>"
    )
    img = image_url(uid, "small") if uid else None
    printing = f"{(v.get('set') or '').upper()} {v.get('collector_number') or ''}".strip()
    title = (
        f"<a href='/cards?q={quote(name)}' class='wcard' data-card='{esc(name)}'"
        + (f" data-img='{esc(img)}'" if img else "")
        + (f" data-set='{esc(printing)}'" if printing else "")
        + f" data-finish='{esc(FINISH_WORDS.get(v.get('finish') or '', ''))}'"
        + (f" data-price='{v['price']}'" if cur == "usd" and v.get("price") is not None else "")
        + f">{esc(shown)}</a>"
    )
    return _row(
        key=wid,
        check=ui.check_cell("watch_id", wid, f"Select {shown}", form=BULK_FORM),
        thumb=_thumb(shown, uid),
        title=title,
        line=where_text(v),
        view=v,
        today=today,
        what=shown,
        alert=alert_label(v) + owned_label(v),
        is_open=query.open == wid,
        details=details,
        more_label=f"{shown}: chart and alert",
        query=query,
        attrs=f" data-list='{esc(v['list'])}'" if v.get("list") else "",
    )


def deck_row(v: dict[str, Any], csrf_in: str, today: str, *, query: Query) -> str:
    did = str(v["deck_id"])
    name = v.get("name") or "Unnamed deck"
    read = ""
    if v.get("refreshed_at"):
        read = f"Read again once a day; last read {ui.when_text(v['refreshed_at'])}."
    details = _wx_chart(
        v,
        today,
        f"Value of {name}",
        "Value, last 30 days",
        extra=f" data-deck='{esc(did)}' data-currency='usd'",
    ) + (
        "<div class='wx-alert'><h3>This deck</h3>"
        + (f"<p class='ui-hint'>{esc(read)}</p>" if read else "")
        + "<div class='ui-actions'>"
        f"<a class='btn btn-plain' href='/decks/{esc(did)}'>Open deck</a>"
        f"<form method='post' class='rm'>{csrf_in}<input type='hidden' name='action' value='remove_deck'>"
        f"<input type='hidden' name='deck_id' value='{esc(did)}'>"
        "<button class='btn-outline-danger' type='submit' "
        f"aria-label='Remove {esc(name)} from your watchlist'>"
        "Remove</button></form></div></div>"
    )
    return _row(
        key=f"d{did}",
        check=ui.check_cell("deck_id", did, f"Select {name}", form=BULK_FORM),
        thumb=_thumb(name, None, deck=True),
        title=f"<a href='/decks/{esc(did)}'>{esc(name)}</a>",
        line=f"{plural(v.get('cards') or 0, 'card')} · Scryfall prices",
        view=v,
        today=today,
        what=f"Value of {name}",
        alert="",
        is_open=query.open == f"d{did}",
        details=details,
        more_label=f"{name}: chart",
        query=query,
        price_word="Value",
    )


def in_chip(v: dict[str, Any], chip: str) -> bool:
    if chip == "":
        return True
    if chip == "alert":
        return bool(v.get("alerts"))
    if chip == "up" or chip == "down":
        moved = v.get("change_7d_pct")
        if moved is None:
            moved = v.get("change_1d_pct")
        return moved is not None and (moved > 0 if chip == "up" else moved < 0)
    if chip == "decks":
        return False
    raise KeyError(chip)


def in_list(v: dict[str, Any], which: str) -> bool:
    if not which:
        return True
    return (v.get("list") or NO_LIST) == ("" if which == "-" else which)


def shown_cards(cards: list[dict[str, Any]], query: Query) -> list[dict[str, Any]]:
    q = query.q.casefold()
    out = [
        v
        for v in cards
        if in_chip(v, query.show)
        and in_list(v, query.list)
        and (not q or q in str(v.get("name") or "").casefold())
        and (not query.finish or v.get("finish") == query.finish)
    ]
    list_keys: dict[str, tuple] = {}

    def by(v: dict[str, Any]) -> tuple:
        lst = v.get("list") or ""
        lk = list_keys.get(lst)
        if lk is None:
            lk = list_keys[lst] = (not lst, natural_key(lst))
        if query.sort == "price":
            mid: float = -(v.get("price") or 0)
        elif query.sort in ("d1", "d7", "d30"):
            mid = -abs(v.get(f"change_{query.sort[1:]}d_pct") or 0)
        else:
            mid = 0
        return (lk, mid, natural_key(v.get("name")), v.get("set") or "", v.get("finish") or "")

    out.sort(key=by)
    return out


def shown_decks(decks: list[dict[str, Any]], query: Query | None = None) -> list[dict[str, Any]]:
    q = (query.q.casefold() if query else "") or ""
    out = [d for d in decks if not q or q in str(d.get("name") or "").casefold()]
    return sorted(out, key=lambda d: (natural_key(d.get("name")), str(d.get("deck_id") or "")))


def due_line(v: dict[str, Any]) -> str:
    alerts = v.get("alerts") or {}
    name = shown_name(v["name"])
    price, cur = v.get("price"), v.get("currency") or "usd"
    if price is None:
        return ""
    if alerts.get("below") is not None and price < alerts["below"]:
        return f"{name} is below your {money(alerts['below'], cur)}"
    if alerts.get("above") is not None and price > alerts["above"]:
        return f"{name} is above your {money(alerts['above'], cur)}"
    added = v.get("added_price")
    if added is not None and alerts.get("drop") is not None and price <= added * (1 - alerts["drop"] / 100):
        return f"{name} is {alerts['drop']:g}% below the {money(added, cur)} it was added at"
    if added is not None and alerts.get("rise") is not None and price >= added * (1 + alerts["rise"] / 100):
        return f"{name} is {alerts['rise']:g}% above the {money(added, cur)} it was added at"
    moved = v.get("change_1d_pct")
    if alerts.get("pct") is not None and moved is not None and abs(moved) >= alerts["pct"]:
        return f"{name} moved {abs(moved):g}% in a day"
    return ""


def status_line(data: dict[str, Any], *, checked: str, defaults_html: str = "") -> str:
    cards = data["cards"]
    parts = [f"Last check {checked}" if checked else "No price check yet"]
    moved = [v for v in cards if v.get("change_7d_pct")]
    if moved:
        top = max(moved, key=lambda v: abs(v["change_7d_pct"]))
        c = top["change_7d_pct"]
        parts.append(
            f"Biggest move, 7 days: {esc(shown_name(top['name']))} "
            f"<span class='dl {'up' if c > 0 else 'down'}'>"
            f"<span aria-hidden='true'>{'↑' if c > 0 else '↓'}</span>{abs(c):g}%</span>"
        )
    due = [d for d in (due_line(v) for v in cards if v.get("alerts")) if d]
    if due:
        parts.append(
            f"<a class='ui-cap' href='/watchlist?show=alert' title='{esc(due[0])}'>"
            f"{icon('tag')}{plural(len(due), 'price alert')} past</a>"
        )
    parts.append("Prices from Scryfall")
    if defaults_html:
        parts.append(defaults_html)
    return "<p class='w-status ui-dots'>" + "".join(f"<span>{p}</span>" for p in parts) + "</p>"


def _no_history(_views: list[dict[str, Any]]) -> None:
    return None


def group_head(
    name: str, rows: list[dict[str, Any]], *, csrf_in: str = "", query: Query | None = None
) -> str:
    usd = [v["price"] for v in rows if v.get("price") is not None and v.get("currency") == "usd"]
    meta = plural(len(rows), "card") + (f" · {money(sum(usd))}" if usd else "")
    menu = ""
    if name:
        q = query or Query()
        items = "".join(
            f"<a href='{esc(q.href(box=box, list=name))}' data-icon='{ic}'{extra}>{icon(ic)}{text}</a>"
            for text, ic, box, extra in (
                ("Rename list…", "edit", "rename", ""),
                ("Delete list…", "trash", "delete", " class='danger'"),
            )
        )
        menu = (
            "<details class='dd rowmenu w-dd'><summary class='kebab' "
            f"aria-label='Menu for the list {esc(name)}' "
            f"title='Menu' aria-haspopup='menu'>{icon('more')}</summary>"
            f"<div class='menu'><div class='head'>{esc(name)}</div>{items}</div></details>"
        )
    check = (
        "<label class='chk'><input type='checkbox' class='w-grpsel' "
        f"aria-label='Select every card in {esc(list_word(name))}'></label>"
    )
    return (
        f"<div class='tr group wgrp' data-list='{esc(name)}'>{check}"
        f"<span class='gname'>{icon('folder')}<b>{esc(list_word(name))}</b></span>"
        f"<span class='meta'>{esc(meta)}</span>{menu}</div>"
    )


def card_rows_html(
    cards: list[dict[str, Any]],
    ids: dict[str, str | None],
    csrf_in: str,
    today: str,
    query: Query,
    card_history: Callable[[list[dict[str, Any]]], None],
    *,
    start: int = 0,
    lists: list[str] | None = None,
) -> tuple[Query, list[dict[str, Any]], str, str]:
    shown = shown_cards(cards, query)
    upto = max(PAGE, query.upto)
    if query.open and not query.open.startswith("d") and not query.q:
        at = next((i for i, v in enumerate(shown) if str(v["watch_id"]) == query.open), -1)
        if at >= upto:
            query = replace(query, q=str(shown[at]["name"]), upto=0)
            shown = shown_cards(cards, query)
    total = len(shown)
    page_rows = shown[start:upto]
    card_history(page_rows)
    named = any(v.get("list") for v in shown)
    last = shown[start - 1].get("list") if start and start <= len(shown) else None
    parts = []
    for v in page_rows:
        name = v.get("list") or NO_LIST
        if name != last and (named or query.list == "-"):
            parts.append(
                group_head(name, [x for x in shown if (x.get("list") or NO_LIST) == name], query=query)
            )
            last = name
        parts.append(card_row(v, ids.get(v["watch_id"]), csrf_in, today, query=query, lists=lists))
    if page_rows:
        body = "".join(parts)
    elif start:
        body = ""
    elif query.list and not any(in_list(v, query.list) for v in cards):
        name = list_word("" if query.list == "-" else query.list)
        body = (
            f"<p class='ui-empty'>No cards in “{esc(name)}” yet. Move cards here with a card's "
            "Move to list…, or tick several with Select.</p>"
        )
    elif cards:
        body = "<p class='ui-empty'>No cards match. Clear the search or the filters to see them all.</p>"
    else:
        body = "<p class='ui-empty'>No cards watched yet.</p>"
    end = min(upto, total)
    if end < total:
        pager = ui.load_more(
            query.href(upto=end + PAGE, open="") + f"#wr-{shown[end]['watch_id']}",
            text="Load more cards",
            shown=end,
            total=total,
        )
    elif total > PAGE:
        pager = ui.load_more("", done=f"All {total:,} cards shown.")
    else:
        pager = ""
    return query, shown, body, pager


def deck_rows_html(
    decks: list[dict[str, Any]],
    csrf_in: str,
    today: str,
    query: Query,
    deck_history: Callable[[list[dict[str, Any]]], None],
    *,
    start: int = 0,
) -> tuple[str, str]:
    decks = shown_decks(decks, query)
    dupto = max(PAGE, query.dupto)
    if query.open.startswith("d"):
        at = next((i for i, v in enumerate(decks) if f"d{v['deck_id']}" == query.open), -1)
        if at >= dupto:
            dupto = (at // PAGE + 1) * PAGE
    deck_rows = decks[start:dupto]
    deck_history(deck_rows)
    if deck_rows or start:
        body = "".join(deck_row(v, csrf_in, today, query=query) for v in deck_rows)
    else:
        body = "<p class='ui-empty'>No decks watched yet.</p>"
    end = min(dupto, len(decks))
    if end < len(decks):
        pager = ui.load_more(
            query.href(dupto=end + PAGE, open="") + f"#wr-d{decks[end]['deck_id']}",
            text="Load more decks",
            shown=end,
            total=len(decks),
        )
    elif len(decks) > PAGE:
        pager = ui.load_more("", done=f"All {len(decks):,} decks shown.")
    else:
        pager = ""
    return body, pager


def watchlist_fragment_html(
    data: dict[str, Any],
    ids: dict[str, str | None],
    csrf: str | None,
    query: Query,
    *,
    part: str,
    start: int,
    now: float | None = None,
    card_history: Callable[[list[dict[str, Any]]], None] = _no_history,
    deck_history: Callable[[list[dict[str, Any]]], None] = _no_history,
) -> str:
    now = time.time() if now is None else now
    today = time.strftime("%Y-%m-%d", time.gmtime(now))
    csrf_in = f"<input type='hidden' name='csrf' value='{esc(csrf or '')}'>{form_number()}"
    if part == "decks":
        rows, pager = deck_rows_html(data["decks"], csrf_in, today, query, deck_history, start=start)
    else:
        _q, _shown, rows, pager = card_rows_html(
            data["cards"],
            ids,
            csrf_in,
            today,
            query,
            card_history,
            start=start,
            lists=[x["name"] for x in data.get("lists") or []],
        )
    return f"<div class='w-rows' data-part='{esc(part)}'>{rows}</div>{pager}"


def _box(
    box_id: str,
    title: str,
    body: str,
    *,
    actions: list[str],
    query: Query,
    key: str,
) -> str:
    return ui.box(
        box_id,
        title,
        body,
        actions=actions,
        open=query.box == key,
        close_href=query.href(box="", list=query.list if query.list != "" else ""),
    )


def boxes_html(
    data: dict[str, Any],
    csrf_in: str,
    query: Query,
    *,
    defaults: dict[str, Any],
    kept: dict[str, Any],
) -> str:
    lim = data["limits"]
    lists = [x["name"] for x in data.get("lists") or []]
    fin = kept.get("finish") if kept.get("finish") in FINISH_WORDS else "nonfoil"
    default_words = alert_text(defaults, "usd") if defaults else "none"
    default_words = default_words[:1].lower() + default_words[1:]
    add = _box(
        "w-add",
        "Watch a card",
        "<form method='post' class='w-addrow' id='w-add-f'>"
        f"{csrf_in}<input type='hidden' name='action' value='add_card'>"
        "<div class='field'><label for='w-name'>Name</label><input id='w-name' name='name' "
        "maxlength='150' autocomplete='off' data-suggest='cards' required></div>"
        "<div class='w-two'><div class='field'><label for='w-set'>Set code (optional)</label>"
        "<input id='w-set' name='set_code' maxlength='6' autocomplete='off'></div>"
        "<div class='field'><label for='w-cn'>Collector number (optional)</label><input id='w-cn' name='cn' "
        "maxlength='10' autocomplete='off'></div></div>"
        "<div class='field'><label for='w-fin'>Finish</label><select id='w-fin' name='finish'>"
        + "".join(
            f"<option value='{k}'{' selected' if k == fin else ''}>{w}</option>"
            for k, w in FINISH_WORDS.items()
        )
        + "</select></div>"
        "<label class='check'><input type='checkbox' name='remember' value='1' checked>"
        "<span>Use this finish next time, here and in card menus</span></label>"
        + list_select_html(lists, query.list if query.list != "-" else "", id_="w-list")
        + f"<p class='ui-hint'>Price alert: {esc(default_words)} (your defaults). {CARD_HINT} "
        f"{search_hint(in_app())} "
        + (
            f"You may watch up to {lim['cards']:,} cards and {lim['decks']:,} decks."
            if lim.get("cards")
            else f"You may watch as many cards as you like and up to {lim['decks']:,} decks."
        )
        + "</p></form>",
        actions=[
            ui.box_button("Cancel", cancel=True),
            ui.box_button("Watch card", kind="primary", form="w-add-f"),
        ],
        query=query,
        key="add",
    )
    deck = _box(
        "w-deck",
        "Watch a deck",
        f"<form method='post' id='w-deck-f' aria-label='Watch a deck'>{csrf_in}"
        "<input type='hidden' name='action' value='add_deck'>"
        "<div class='field'><label for='w-deckref'>Archidekt link or deck ID</label>"
        "<input id='w-deckref' name='deck' maxlength='200' autocomplete='off' required></div>"
        f"<p class='ui-hint'>{DECK_HINT}</p></form>",
        actions=[
            ui.box_button("Cancel", cancel=True),
            ui.box_button("Watch deck", kind="primary", form="w-deck-f"),
        ],
        query=query,
        key="deck",
    )
    defaults_box = _box(
        "w-defaults",
        "Price alert defaults",
        f"<form method='post' class='wx-alert' id='w-defaults-f'>{csrf_in}"
        "<input type='hidden' name='action' value='defaults'>"
        f"{page_read.field(default_form(defaults))}"
        "<div class='af'>"
        f"{alert_fields_html(defaults, suffix='def', fields=DEFAULT_FIELDS)}</div>"
        f"<p class='ui-hint'>{OWN_CURRENCY_HINT}</p>"
        f"<p class='ui-hint'>{DEFAULTS_HINT} {ALERT_HINT}</p></form>",
        actions=[
            ui.box_button("Cancel", cancel=True),
            ui.box_button("Save defaults", kind="primary", form="w-defaults-f"),
        ],
        query=query,
        key="defaults",
    )
    newlist = _box(
        "w-newlist",
        "New list",
        f"<form method='post' id='w-newlist-f'>{csrf_in}"
        f"<input type='hidden' name='action' value='list_new'>{new_list_html('w-newname')}</form>",
        actions=[
            ui.box_button("Cancel", cancel=True),
            ui.box_button("Create list", kind="primary", form="w-newlist-f"),
        ],
        query=query,
        key="newlist",
    )
    which = query.list if query.list not in ("", "-") else ""
    rename = _box(
        "w-rename",
        "Rename list",
        f"<form method='post' id='w-rename-f'>{csrf_in}"
        "<input type='hidden' name='action' value='list_rename'>"
        f"<input type='hidden' name='name' value='{esc(which)}' data-list-name>"
        f"{rename_list_html('w-renamed', which)}</form>",
        actions=[
            ui.box_button("Cancel", cancel=True),
            ui.box_button("Rename", kind="primary", form="w-rename-f"),
        ],
        query=query,
        key="rename",
    )
    delete = _box(
        "w-delete",
        f"Delete “{which}”?",
        f"<form method='post' id='w-delete-f'>{csrf_in}"
        "<input type='hidden' name='action' value='list_delete'>"
        f"<input type='hidden' name='name' value='{esc(which)}' data-list-name>"
        "<p>Its cards stay on your watchlist, in no list.</p></form>",
        actions=[
            ui.box_button("Keep it", cancel=True),
            ui.box_button("Delete list", kind="danger-solid", form="w-delete-f"),
        ],
        query=query,
        key="delete",
    )
    bulk_alerts = _box(
        "w-alerts",
        "Price alert for the selected cards",
        f"<div class='wx-alert'><div class='af'>{alert_fields_html({}, suffix='bulk', form=BULK_FORM)}</div>"
        f"<p class='ui-hint'>{OWN_CURRENCY_HINT}</p>"
        f"<p class='ui-hint'>The same price alert on every selected card. {ALERT_HINT}</p></div>",
        actions=[
            ui.box_button("Cancel", cancel=True),
            ui.box_button("Save price alert", kind="primary", name="do", value="alerts", form=BULK_FORM),
        ],
        query=query,
        key="alerts",
    )
    move = _box(
        "w-move",
        "Move the selected cards to a list",
        f"<div class='w-addrow'>{list_select_html(lists, '', id_='w-move-list', form=BULK_FORM)}</div>",
        actions=[
            ui.box_button("Cancel", cancel=True),
            ui.box_button("Move", kind="primary", name="do", value="move", form=BULK_FORM),
        ],
        query=query,
        key="move",
    )
    stop = _box(
        "w-stop",
        "Stop watching the selected rows?",
        "<p><span data-stop-count>The selected rows</span> go from your watchlist with their price "
        "history. Your Binder and your decks are not touched.</p>",
        actions=[
            ui.box_button("Keep them", cancel=True),
            ui.box_button(
                "Stop watching",
                kind="danger-solid",
                name="do",
                value="remove",
                form=BULK_FORM,
                icon_name="eye-off",
            ),
        ],
        query=query,
        key="stop",
    )
    return add + deck + defaults_box + newlist + rename + delete + bulk_alerts + move + stop


def defaults_saved_words(follow: int) -> str:
    follow = min(follow, 10_000_000)
    if not follow:
        return DEFAULTS_SAVED
    who = f"{plural(follow, 'card')} that follow{'s' if follow == 1 else ''} them"
    return f"{DEFAULTS_SAVED[:-1]}, and to the {who}."


def stop_words(ok: str, said: dict[str, str] | None) -> str:
    said = said or {}
    if ok == "defaults_saved" and is_digits(said.get("n", "")):
        return defaults_saved_words(int(said["n"]))
    gone = int(said["gone"]) if is_digits(said.get("gone", "")) else 0
    if gone and ok in PART_NOTES and is_digits(said.get("n", "")):
        n = int(said["n"])
        return (
            f"{PART_NOTES[ok].format(n=plural(n, 'card'), are='is' if n == 1 else 'are')} "
            f"{plural(gone, 'card')} {'is' if gone == 1 else 'are'} no longer watched."
        )
    if ok not in ("removed", "rewatched"):
        return OK_NOTES[ok]
    tail = "no longer watched." if ok == "removed" else "watched again."
    if said.get("w"):
        names = [n for n in said["w"].split("\n") if n.strip()]
        return (
            f"{names_or_count(names)} {'are' if len(names) > 1 else 'is'} {tail}" if names else OK_NOTES[ok]
        )
    if is_digits(said.get("n", "")):
        n = int(said["n"])
        return f"1 card is {tail}" if n == 1 else f"{n} cards are {tail}"
    return OK_NOTES[ok]


def undo_form(ok: str, said: dict[str, str] | None, csrf_in: str) -> str:
    token = (said or {}).get("undo") or ""
    if ok not in ("removed", "rewatched", "deck_removed", "undone") or not re.fullmatch(
        r"[A-Za-z0-9_-]{16,64}", token
    ):
        return ""
    return (
        f" <form method='post' action='/watchlist' class='inline'>{csrf_in}"
        "<input type='hidden' name='action' value='rewatch'>"
        f"<input type='hidden' name='token' value='{esc(token)}'>"
        "<button type='submit' class='btn small'>Undo</button></form>"
    )


def watchlist_page_html(
    data: dict[str, Any],
    ids: dict[str, str | None],
    csrf: str | None,
    query: Query,
    *,
    ok: str = "",
    err: str = "",
    said: dict[str, str] | None = None,
    now: float | None = None,
    card_history: Callable[[list[dict[str, Any]]], None] = _no_history,
    deck_history: Callable[[list[dict[str, Any]]], None] = _no_history,
    defaults: dict[str, Any] | None = None,
    alert_defaults: dict[str, Any] | None = None,
) -> str:
    now = time.time() if now is None else now
    today = time.strftime("%Y-%m-%d", time.gmtime(now))
    csrf_in = (
        f"<input type='hidden' name='csrf' value='{esc(csrf or '')}'>{form_number()}"
        f"<input type='hidden' name='back' value='{esc(query.href())}'>"
    )
    notice = ""
    if ok in OK_NOTES:
        left_out = f" {esc(said['note'])}" if (said or {}).get("note") else ""
        notice = (
            f"<div class='notice ok' role='status'>{esc(stop_words(ok, said))}{left_out}"
            f"{undo_form(ok, said, csrf_in)}</div>"
        )
    if err:
        notice = f"<div class='notice error' role='alert'>{esc(err)}</div>"
    kept = defaults or {}
    alerts_default = alert_defaults if alert_defaults is not None else {}
    lists = [x["name"] for x in data.get("lists") or []]
    at = data["checked_daily_at_utc"]
    days = [v["day"] for v in data["cards"] + data["decks"] if v.get("day")]
    last = max(days) if days else ""
    moment = _check_moment(last, at) if last else None
    checked = ui.when(min(moment, int(now)), now=now) if moment is not None else ""
    cards = data["cards"]
    query, _shown, body, pager = card_rows_html(cards, ids, csrf_in, today, query, card_history, lists=lists)
    listed = [v for v in cards if in_list(v, query.list)]
    decks = data["decks"]
    chips = ui.chips(
        [
            ui.Chip(
                word,
                sum(1 for v in listed if in_chip(v, key)) + (len(decks) if key in ("", "decks") else 0),
                query.href(show=key, upto=0),
                key == query.show,
            )
            for key, word in CHIPS
        ]
    )
    keep = "".join(
        f"<input type='hidden' name='{k}' value='{esc(v)}'>"
        for k, v in (("show", query.show), ("list", query.list))
        if v
    )
    tools = (
        f"<form class='ui-tools w-top' role='search' method='get' action='/watchlist'>{keep}"
        + ui.search_field(
            "q", label="Search your watchlist", value=query.q, placeholder="Search|", cls="search"
        )
        + "<button type='button' class='btn-plain w-select' aria-pressed='false' hidden>"
        f"{icon('check')}Select</button>"
        + "<span class='ui-fgrp'>"
        + ui.filter_select("sort", "Sort by", list(SORTS), query.sort).replace(
            "<span class='f'>", "<span class='f ui-sort'>", 1
        )
        + ui.filter_select("finish", "Finish", [("", "Any finish"), *FINISH_WORDS.items()], query.finish)
        + "</span>"
        + "<noscript><button type='submit' class='btn-plain'>Search</button></noscript></form>"
    )
    defaults_link = (
        f"<a class='ui-cap' href='{esc(query.href(box='defaults'))}' {ui.box_open_attr('w-defaults')}>"
        f"{icon('tag')}Price alert defaults</a>"
    )
    status = status_line(data, checked=checked, defaults_html=defaults_link)
    if query.list:
        back = ui.cap_link("Every list", query.href(list="", upto=0), icon_name="list")
        showing = list_word("" if query.list == "-" else query.list)
        status += f"<p class='w-status'>Showing {esc(showing)} · {back}</p>"
    bar = ui.selection_bar(
        "0 selected",
        [],
        label="Selected cards",
        hidden=True,
        cancel_cls="w-clear",
        more=[
            ui.menu_opener("Price alert…", query.href(box="alerts"), "w-alerts", icon_name="tag"),
            ui.menu_opener("Move to list…", query.href(box="move"), "w-move", icon_name="moveto"),
        ],
        end=[
            f"<a class='btn btn-outline-danger' href='{esc(query.href(box='stop'))}' "
            f"{ui.box_open_attr('w-stop')} aria-label='Stop watching' title='Stop watching'>"
            f"{icon('eye-off')}<span class='lbl'>Stop watching</span></a>"
        ],
    )
    bulk_form = (
        f"<form method='post' id='{BULK_FORM}' class='w-bulkform'>{ui.NO_ENTER}{csrf_in}"
        "<input type='hidden' name='action' value='bulk'></form>"
    )
    head = ui.table_header(
        [
            ui.Column(""),
            ui.Column(""),
            ui.Column("Card"),
            ui.Column("Price", "md-hide"),
            ui.Column("Change", "md-hide"),
            ui.Column("30 days", "md-hide"),
            ui.Column("Price alert", "md-hide"),
            ui.Column(""),
        ]
    )
    watch_card = (
        f"<a class='btn btn-plain' href='{esc(query.href(box='add'))}' {ui.box_open_attr('w-add')}>"
        f"{icon('plus')}Watch a card</a>"
    )
    new_list = (
        f"<a class='btn btn-plain' href='{esc(query.href(box='newlist'))}' {ui.box_open_attr('w-newlist')}>"
        f"{icon('plus')}New list</a>"
    )
    worth = [c["price"] for c in listed if c.get("price") is not None]
    card_list = (
        "<div id='w-cards' class='w-sec'>"
        + ui.list_head("Cards", len(listed), f"Together {money(sum(worth))} today" if worth else "")
        + f"<span class='w-secacts'>{new_list}{watch_card}"
        + f"{ui.card_size_control(cls='cardsize w-size')}</span></div>"
        + ui.table_open(TABLE_COLS, TABLE_MD, TABLE_SM, cls="w-t stk", label="Watched cards")
        + head
        + body
        + "</div>"
        + pager
    )
    deck_head = ui.table_header(
        [
            ui.Column(""),
            ui.Column(""),
            ui.Column("Deck"),
            ui.Column("Value", "md-hide"),
            ui.Column("Change", "md-hide"),
            ui.Column("30 days", "md-hide"),
            ui.Column("", "md-hide"),
            ui.Column(""),
        ]
    )
    deck_body, deck_pager = deck_rows_html(decks, csrf_in, today, query, deck_history)
    usd = [d["price"] for d in decks if d.get("price") is not None]
    watch_deck = (
        f"<a class='btn btn-plain' href='{esc(query.href(box='deck'))}' {ui.box_open_attr('w-deck')}>"
        f"{icon('plus')}Watch a deck</a>"
    )
    deck_list = (
        "<div id='w-decks' class='w-sec'>"
        + ui.list_head(DECKS_WORD, len(decks), f"Together {money(sum(usd))} today" if usd else "")
        + f"<span class='w-secacts'>{watch_deck}</span></div>"
        + ui.table_open(TABLE_COLS, TABLE_MD, TABLE_SM, cls="w-t stk", label="Watched decks")
        + deck_head
        + deck_body
        + "</div>"
        + deck_pager
    )
    only_decks = query.show == "decks"
    return (
        f"<div class='watch-page gb-dash{' decks-only' if only_decks else ''}'>"
        + ui.binder_head("/watchlist", "Binder: Watchlist", badges={"/watchlist": len(cards) + len(decks)})
        + notice
        + tools
        + chips
        + status
        + bar
        + bulk_form
        + ("" if only_decks else card_list)
        + deck_list
        + boxes_html(data, csrf_in, query, defaults=alerts_default, kept=kept)
        + "</div>"
    )


WATCH_PAGE_CSS = (
    PHONE_WIDGETS_CSS
    + """
@media (min-width:900px){.watch-page .w-t .chgs > .cv{display:flex}}
.watch-page .ui-tools.w-top{margin:0 0 .6rem}
.watch-page .w-top .btn,.watch-page .w-top button{margin:0;white-space:nowrap}
.watch-page .w-top .btn svg.i,.watch-page .w-top button svg.i{margin-right:.35rem}
.watch-page .w-top .w-select[aria-pressed=true]{background:var(--orange-tint);color:var(--orange-text);
  border-color:var(--orange-text)}
.watch-page .w-top .w-select:not([hidden]){display:inline-flex;align-items:center}
.watch-page .w-status{display:flex;flex-wrap:wrap;align-items:center;gap:.15rem .85rem;margin:0 0 .75rem;
  color:var(--text-muted);font-size:.9rem}
.watch-page .w-status .dl{font-size:inherit}
.watch-page .w-sec{display:flex;flex-wrap:wrap;align-items:center;justify-content:space-between;
  gap:.4rem .75rem;margin:1.5rem 0 .5rem}
.watch-page .w-sec .list-head{margin:0;flex:1000 1 auto}
.watch-page .w-secacts{display:inline-flex;flex-wrap:wrap;align-items:center;gap:.5rem;flex:1 0 auto}
.watch-page .w-secacts > .btn{flex:1 1 auto;width:11.5em;justify-content:center;min-width:0}
.watch-page .w-secacts{min-width:0;max-width:100%}
.watch-page .w-secacts :is(.ui-cap,.btn){white-space:nowrap;margin:0;max-width:100%}
.watch-page .w-secacts .btn{white-space:normal}
.watch-page .ui-empty{padding:1rem;margin:0;color:var(--text-muted)}
.watch-page .w-t{margin:0 0 .5rem}
.watch-page .w-t{--w-pic:48px}
html[data-card-size=l] .watch-page .w-t{--w-pic:65px}
.watch-page .w-t .thumb{display:flex;align-items:center;justify-content:center;width:48px;height:67px;
  border-radius:4px;overflow:hidden;background:var(--surface-2);font-size:.62rem;line-height:1.1;
  text-align:center;
  color:var(--text-muted);padding:2px;overflow-wrap:break-word}
.watch-page .w-t .thumb img{width:100%;height:100%;object-fit:cover}
.watch-page .w-t .thumb.deckart{height:48px}
.watch-page .w-t .title .t a{font-weight:700}
.watch-page .w-t .title .t a{overflow-wrap:anywhere}
.watch-page a.wcard{display:inline-flex;align-items:center;min-height:var(--ctl)}
.watch-page .w-t .title .deck{color:var(--text-muted);font-size:.86rem}
.watch-page .w-t .px{font-variant-numeric:tabular-nums;font-weight:700}
.watch-page .w-t .px small{display:block;font-weight:400;color:var(--text-muted);font-size:.8rem}
.watch-page .w-t .chgs > .cv{flex-direction:column;gap:.1rem}
.watch-page .w-t .chgs{font-size:.84rem;color:var(--text-muted)}
.watch-page .dl{font-weight:700;color:var(--text-muted);white-space:nowrap}
.watch-page .dl.up{color:var(--green-text)}
.watch-page .dl.down{color:var(--red-text)}
.watch-page .dl span{margin-right:.15rem}
.watch-page .w-t .sub{flex-wrap:wrap;gap:.2rem .5rem;align-items:center}
.watch-page .w-t .sub .kv{color:var(--text-muted);font-size:.84rem}
.watch-page .w-t .sub .chg{display:inline-flex;flex-wrap:wrap;align-items:baseline;gap:0 .3rem}
@media (min-width:900px){.watch-page .w-t .lbls > .cv{display:flex;flex-wrap:wrap;gap:.25rem}}
@media (min-width:900px){
  @container (max-width:72.2em){
    .watch-page .w-t .tr{grid-template-columns:var(--cols-md)}
    .watch-page .w-t .md-hide{display:none}
    .watch-page .w-t .chgs{font-size:1rem}
    .watch-page .w-t .px small{font-size:.84rem}
    .watch-page .w-t .sub{display:flex}
  }
}
@media (max-width:899.98px){
  .watch-page .w-t .chgs{font-size:1rem}
  .watch-page .w-t .px small{font-size:.84rem}
}
.watch-page .none{color:var(--text-muted);font-size:.86rem}
.watch-page .w-t .spark .tspark{display:block;width:100%;height:36px;color:var(--orange-text)}
.watch-page .tspark polyline,.watch-page .pcl polyline{fill:none;stroke:currentColor;stroke-width:2;
  stroke-linejoin:round;stroke-linecap:round}
.watch-page .w-t .act{display:inline-flex;align-items:center;gap:.4rem;flex-wrap:nowrap;white-space:nowrap}
.watch-page .w-t .act .more{min-height:var(--ctl);display:inline-flex;align-items:center;margin:0;
  padding:0 1rem;font-size:1rem}
.watch-page .w-t .tr.wgrp{grid-template-columns:var(--chk-col) minmax(0,1fr) auto auto}
.watch-page .w-t .wgrp .gname{display:inline-flex;align-items:center;gap:.4rem;min-width:0}
.watch-page .w-t .wgrp .gname svg.i{color:var(--orange-text);flex:none}
.watch-page .w-t .wgrp .gname b{overflow-wrap:break-word}
.watch-page .w-t .tr.wgrp > .meta{grid-column:3;grid-row:1;margin:0;white-space:normal}
.watch-page .w-t .tr.wgrp > .meta:last-child{grid-column:3 / -1}
.watch-page .w-t .tr.wgrp > .w-dd{grid-column:4;grid-row:1}
@media (max-width:599.98px){
  .watch-page .w-t .wgrp .meta{font-size:.84rem}
  .watch-page .w-top > .btn,.watch-page .w-top > button.w-select{flex:1 1 calc(50% - .5rem);
    justify-content:center;min-width:max-content}
  .watch-page .w-t .act{flex-wrap:wrap;justify-content:flex-end;min-width:0;white-space:normal}
  .watch-page .w-t .act .more{white-space:nowrap}
  .watch-page .w-t .act .more[aria-expanded=true] .chev{transform:rotate(90deg)}
  .watch-page .w-t .sub .dl{white-space:normal}
}
.watch-page .w-t,.watch-page .w-sec,.watch-page .ui-tools.w-top{container-type:inline-size}
@container (max-width:11em){
  .watch-page .w-top > .btn,.watch-page .w-top > button.w-select{flex:1 1 100%;min-width:0;
    white-space:normal} }
@container (max-width:25em) and (max-width:420.9px){
  .watch-page .w-t .tr:not(.group){grid-template-columns:var(--chk-col) var(--w-pic) minmax(0,1fr) auto}
  .watch-page .w-t .tr:not(.group) > .act{grid-column:4;grid-row:1;justify-self:end;gap:0}
}
@container (min-width:20.01em) and (min-width:311px) and (max-width:420.9px){
  .watch-page .w-t .tr:not(.group,.wgrp,.daygroup,.th){display:flex;flex-wrap:wrap}
  .watch-page .w-t .tr:not(.group,.wgrp,.daygroup,.th) > label.chk{flex:none}
  .watch-page .w-t .tr:not(.group,.wgrp,.daygroup,.th) > .thumb{flex:none}
  .watch-page .w-t .tr:not(.group,.wgrp,.daygroup,.th) > .title{flex:1 1 0;min-width:auto;
    max-width:calc(100% - 52px - var(--w-pic))}
  .watch-page .w-t .tr:not(.group,.wgrp,.daygroup,.th) > .act{margin-left:auto}
  .watch-page .w-t .title .t a{overflow-wrap:break-word}
}
@container (max-width:310.9px){
  .watch-page .w-t .tr:not(.group){grid-template-columns:var(--chk-col) var(--w-pic) minmax(0,1fr)}
  .watch-page .w-t .tr:not(.group) > .act{grid-column:3;grid-row:2;justify-self:end;margin:0}
  .watch-page .w-t .tr:not(.group) > .act:has(> .kebab, > .w-dd){flex-direction:row}
}
@container (max-width:20em){
  .watch-page .w-top .f{flex:1 1 100%}
  .watch-page .w-top > .btn,.watch-page .w-top > button.w-select{flex:1 1 100%;justify-content:center}
  .watch-page .w-t .tr:not(.group){grid-template-columns:var(--chk-col) var(--w-pic) minmax(0,1fr)}
  .watch-page .w-t .tr:not(.group) > .act{grid-column:3;grid-row:2;justify-self:end}
  .watch-page .w-t .tr:not(.group) > .act:has(> .kebab, > .w-dd){flex-direction:row}
  .watch-page .w-t .tr:not(.group):has(> label.chk){grid-template-columns:var(--w-pic) minmax(0,1fr);
    grid-template-rows:auto 1fr}
  .watch-page .w-t .tr:not(.group):has(> label.chk) > label.chk{grid-column:1;grid-row:2;justify-self:center;
    align-self:start;margin-top:0;margin-bottom:0}
  .watch-page .w-t .tr:not(.group):has(> label.chk) > .thumb{grid-column:1;grid-row:1}
  .watch-page .w-t .tr:not(.group):has(> label.chk) > .title{grid-column:2;grid-row:1 / span 2}
  .watch-page .w-t .tr:not(.group):has(> label.chk) > .act{grid-column:2;grid-row:3}
  .watch-page .w-t .tr.wgrp{grid-template-columns:var(--chk-col) minmax(0,1fr) auto}
  .watch-page .w-t .tr.wgrp > .gname{grid-column:2 / -1}
  .watch-page .w-t .tr.wgrp > .meta.meta{grid-column:2;grid-row:2}
  .watch-page .w-t .tr.wgrp > .meta:last-child{grid-column:2 / -1}
  .watch-page .w-t .tr.wgrp > .w-dd{grid-column:3;grid-row:2;margin-left:-.7rem}
}
.watch-page .w-dd > summary.kebab{margin:-.45rem 0 -.45rem -.65rem}
.watch-page .w-dd .menu{min-width:12rem}
.watch-page .w-size{display:flex;flex-wrap:wrap;align-items:center;justify-content:flex-end;gap:.5rem;
  margin:0;max-width:100%}
.watch-page .w-size .sizeseg{max-width:100%}
.watch-page .w-secacts > .w-size{flex:1 1 auto;justify-content:flex-end}
.watch-page .w-secacts > .w-size .sizeseg{display:flex;flex:1 1 auto}
.watch-page .w-secacts > .w-size .sizeseg > button{flex:1 1 0;justify-content:center}
@container (max-width:37.4em){
  .watch-page .w-secacts > .w-size > .sizeseg{flex:1 1 auto !important;width:auto !important}
  .watch-page .w-secacts > .w-size > .sizeseg > button{flex:1 1 0 !important} }
.watch-page .w-size .lbl{color:var(--text-muted);font-size:.9rem}
.watch-page .w-bulkform{display:none}
.watch-page .w-t .sub .ui-lbl{flex:none}
.watch-page .ui-bar .btn,.watch-page .ui-bar button{display:inline-flex;align-items:center;gap:.35rem}
.watch-page .wx{display:grid;grid-template-columns:minmax(0,3fr) minmax(0,2fr);gap:.75rem 1.5rem;
  padding:.75rem 1rem 1rem;border-bottom:1px solid var(--border-soft)}
.watch-page .wx[hidden]{display:none}
.watch-page .wx-chg{grid-column:1 / -1;display:none;flex-wrap:wrap;gap:.25rem 1rem;margin:0;font-size:.88rem;
  color:var(--text-muted)}
@media (max-width:899.98px){.watch-page .wx{grid-template-columns:minmax(0,1fr)}
  .watch-page .wx-chg{display:flex}}
.watch-page .wx h3{margin:0}
.watch-page .wx-h{display:flex;flex-wrap:wrap;align-items:center;justify-content:space-between;
  gap:.4rem .75rem;
  margin:0 0 .5rem}
.watch-page .pc{display:grid;grid-template-columns:auto minmax(max-content,1fr);grid-template-rows:10rem auto;
  gap:.2rem .5rem}
.watch-page .pc-y{display:flex;flex-direction:column;justify-content:space-between;font-size:.8rem;
  color:var(--text-muted);text-align:right;font-variant-numeric:tabular-nums}
.watch-page .pcl{width:0;min-width:100%;height:100%;color:var(--orange-text);
  border-left:1px solid var(--border-soft);
  border-bottom:1px solid var(--border-soft)}
.watch-page .pc-x{grid-column:2;display:flex;justify-content:space-between;font-size:.8rem;
  color:var(--text-muted)}
.watch-page .pc-x{gap:0 .75rem;white-space:nowrap}
.watch-page .wx .tbl{overflow:auto;max-height:16rem;max-width:100%}
.watch-page .wx table{border-collapse:collapse;font-size:.86rem;font-variant-numeric:tabular-nums}
.watch-page .wx th,.watch-page .wx td{padding:.25rem .6rem;border-bottom:1px solid var(--border-soft);
  text-align:right}
.watch-page .wx th[scope=row],.watch-page .wx thead th:first-child{text-align:left}
.watch-page .w-t .thumb > .ph.tiny{visibility:hidden}
.watch-page .wx-alert{margin:0;min-width:0}
.watch-page .wx-alert h3{display:flex;align-items:center;gap:.5rem;margin:0 0 .4rem}
.watch-page .wx-alert .af{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,10rem),1fr));
  gap:.6rem .75rem;align-items:end}
.watch-page .wx-alert .af > .field.field{margin:0}
.watch-page .wx-alert .af .ui-unit input{width:100%;margin:0}
.watch-page .wx-alert .af.wl{margin-top:.5rem}
.watch-page .wx .ui-actions{display:flex;flex-wrap:wrap;gap:.5rem;margin:.5rem 0 0}
.watch-page .wx .ui-actions > *{margin:0}
.watch-page .wx form.rm{margin:0;display:contents}
.watch-page .ui-box .ui-hint{margin:.5rem 0 0}
.mtgbox .body .af + p{margin-top:.75rem}
.h-mouse{display:none}
@media (hover:hover) and (pointer:fine){.h-mouse{display:inline}.h-touch{display:none}}
.w-two{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,10rem),1fr));gap:0 12px;
  align-items:end}
.mtgbox .body .w-two .field + .field{margin-top:0}
.mtgbox .body :is(.field + .w-two,.w-two + .field){margin-top:.75rem}
@media (min-width:600px){ .watch-page .ui-tools.w-top .search{flex-basis:12rem} }
"""
    + stack_css(
        ".w-t",
        72.2,
        46,
        38,
        extra="""
  .w-t.stk.stk.stk > .tr:not(.group,.wgrp,.daygroup) > .title{min-width:auto;max-width:100%}
  .watch-page .w-t.stk .title .t a{overflow-wrap:break-word}
  .watch-page .w-t.stk .chgs{font-size:1rem}""",
    )
)
