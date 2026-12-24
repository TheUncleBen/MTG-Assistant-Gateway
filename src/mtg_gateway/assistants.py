from __future__ import annotations

import hashlib
import html
import logging
from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import quote, urlsplit

from . import account_hub, modes, ui
from .theme import icon

PAGE = "/account/assistants"
DEFAULT_PAGE = f"{PAGE}/default"
NOT_ASSISTANTS = ("__browser__", "__admin__")
BRAND_NAMES = {"claude": "Claude", "openai": "ChatGPT"}
BRAND_SLUGS = {"claude": "claude", "openai": "chatgpt"}
BRAND_HOSTS = {"claude": "claude.ai", "openai": "chatgpt.com"}
LOOPBACK = ("localhost", "127.0.0.1", "::1")
LOCAL_WORDS = "Runs on this computer (localhost)"
APP_PREFIX = "app:"
NEW_DAYS = 7
NONE_YET = "No assistant is connected to your account yet."


def _host(url: str) -> str:
    try:
        return (urlsplit(url).hostname or "").casefold()
    except ValueError:
        return ""


def is_local(redirects: Iterable[str]) -> bool:
    hosts = [_host(u) for u in redirects]
    return bool(hosts) and all(h in LOOPBACK for h in hosts)


KNOWN_CALLBACKS = {
    "claude": (("claude.ai", "/api/mcp/auth_callback"), ("claude.com", "/api/mcp/auth_callback")),
    "openai": (("chatgpt.com", "/connector_platform_oauth_redirect"),),
}


def callback_brand(url: str) -> str | None:
    try:
        p = urlsplit(url)
        port = p.port
    except ValueError:
        return None
    if p.scheme != "https" or port is not None or p.username or p.password or p.query or p.fragment:
        return None
    if "#" in url or "?" in url:
        return None
    found = ((p.hostname or "").casefold(), p.path)
    return next((brand for brand, known in KNOWN_CALLBACKS.items() if found in known), None)


def key_of(client_id: str, redirects: list[str]) -> str:
    brands = {callback_brand(u) for u in redirects}
    if len(brands) == 1 and None not in brands:
        brand = brands.pop()
        if brand in BRAND_NAMES:
            return brand
    return APP_PREFIX + client_id


def slug_of(key: str) -> str:
    if key in BRAND_SLUGS:
        return BRAND_SLUGS[key]
    return "app-" + hashlib.sha256(key.encode("utf-8")).hexdigest()[:16]


def assistant_key(db: Any, client_id: str | None) -> str | None:
    if not client_id or client_id in NOT_ASSISTANTS:
        return None
    return key_of(client_id, db.client_redirects(client_id))


def chosen_mode(db: Any, sub: str, client_id: str | None) -> str | None:
    key = assistant_key(db, client_id)
    if key is None:
        return None
    mode = db.assistant_mode(sub, key)
    return mode if modes.valid_mode(mode) else None


def note_sign_in(db: Any, sub: str, client_id: str, family: str | None = None) -> None:
    key = assistant_key(db, client_id)
    if key is None:
        return
    new_row = db.note_assistant(sub, key, client_id)
    if not (new_row if family is None else not db.family_known(family)):
        return
    hook = getattr(db, "on_new_assistant", None)
    if hook is not None:
        try:
            hook(sub, key, family or "")
        except Exception:
            logging.getLogger(__name__).exception("new assistant alert failed")


def alert_ukey(key: str, family: str = "") -> str:
    return f"{alert_prefix(key)}{hashlib.sha256(family.encode()).hexdigest()[:16]}"


def alert_prefix(key: str) -> str:
    return f"assistant-{hashlib.sha256(key.encode()).hexdigest()[:16]}-"


@dataclass
class Assistant:
    key: str
    name: str
    brand: str | None
    local: bool
    hosts: list[str]
    client_ids: list[str] = field(default_factory=list)
    last_used: int = 0
    mode: str | None = None
    first_seen: int = 0
    opened: int | None = None
    names: list[str] = field(default_factory=list)

    @property
    def slug(self) -> str:
        return slug_of(self.key)

    @property
    def href(self) -> str:
        return f"{PAGE}/{self.slug}"

    @property
    def where(self) -> str:
        if self.local:
            return LOCAL_WORDS
        return host_words(self.hosts) or "no address"

    @property
    def identified_by(self) -> str:
        if self.local:
            return "localhost"
        return host_words(self.hosts) or "a name it chose for itself"

    @property
    def new(self) -> bool:
        return self.opened is None


def host_words(hosts: list[str]) -> str:
    if not hosts:
        return ""
    return " and ".join(hosts) if len(hosts) < 3 else ", ".join(hosts[:-1]) + " and " + hosts[-1]


def connected(db: Any, sub: str) -> list[Assistant]:
    rows = db.assistant_modes(sub)
    out: dict[str, Assistant] = {}
    for app in db.user_clients(sub):
        cid = app["client_id"]
        if cid in NOT_ASSISTANTS:
            continue
        redirects = db.client_redirects(cid)
        key = key_of(cid, redirects)
        a = out.get(key)
        if a is None:
            brand = key if key in BRAND_NAMES else None
            local = is_local(redirects)
            row = rows.get(key) or {}
            mode = row.get("mode")
            a = out[key] = Assistant(
                key=key,
                name=BRAND_NAMES[brand] if brand else ui.app_name(app.get("name")),
                brand=brand,
                local=local,
                hosts=[],
                mode=mode if modes.valid_mode(mode) else None,
                first_seen=int(row.get("first_seen_at") or app.get("last_issued_at") or 0),
                opened=row.get("opened_at") if row else int(app.get("last_issued_at") or 0),
            )
        a.client_ids.append(cid)
        a.last_used = max(a.last_used, int(app.get("last_issued_at") or 0))
        if app.get("name"):
            a.names.append(str(app["name"]))
        url_id = cid.startswith("https://") and not redirects
        for h in [_host(cid)] if url_id else [_host(u) for u in redirects]:
            if h and h not in a.hosts:
                a.hosts.append(h)
    for a in out.values():
        if a.brand:
            main = BRAND_HOSTS[a.brand]
            a.hosts = [main] if main in a.hosts else sorted(a.hosts)[:1]
        elif not a.local:
            a.hosts.sort()
    return sorted(out.values(), key=lambda a: -a.last_used)


def find(db: Any, sub: str, slug: str) -> Assistant | None:
    return next((a for a in connected(db, sub) if a.slug == slug), None)


def logo(a: Assistant, *, big: bool = False) -> str:
    cls = "alogo big" if big else "alogo"
    if a.brand == "claude":
        return f"<span class='{cls}'><img src='{ui.CLAUDE_LOGO}' alt='' width='28' height='28'></span>"
    if a.brand == "openai":
        size = "alt='' width='28' height='28'"
        return (
            f"<span class='{cls} oa'><img class='on-light' src='{ui.OPENAI_LOGO_LIGHT}' {size}>"
            f"<img class='on-dark' src='{ui.OPENAI_LOGO_DARK}' {size}></span>"
        )
    return f"<span class='{cls} term'>{icon('terminal' if a.local else 'app')}</span>"


def mode_label(mode: str) -> str:
    return modes.MODE_LABELS.get(mode, modes.MODE_LABELS[modes.DEFAULT_MODE])


def waiting_from(state: Any, sub: str, a: Assistant) -> int:
    ids = set(a.client_ids)
    rows = state.db.list_proposals(sub, states=("pending",), limit=500)
    return sum(1 for r in rows if r.get("created_by_client") in ids)


def proposals_href(a: Assistant) -> str:
    name = a.names[0] if a.names else ""
    return f"/proposals?from={quote(name.strip().casefold(), safe='')}" if name else "/proposals"


def _row(label: str, ic: str, value: str = "", href: str = "", *, chev: bool = True) -> str:
    val = ui.row_value(value)
    inner = f"{icon(ic)}<span class='lbl'>{html.escape(label)}</span>{val}"
    if href:
        ch = f"<span class='ch'>{icon('chev')}</span>" if chev else ""
        return f"<a class='yrow' href='{html.escape(href)}'>{inner}{ch}</a>"
    return f"<div class='yrow'>{inner}</div>"


def _group(title: str, rows: list[str], foot: str = "", *, gid: str = "") -> str:
    t = f"<h2 class='ui-group'>{html.escape(title)}</h2>" if title else ""
    f = f"<p class='yfoot'>{foot}</p>" if foot else ""
    i = f" id='{gid}'" if gid else ""
    return f"<section class='ygrp'{i}>{t}<div class='rows'>{''.join(rows)}</div>{f}</section>"


def _app_row(a: Assistant, default: str) -> str:
    new = " <span class='ui-lbl orange'>New</span>" if a.new else ""
    mode = mode_label(a.mode) if a.mode else mode_label(default)
    used = ui.when_text(a.last_used)
    return (
        f"<a class='yrow app' href='{a.href}'>{logo(a)}<span class='lbl'><span class='nm'>"
        f"{html.escape(a.name)}{new}</span><span class='sb'>{html.escape(a.where)}"
        f"{f' · last used {html.escape(used)}' if used else ''}</span></span>"
        + ui.row_value(mode)
        + f"<span class='ch'>{icon('chev')}</span></a>"
    )


def list_html(
    db: Any, sub: str, default: str, csrf_in: str, *, open_box: bool = False, back: str = "details"
) -> str:
    apps = connected(db, sub)
    g1 = _group(
        "",
        [_row("Default for new assistants", "shield", mode_label(default), DEFAULT_PAGE)],
        "A newly connected assistant starts with this; each one below can have its own.",
    )
    if apps:
        g2 = _group(
            "Connected",
            [_app_row(a, default) for a in apps],
            "How much each assistant may change on Archidekt without asking you first.",
        )
        all_box = ui.box(
            "discall",
            "Disconnect all assistants?",
            f"<form id='discallf' class='inbox' method='post' action='{PAGE}'>{csrf_in}"
            "<input type='hidden' name='action' value='disconnect_all'>"
            "<p>Every assistant connected to your account loses access at once, and the modes you "
            "chose for them are forgotten. Each one has to be connected and approved again.</p></form>",
            actions=[
                ui.box_button("Keep them", cancel=True),
                ui.box_button("Disconnect all", kind="danger-solid", form="discallf"),
            ],
            open=open_box,
            close_href=PAGE,
        )
        foot = (
            "<div class='ydisc'>"
            + ui.box_opener(
                "Disconnect all assistants",
                f"{PAGE}?disconnect_all=1",
                "discall",
                kind="danger",
                icon_name="x",
            )
            + f"</div>{all_box}"
        )
    else:
        g2 = (
            "<section class='ygrp'><h2 class='ui-group'>Connected</h2>"
            + ui.empty(
                NONE_YET.rstrip("."),
                "Connect Claude, ChatGPT or another assistant with Guided setup. Each one starts with "
                "your default.",
                action=ui.button_link("Guided setup", "/install"),
            )
            + "</section>"
        )
        foot = ""
    back_href, back_text = ("/account", "Account")
    return (
        account_hub.back_head(back_href, back_text, "Assistants")
        + f"<div class='yhub ylone'><div class='ycols'><div class='ycol'>{g1}</div>"
        f"<div class='ycol'>{g2}{foot}</div></div></div>"
    )


_SAVED = {
    "manual": "asks you every time",
    "semi": "applies low-risk changes without asking",
    "auto": "applies changes without asking",
}


def saved_text(a: Assistant, choice: str, default: str) -> str:
    if choice == "default":
        return f"Saved: “{a.name}” follows your default ({mode_label(default)})."
    return f"Saved: “{a.name}” {_SAVED[choice]}."


def loosens(before: str, after: str) -> bool:
    return modes.rank(after) > modes.rank(before)


def _choice(value: str, label: str, *, on: bool, allowed: bool) -> str:
    off = "" if allowed else " disabled"
    note = "" if allowed else "<small>Not allowed on this gateway</small>"
    return (
        f"<button class='yrow ychoice{' on' if on else ''}' name='mode' value='{value}' "
        f"aria-pressed='{'true' if on else 'false'}'{off}><span class='radio' aria-hidden='true'></span>"
        f"<span class='lbl'>{html.escape(label)}{note}</span></button>"
    )


def confirm_box(a: Assistant, mode: str, waiting: int, csrf_in: str, *, open: bool, post: str = "") -> str:
    name = html.escape(a.name)
    if mode == "auto":
        title = f"Let “{a.name}” apply changes without asking?"
        what = (
            "the changes it proposes to your Archidekt account itself, except the ones that always "
            "wait for you"
        )
    else:
        title = f"Let “{a.name}” apply low-risk changes without asking?"
        what = (
            "the low-risk changes it proposes to your Archidekt account itself; everything else "
            "still waits for you"
        )
    where = f" ({html.escape(a.identified_by)})"
    body = f"<p>“{name}”{where} could then apply {what}.</p>"
    if waiting:
        body += f"<p>Its {waiting} waiting change{'s' if waiting != 1 else ''} may then be applied by it.</p>"
    if a.local:
        body += (
            "<p>It runs on this computer, and anyone can give an app a well-known name that way. "
            "Allow it only if you started it yourself.</p>"
        )
    form = (
        f"<form id='pmf' class='inbox' method='post' action='{a.href}'>{csrf_in}"
        "<input type='hidden' name='action' value='mode'><input type='hidden' name='confirm' value='yes'>"
        f"<input type='hidden' name='mode' value='{html.escape(post or mode)}'>{body}</form>"
    )
    return ui.box(
        "pmode",
        title,
        form,
        actions=[
            ui.box_button("Cancel", cancel=True),
            ui.box_button(f"Allow for “{a.name}”", kind="primary", form="pmf", icon_name="check"),
        ],
        open=open,
        close_href=a.href,
    )


def app_html(
    state: Any,
    sub: str,
    a: Assistant,
    default: str,
    cap: str,
    csrf_in: str,
    *,
    confirm: str = "",
    confirm_default: bool = False,
    open_disconnect: bool = False,
) -> str:
    name = html.escape(a.name)
    new = " <span class='ui-lbl orange'>New</span>" if a.new else ""
    head = (
        f"<div class='yme'>{logo(a, big=True)}<span class='who'><b>{name}{new}</b>"
        f"<span class='sub'>{html.escape(a.where)} · connected "
        f"{html.escape(ui.when_text(a.first_seen) or 'just now')}</span></span></div>"
    )
    allowed = {m: modes.rank(m) <= modes.rank(cap) for m in modes.MODES}
    rows = [
        _choice(
            "default",
            f"Same as my default ({mode_label(default)})",
            on=a.mode is None,
            allowed=True,
        )
    ] + [_choice(m, modes.MODE_LABELS[m], on=a.mode == m, allowed=allowed[m]) for m in modes.MODES]
    g1 = (
        f"<form method='post' action='{a.href}' class='ychoices'>{csrf_in}"
        "<input type='hidden' name='action' value='mode'>"
        + _group(
            f"What {a.name} may do",
            rows,
            f"Only changes proposed by “{name}”. A tighter choice also covers its changes already waiting.",
        )
        + "</form>"
    )
    waiting = waiting_from(state, sub, a)
    g2 = _group(
        "This app",
        [
            _row("Identified by", "link", a.identified_by),
            _row("Last used", "clock", ui.when_text(a.last_used) or "never"),
            _row("Waiting changes", "proposals", str(waiting), proposals_href(a) if waiting else ""),
        ],
    )
    box_id = "disc"
    disc_box = ui.box(
        box_id,
        f"Disconnect “{a.name}”?",
        f"<form id='discf' class='inbox' method='post' action='{a.href}'>{csrf_in}"
        "<input type='hidden' name='action' value='disconnect'>"
        f"<p>“{name}” can no longer use your account, and the mode you chose for it is forgotten. "
        "To use it again, connect it again and approve it; it then starts with your default.</p></form>",
        actions=[
            ui.box_button("Keep it", cancel=True),
            ui.box_button("Disconnect", kind="danger-solid", form="discf"),
        ],
        open=open_disconnect,
        close_href=a.href,
    )
    disc = (
        "<div class='ydisc'>"
        + ui.box_opener(
            f"Disconnect “{a.name}”", f"{a.href}?disconnect=1", box_id, kind="danger", icon_name="x"
        )
        + f"</div>{disc_box}"
    )
    box = ""
    if confirm in ("semi", "auto"):
        post = "default" if confirm_default else ""
        box = confirm_box(a, confirm, waiting, csrf_in, open=True, post=post)
    return (
        account_hub.back_head(PAGE, "Assistants", a.name)
        + f"<div class='yhub ylone'>{head}<div class='ycols'><div class='ycol'>{g1}</div>"
        f"<div class='ycol'>{g2}{disc}</div></div></div>{box}"
    )


def home_notice(db: Any, sub: str, default: str, *, now: float, csrf: str = "") -> str:
    fresh = [a for a in connected(db, sub) if a.new and now - a.first_seen < NEW_DAYS * 86400]
    if not fresh:
        return ""
    a = max(fresh, key=lambda x: x.first_seen)
    mode = mode_label(a.mode) if a.mode else mode_label(default)
    uses = f"It uses: {mode}." if a.mode else f"It uses your default: {mode}."
    return (
        f"<div class='justin' role='status' data-dismissable>{logo(a)}"
        f"<span class='t'><b>“{html.escape(a.name)}” "
        f"connected {html.escape(ui.when_text(a.first_seen) or 'just now')}.</b> {html.escape(uses)}</span>"
        f"<a class='btn btn-plain named' href='{a.href}'>{ui.named(f'Change for “{a.name}”')}</a>"
        f"{dismiss_form(csrf, 'assistant', a.key, f'Dismiss the notice about “{a.name}”')}</div>"
    )


def dismiss_form(csrf: str, what: str, key: str, words: str) -> str:
    if not csrf:
        return ""
    return (
        "<form class='nx' method='post' action='/home/dismiss' data-dismiss>"
        f"<input type='hidden' name='csrf' value='{html.escape(csrf)}'>"
        f"<input type='hidden' name='what' value='{html.escape(what)}'>"
        f"<input type='hidden' name='key' value='{html.escape(key)}'>"
        f"<button type='submit' class='close icon-only' aria-label='{html.escape(words)}' "
        f"title='Dismiss'>×</button></form>"
    )


LOGO_CSS = """
.alogo{display:inline-flex;align-items:center;justify-content:center;width:28px;height:28px;flex:none}
.alogo img{width:28px;height:28px;object-fit:contain;display:block}
.alogo.oa img{width:42px;height:42px;margin:-7px}
.alogo img.on-light{display:none}
@media (prefers-color-scheme:light){
  :root:not([data-theme=dark]) .alogo img.on-light{display:block}
  :root:not([data-theme=dark]) .alogo img.on-dark{display:none} }
:root[data-theme=dark] .alogo img.on-light{display:none}
:root[data-theme=dark] .alogo img.on-dark{display:block}
:root[data-theme=light] .alogo img.on-light{display:block}
:root[data-theme=light] .alogo img.on-dark{display:none}
.alogo.term svg.i{width:max(26px,1.8571em);height:max(26px,1.8571em);color:var(--text-muted)}
"""

CSS = (
    LOGO_CSS
    + """
.ygrp .yfoot{margin:.45rem .9rem 0;font-size:.86rem;color:var(--text-muted);line-height:1.4}
.ygrp div.yrow{cursor:default}

.ygrp .yrow.app{padding-top:.55rem;padding-bottom:.55rem;min-height:64px}
.ygrp .yrow.app .lbl{display:flex;flex-direction:column;gap:.15rem;min-width:0}
.ygrp .yrow.app .lbl .nm{display:flex;align-items:center;flex-wrap:wrap;gap:.45rem;font-weight:600;
  overflow-wrap:anywhere}
.ygrp .yrow.app .lbl .sb{font-size:.86rem;color:var(--text-muted);line-height:1.35;overflow-wrap:break-word}
.ygrp .yrow.app .val{line-height:1.3}
@media (max-width:599.98px){ .ygrp .yrow.app .val{max-width:38%;font-size:.86rem} }

.ygrp .ychoice{min-height:50px}
.ygrp .ychoice .radio{width:22px;height:22px;flex:none;border-radius:50%;border:2px solid var(--text-muted);
  box-sizing:border-box}
.ygrp .ychoice.on .radio{border:6px solid var(--orange)}
.ygrp .ychoice.on .lbl{font-weight:700}
.ygrp .ychoice .lbl small{display:block;color:var(--text-muted);font-size:.86rem;font-weight:400}
.ygrp .ychoice[disabled]{cursor:not-allowed}
.ygrp .ychoice[disabled] .lbl{color:var(--text-muted)}
.ychoices{margin:0}

.yhub .yme .alogo.big{width:56px;height:56px;border-radius:50%;background:var(--surface-2)}
.yhub .yme .alogo.big img{width:40px;height:40px}
.yhub .yme .alogo.big.oa img{width:60px;height:60px;margin:-10px}
.yhub .yme .alogo.big.term svg.i{width:max(32px,2.2857em);height:max(32px,2.2857em)}
.yhub .yme b{display:flex;align-items:center;flex-wrap:wrap;gap:.5rem}

.ydisc{display:flex;flex-direction:column;align-items:stretch;margin:.5rem 0 1rem}
.ydisc form{display:flex;flex-direction:column;margin:0}
.ydisc .btn{display:flex;width:100%;margin:0;white-space:normal;text-align:center}

.yhub.ylone .ycols{grid-template-columns:minmax(0,1fr)}
.mtgbox .body form.inbox p{margin:0 0 .6rem;line-height:1.45}
"""
)

HOME_CSS = (
    LOGO_CSS
    + """
.justin{display:flex;align-items:center;gap:.7rem;flex-wrap:wrap;margin:0 0 1rem;padding:.6rem .9rem;
  border-radius:0 var(--radius,10px) var(--radius,10px) 0;border-left:4px solid var(--orange);
  background:var(--orange-tint);color:var(--text)}
.justin .alogo,.justin .alogo img{width:24px;height:24px}
.justin .alogo.oa img{width:36px;height:36px;margin:-6px}
.justin .alogo.term svg.i{width:max(22px,1.5714em);height:max(22px,1.5714em)}
.justin .t{flex:1 1 14rem;min-width:0;overflow-wrap:anywhere;line-height:1.35}
.justin .t b{font-weight:700}
.justin .btn{min-height:var(--ctl);white-space:normal;text-align:center}
@media (max-width:599.98px){ .justin .btn{flex:1 1 100%;justify-content:center} }

.justin{position:relative;padding-right:calc(.9rem + var(--ctl-icon))}
.justin form.nx{position:absolute;top:.25rem;right:.25rem;margin:0}
.justin form.nx .close{width:var(--ctl-icon);height:var(--ctl);min-height:var(--ctl);padding:0;border:0;
  border-radius:50%;
  background:transparent;color:var(--text-muted);font-size:1.4rem;line-height:1;box-shadow:none}
.justin form.nx .close:hover,.justin form.nx .close:focus-visible{background:var(--surface-2);
  color:var(--text)}
"""
)
