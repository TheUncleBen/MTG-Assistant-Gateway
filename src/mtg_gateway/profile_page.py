from __future__ import annotations

import asyncio
import re
import time
from types import SimpleNamespace
from typing import Any
from urllib.parse import parse_qs, quote, unquote

from starlette.requests import Request
from starlette.responses import JSONResponse, RedirectResponse, Response

from . import alerts_push, notify, page_read, profile, ui
from .busy import busy_json_response, outage
from .decks import DeckError, current_client
from .pages import (
    BROWSER_CLIENT_ID,
    TOO_BIG,
    _csrf,
    apply_own_press,
    browser_session,
    limited_form,
    login_redirect_here,
    read_limited,
    section_href,
)
from .theme import esc, icon, in_app

PROFILE_TTL = 30.0
COUNT_TTL = 60.0
LIST_TTL = 60.0
PROFILE_WAIT = 3.0
PICTURE_BODY_LIMIT = profile.AVATAR_MAX_BYTES + 16_000
HIST = "Each save keeps a copy of your old profile under History."
SAVED = "Saved on Archidekt."
NOTHING_CHANGED = "Nothing changed: your Archidekt profile already said that."
PICTURE_SAVED = "Picture saved on Archidekt and read back."
PICTURE_UNCONFIRMED = "Picture sent to Archidekt, but the read-back didn't confirm it."
UNCONFIRMED = (
    "Sent to Archidekt, but the read-back didn't confirm the change. "
    "See Technical details on the review page."
)
PROFILE_FORM_BYTES = 64_000
CARD_NOTICES = frozenset({"profile", "email", "defaults", "picture", "picture_unconfirmed"})
ON_ARCHIDEKT_URL = "https://archidekt.com/"
EMAIL_ROWS = (
    ("contactable", "Other members can contact me", "Lets members message you through Archidekt."),
    ("newsletter", "Archidekt's newsletter", "Occasional email about the site."),
    ("comment_emails", "Email me when someone comments", "On your decks and your forum posts."),
    ("site_notifications", "Archidekt alerts", "Shows Archidekt's alerts in the bell."),
)
PREF_ROWS: tuple[tuple[str, str, str, tuple[tuple[str, str], ...] | None], ...] = (
    (
        "deck_view",
        "Deck view",
        "",
        tuple((k, k.capitalize()) for k in profile.DECK_VIEWS),
    ),
    ("group_by", "Group by", "", tuple((profile.choice_key(w), w) for w, _v in profile.GROUP_BY_LABELS)),
    ("sort_by", "Sort by", "", tuple((profile.choice_key(w), w) for w, _v in profile.SORT_LABELS)),
    (
        "price_sources",
        "Price sources",
        "The deck page shows prices from these two shops, in this order.",
        tuple((profile.choice_key(w), w) for w, _v in profile.PRICE_SOURCE_LABELS),
    ),
    ("unique_search", "One printing per card", "Card search shows each card once.", None),
    (
        "use_default_categories",
        "Use my default categories",
        "Put cards into their default categories when added to a deck.",
        None,
    ),
    ("search_game", "Search game", "", (("paper", "Paper"), ("mtgo", "MTGO"), ("arena", "Arena"))),
    ("show_custom_uploads", "Show custom uploads", "Show other members' custom card pictures.", None),
)
KIND_WORDS = {
    "ForumThread": "Forum thread",
    "Global": "Forum",
    "Sticky": "Forum",
    "Features": "Forum",
    "Deck": "Deck",
    "DeckThread": "Deck",
    "DeckUserEditorLink": "Deck editor",
    "News": "Archidekt",
    "Profile": "Profile",
    "Contest": "Contest",
}
_DECK_URL = re.compile(r"https://archidekt\.com/decks/(\d+)$")
_THREAD_URL = re.compile(r"https://archidekt\.com/forum/thread/(\d+)$")
_USER_URL = re.compile(r"https://archidekt\.com/user/([^/?#]*[^/?#\d][^/?#]*)$")

CSS = """
.acc .pr-me{display:flex;align-items:center;gap:1rem;flex-wrap:wrap}
.acc .pr-me .big,.pr-box .big{width:88px;height:88px;border-radius:50%;background:var(--surface-3);
  display:grid;place-items:center;font-size:2.2rem;font-weight:900;flex:none;overflow:hidden;color:var(--text)}
@container (max-width:16.5em){
  .acc .pr-me .ui-actions,.acc .pr-me .ui-actions > *,.pr-box .ui-actions > *{flex:1 1 100%} }
.pr-box .big img{width:100%;height:100%;object-fit:cover;display:block}
.acc .pr-me .ui-actions{margin:0 0 0 auto}
.acc .ui-row label,.acc .ui-row .lab{font-weight:700}
.acc .ui-row .lab > label{margin:0}
.acc .ui-row .help{margin:.15rem 0 0}
.acc .ui-row.sw .ctl{justify-self:end}
.acc .ui-row.full{grid-template-columns:minmax(0,1fr)}
.acc .ui-row.full .ctl{grid-column:1;grid-row:auto}

.acc .ui-row.sw .switch{margin:0;justify-content:flex-end}
.acc .ui-row .ctl input[type=text]{width:100%}
.acc .ui-row .ctl form{margin:0;display:flex;align-items:center;gap:.5rem;flex-wrap:wrap}

.acc .ui-row .ctl form select:not(.msel-native),.acc .ui-row .ctl form .msel-btn{
  flex:1 1 8rem;width:auto;min-width:0;max-width:100%;margin:0}
.acc .pr-bio{min-height:7rem;width:100%;font:inherit;font-size:1rem;line-height:1.4;resize:vertical}
.acc .pr-hist{margin:.5rem 0 0}

.acc .ui-row.two{grid-template-rows:auto 1fr}
.acc .ui-row.two .lab,.acc .ui-row.two .help{align-self:start}
html body.app .acc #pr-f{display:grid;
  grid-template-columns:minmax(min-content,1fr) fit-content(100%);column-gap:1rem}
html body.app .acc #pr-f > *,html body.app .acc #pr-f > .pr-pic > *{grid-column:1 / -1;min-width:0}
html body.app .acc #pr-f > .pr-pic{display:contents}
html body.app .acc #pr-f > .pr-pic > .ctl{padding-bottom:.6rem}
html body.app .acc #pr-f > .pr-pic > .lab{grid-area:1 / 1;align-self:center;margin:0}
html body.app .acc #pr-f > .form-save{grid-area:1 / 2;margin:0;min-width:min-content}
html body.app .acc #pr-f:has(> .draft-note) > .form-save{grid-row:2}
html body.app .acc #pr-f:has(> .draft-note) > .pr-pic > .lab{grid-row:2}
@media (max-width:599.98px){html body.app .acc #pr-f .save-rest{position:absolute;width:1px;height:1px;
  overflow:hidden;clip-path:inset(50%)}}
html body.app .acc #pr-f > .form-save > button{position:relative;flex:0 1 auto;min-width:0;white-space:normal}
.acc .pr-two{display:grid;grid-template-columns:minmax(0,1fr);gap:6px}

.acc .pr-two > form{min-width:0}
.acc .pr-hist svg.i,.pr-box .pr-hist svg.i{width:max(15px,1.0714em);height:max(15px,1.0714em);
  vertical-align:-2px}
.acc .card .notice{margin:.5rem 0}
.pr-box .pr-me{display:flex;align-items:center;gap:1rem;flex-wrap:wrap;margin:.75rem 0}
.pr-box .pr-pick{position:relative;flex:1 1 12em;min-width:0}
@media (min-width:600px){.pr-box .pr-pick{flex:0 1 auto}}
@media (max-width:599.98px){.pr-box .pr-me{flex-wrap:nowrap;gap:.75rem}.pr-box .pr-pick{flex:1 1 0}
  .pr-box .pr-pick > .btn-plain{width:100%;justify-content:center}}
@media (scripting:none){.pr-box #pr-pick,.pr-box #pr-filename{display:none}
  .pr-box .pr-file.pr-file{position:static;width:100%;height:auto;opacity:1}}
.pr-box .pr-file{position:absolute;display:block;width:1px;height:1px;opacity:0;overflow:hidden}
.pr-box .pr-pick:has(#pr-file:focus-visible) > .btn-plain{outline:2px solid var(--focus);outline-offset:2px}
.pr-box .pr-name{color:var(--text-muted);font-size:.9rem;margin:.3rem 0 0;overflow-wrap:break-word}

@media (max-width:599.98px){.acc .ui-row{grid-template-columns:minmax(0,1fr)}
  .acc .ui-row.sw{grid-template-columns:minmax(0,1fr) auto;column-gap:min(1rem,14px)}
  .acc .ui-row.sw.name-over > .lab{grid-column:1 / -1;text-wrap:balance}
  .acc .ui-row.sw.name-over > .ctl{grid-row:2}
  .acc .ui-row.sw .ctl{grid-column:2;grid-row:1 / span 2;justify-self:end;align-self:start}}

.acc{container-type:inline-size}
"""
COLLECTION_CSS = """

.col-vis{display:flex;flex-wrap:wrap;align-items:center;gap:.4rem .75rem;margin:0 0 .75rem;
  padding:.5rem 1rem;border:1px solid var(--card-border);border-radius:var(--radius-panel);
  background:var(--surface)}
.col-vis .t{flex:999 1 auto;min-width:0;font-size:.95rem}

.col-vis > :is(.btn,form){flex:1 0 auto;margin:0;max-width:100%;justify-content:center}
.col-vis > form > button{width:100%}

.col-vis .t .muted{white-space:normal}
.col-vis{container-type:inline-size}

@container (min-width:19em) and (max-width:28em){
  .col-vis .t{flex:1 1 7em}
  .col-vis > :is(.btn,form){flex:0 0 auto} }
.col-vis .t b{white-space:nowrap}
.col-vis .t b svg.i{display:inline-block;vertical-align:.15em;margin:-.4em .1rem -.4em 0;
  width:max(16px,1.1429em);height:max(16px,1.1429em)}
.col-vis form{margin:0}
.col-vis .btn,.col-vis button{margin:0}
.col-vis .notice{flex:1 1 100%;margin:0}
.col-visbox .pr-hist svg.i{width:max(15px,1.0714em);height:max(15px,1.0714em);vertical-align:-2px}
"""


_PROFILE: dict[str, tuple[float, dict[str, Any]]] = {}
_COUNT: dict[str, tuple[float, int]] = {}
_LIST: dict[str, tuple[float, dict[str, Any]]] = {}
_LOCKS: dict[str, asyncio.Lock] = {}
_LAST_ERROR: dict[str, str] = {}
_LIST_GEN: dict[str, int] = {}


def forget(sub: str) -> None:
    _PROFILE.pop(sub, None)


def forget_list(sub: str, _path: str = "") -> None:
    _LIST.pop(sub, None)
    _LIST_GEN[sub] = _LIST_GEN.get(sub, 0) + 1
    if len(_LIST_GEN) > 10_000:
        _LIST_GEN.clear()


def forget_all(sub: str) -> None:
    for d in (_PROFILE, _COUNT, _LIST, _LAST_ERROR):
        d.pop(sub, None)


def _lock(sub: str) -> asyncio.Lock:
    return _LOCKS.setdefault(sub, asyncio.Lock())


PROFILE_WORDS = {"username": "the username", "bio": "the bio"}


async def read_profile(decks: Any, sub: str) -> dict[str, Any]:
    hit = _PROFILE.get(sub)
    if hit and hit[0] > time.monotonic():
        return hit[1]
    async with _lock(sub):
        hit = _PROFILE.get(sub)
        if hit and hit[0] > time.monotonic():
            return hit[1]
        now = await profile.read(decks, sub)
        _PROFILE[sub] = (time.monotonic() + PROFILE_TTL, now)
        return now


_READS: dict[str, asyncio.Task[Any]] = {}


def _settle(sub: str, task: asyncio.Task[Any]) -> None:
    if _READS.get(sub) is task:
        del _READS[sub]
    if not task.cancelled():
        task.exception()


async def profile_or_none(decks: Any, sub: str) -> dict[str, Any] | None:
    task = _READS.get(sub)
    if task is None:
        task = asyncio.ensure_future(read_profile(decks, sub))
        _READS[sub] = task
        task.add_done_callback(lambda t: _settle(sub, t))
    try:
        return await asyncio.wait_for(asyncio.shield(task), PROFILE_WAIT)
    except TimeoutError:
        return None
    except DeckError:
        return None


async def unseen_count(decks: Any, sub: str) -> int:
    hit = _COUNT.get(sub)
    if hit and hit[0] > time.monotonic():
        return hit[1]
    uid = profile.user_id(decks, sub)
    n = int(await decks._call(sub, lambda token, *_: decks.client.notification_count(token, uid)))
    _COUNT[sub] = (time.monotonic() + COUNT_TTL, n)
    return n


async def notification_list(decks: Any, sub: str) -> dict[str, Any]:
    from .decks import reloading

    hit = _LIST.get(sub)
    if hit and hit[0] > time.monotonic() and not reloading(("alerts", sub)):
        return hit[1]
    gen = _LIST_GEN.get(sub, 0)
    got = await profile.notifications(decks, sub)
    if _LIST_GEN.get(sub, 0) == gen:
        _LIST[sub] = (time.monotonic() + LIST_TTL, got)
    if notify.prefs(decks.db, sub)["ntfy_on"]:
        alerts_push.seen_in_bell(decks.db, sub, profile.user_id(decks, sub), got["notifications"])
    _COUNT[sub] = (time.monotonic() + COUNT_TTL, 0)
    return got


def _hist(what: str = HIST) -> str:
    return f"<p class='muted small pr-hist'>{icon('history')} {esc(what)}</p>"


def _hidden(csrf: str | None, stamp: str) -> str:
    return (
        f"<input type='hidden' name='csrf' value='{esc(csrf or '')}'>"
        f"<input type='hidden' name='shown' value='{esc(stamp)}'>"
    )


def _row(label_html: str, help_text: str, ctl_html: str, *, cls: str = "") -> str:
    h = f"<p class='help'>{esc(help_text)}</p>" if help_text else ""
    return (
        f"<div class='ui-row{(' ' + cls) if cls else ''}'><p class='lab'>{label_html}</p>{h}"
        f"<div class='ctl'>{ctl_html}</div></div>"
    )


def _switch_form(
    csrf_in: str, *, action: str, hidden: dict[str, str], name: str, label: str, on: bool
) -> str:
    hid = "".join(f"<input type='hidden' name='{esc(k)}' value='{esc(v)}'>" for k, v in hidden.items())
    fid = f"pr-{name}"
    return (
        f"<form method='post' action='/account/profile' data-saves>{csrf_in}"
        f"<input type='hidden' name='action' value='{esc(action)}'>{hid}"
        f"<input type='hidden' name='was' value='{'1' if on else '0'}'>"
        f"<label class='switch'><input id='{fid}' type='checkbox' name='on' value='1'"
        f"{' checked' if on else ''}>"
        f"<span class='track' aria-hidden='true'></span><span class='sr-only'>{esc(label)}</span></label>"
        "<noscript><button class='btn-plain inline'>Save</button></noscript></form>"
    )


def _select_form(
    csrf_in: str, *, name: str, label: str, choices: tuple[tuple[str, str], ...], cur: str | None
) -> str:
    fid = f"pr-{name}"
    opts = "".join(
        f"<option value='{esc(v)}'{' selected' if v == cur else ''}>{esc(w)}</option>" for v, w in choices
    )
    if cur is None:
        opts = "<option value='' selected disabled>Not set</option>" + opts
    return (
        f"<form method='post' action='/account/profile' data-saves>{csrf_in}"
        "<input type='hidden' name='action' value='preference'>"
        f"<input type='hidden' name='preference' value='{esc(name)}'>"
        f"<input type='hidden' name='was' value='{esc(cur or '')}'>"
        f"<select id='{fid}' name='value' aria-label='{esc(label)}'>{opts}</select>"
        "<noscript><button class='btn-plain inline'>Save</button></noscript></form>"
    )


def _initial(name: str) -> str:
    return (name.strip()[:1] or "?").upper()


def picture_box(csrf_in: str, username: str, *, open: bool, error: str = "") -> str:
    body = (
        "<p>Choose a JPEG or PNG up to 1 MB. The gateway checks the type and size, then sends it to "
        "Archidekt as your picture. Only you can do this, here on this page: an assistant can't change "
        "your picture.</p>"
        f"<form id='pr-pic-f' method='post' action='/account/picture' enctype='multipart/form-data'>{csrf_in}"
        "<div class='pr-me'><span class='big' id='pr-preview' aria-hidden='true'>"
        f"{esc(_initial(username))}</span>"
        "<div class='pr-pick'>"
        f"<button type='button' class='btn-plain' id='pr-pick'>{icon('image')} Choose a picture…</button>"
        "<input type='file' id='pr-file' name='picture' accept='image/jpeg,image/png' "
        "class='pr-file' aria-label='Picture'>"
        "<p class='pr-name' id='pr-filename'>No picture chosen yet</p>"
        "<noscript><p class='muted small'>Choose the file above, then press Use this picture.</p></noscript>"
        "</div></div>"
        + (
            f"<p class='notice error boxnote' id='pr-err' role='alert'>{esc(error)}</p>"
            if error
            else "<p class='notice error boxnote' id='pr-err' role='alert' hidden></p>"
        )
        + "</form>"
    )
    return ui.box(
        "picture",
        "Change your Archidekt profile picture",
        body,
        actions=[
            ui.box_button("Cancel", cancel=True),
            ui.box_button(
                "Use this picture",
                kind="primary",
                form="pr-pic-f",
                icon_name="check",
                attrs="id='pr-use' aria-describedby='pr-filename'",
            ),
        ],
        open=open,
        close_href=section_href("profile"),
        cls="pr-box",
    )


def account_cards(
    now: dict[str, Any] | None,
    csrf: str | None,
    *,
    stamp: str = "",
    ok: str = "",
    saved: str = "",
    error: str = "",
    error_in: str = "",
    values: dict[str, str] | None = None,
    open_box: str | None = None,
) -> str:
    return "".join(
        cards(
            now,
            csrf,
            stamp=stamp,
            ok=ok,
            saved=saved,
            error=error,
            error_in=error_in,
            values=values,
            open_box=open_box,
        ).values()
    )


def cards(
    now: dict[str, Any] | None,
    csrf: str | None,
    *,
    stamp: str = "",
    ok: str = "",
    saved: str = "",
    error: str = "",
    error_in: str = "",
    values: dict[str, str] | None = None,
    open_box: str | None = None,
    heading: bool = True,
) -> dict[str, str]:
    csrf_in = _hidden(csrf, stamp)
    v = values or {}

    def h2(words: str) -> str:
        return f"<h2>{words}</h2>" if heading else ""

    if now is None:
        unread = ui.notice(
            f"{outage('unavailable').removesuffix('.')}, so your profile and settings can't be shown. "
            "Reload the page to try again.",
            "warn",
            role="status",
        )
        return {
            "profile": f"<div class='card' id='profile'>{h2('Archidekt profile')}{unread}</div>",
            "email": f"<div class='card' id='email'>{h2('Email and alerts on Archidekt')}{unread}</div>",
            "defaults": f"<div class='card' id='defaults'>{h2('New device default settings')}{unread}</div>",
        }
    me = profile.summary(now)
    username = str(v.get("username", me["username"]))
    bio = str(v.get("bio", me["bio"]))

    def note(card: str) -> str:
        if error and error_in == card:
            return ui.notice(error, "error", role="alert")
        if ok == card:
            if card == "profile":
                which = ", ".join(w for w in saved.split(",") if w in ("bio", "username"))
                text = f"Profile saved on Archidekt: {which}. Read back." if which else NOTHING_CHANGED
            elif card == "picture":
                text = PICTURE_SAVED
            else:
                text = SAVED
            return ui.notice(text, "ok", role="status")
        if ok == "picture_unconfirmed" and card == "picture":
            return ui.notice(PICTURE_UNCONFIRMED, "warn", role="status")
        if ok == "unconfirmed" and card != "picture":
            return ui.notice(UNCONFIRMED, "warn", role="status")
        return ""

    save = (
        "<div class='ui-actions form-save'><button class='primary'><span>Save"
        "<span class='save-rest'> profile</span></span></button></div>"
    )
    save_first = in_app()
    prof = (
        f"<div class='card' id='profile'>{h2('Archidekt profile')}{note('profile')}{note('picture')}"
        f"<form method='post' action='/account/profile' id='pr-f' data-draft='profile'>{csrf_in}"
        "<input type='hidden' name='action' value='profile'>"
        f"{page_read.field({k: me[k] for k in PROFILE_WORDS})}"
        f"{save if save_first else ''}"
        "<div class='ui-row full pr-pic'><p class='lab'>Picture</p>"
        "<p class='help'>A JPEG or PNG up to 1 MB.</p>"
        "<div class='ctl'><div class='pr-me'><span class='big' aria-hidden='true'>"
        f"{esc(_initial(me['username']))}"
        "</span><div class='ui-actions'>"
        + ui.box_opener(
            "Upload a picture…", section_href("profile", "picture=1"), "picture", icon_name="image"
        )
        + "</div></div></div></div>"
        + _row(
            "<label for='pr-un'>Username</label>",
            "Shown on your decks and comments on Archidekt. Archidekt says if a name is taken.",
            f"<input id='pr-un' type='text' name='username' value='{esc(username)}' maxlength='150' "
            "autocomplete='username' spellcheck='false'>",
        )
        + "<div class='ui-row full'><p class='lab'><label for='pr-bio'>Bio</label></p><div class='ctl'>"
        f"<textarea id='pr-bio' class='pr-bio' name='bio' rows='4' maxlength='{profile.BIO_MAX}'>{esc(bio)}"
        "</textarea></div></div>"
        f"{'' if save_first else save}</form>"
        + _hist()
        + picture_box(
            csrf_in, me["username"], open=open_box == "picture", error=error if error_in == "picture" else ""
        )
        + "</div>"
    )
    email_rows = []
    for name, label, help_text in EMAIL_ROWS:
        on = bool(me["email"].get(name))
        email_rows.append(
            _row(
                f"<label for='pr-{name}'>{esc(label)}</label>",
                help_text,
                _switch_form(csrf_in, action="email", hidden={"switch": name}, name=name, label=label, on=on),
                cls="sw",
            )
        )
    email = (
        f"<div class='card' id='email'>{h2('Email and alerts on Archidekt')}"
        f"<p class='muted small'>{ui.SAVES_AT_ONCE}</p>{note('email')}" + "".join(email_rows) + "</div>"
    )
    pref_rows = []
    for name, label, help_text, choices in PREF_ROWS:
        cur = me["preferences"].get(name)
        if choices is None:
            ctl = _switch_form(
                csrf_in,
                action="preference",
                hidden={"preference": name},
                name=name,
                label=label,
                on=cur == "on",
            )
            pref_rows.append(_row(f"<label for='pr-{name}'>{esc(label)}</label>", help_text, ctl, cls="sw"))
        elif name == "price_sources":
            ctl = "".join(
                _select_form(
                    csrf_in, name=slot, label=words, choices=choices, cur=me["preferences"].get(slot)
                )
                for slot, words in (
                    ("price_source_1", "First price source"),
                    ("price_source_2", "Second price source"),
                )
            )
            head = f"<label for='pr-price_source_1'>{esc(label)}</label>"
            pref_rows.append(_row(head, help_text, f"<div class='pr-two'>{ctl}</div>", cls="two"))
        else:
            ctl = _select_form(csrf_in, name=name, label=label, choices=choices, cur=cur)
            pref_rows.append(_row(f"<label for='pr-{name}'>{esc(label)}</label>", help_text, ctl))
    defaults = (
        f"<div class='card' id='defaults'>{h2('New device default settings')}"
        "<p class='muted small'>What Archidekt starts with on a device you haven't set up yet. "
        f"{ui.SAVES_AT_ONCE}</p>"
        f"{note('defaults')}" + "".join(pref_rows) + "</div>"
    )
    only = (
        "<div class='card' id='archidekt-only'><h2>On Archidekt only</h2>"
        "<p>Your password, email, Patreon link and account deletion are changed on Archidekt's own site.</p>"
        f"<div class='ui-actions form-save'><a class='btn btn-plain' href='{ON_ARCHIDEKT_URL}' "
        f"target='_blank' rel='noopener noreferrer'>{icon('external')} Open Archidekt</a></div></div>"
    )
    return {"profile": prof, "email": email, "defaults": defaults, "only": only}


def collection_visibility(
    now: dict[str, Any] | None,
    csrf: str | None,
    sub: str,
    *,
    stamp: str = "",
    open_box: bool = False,
    ok: str = "",
) -> str:
    if now is None:
        return ""
    pub = (now.get("profile") or {}).get("is_collection_public") is True
    csrf_in = _hidden(csrf, stamp)
    hidden = (
        f"{csrf_in}<input type='hidden' name='action' value='collection_public'>"
        "<input type='hidden' name='next' value='/collection'>"
    )
    if pub:
        words = ui.facts(
            [
                "<b>" + icon("user") + " Public</b>",
                "<span class='muted'>anyone can see it on your Archidekt profile</span>",
            ],
            html=True,
        )
        act = (
            f"<form method='post' action='/account/profile'>{hidden}<input type='hidden' name='on' value='0'>"
            f"<button class='btn-plain'>{icon('lock')} Make it private</button></form>"
        )
    else:
        words = ui.facts(
            ["<b>" + icon("lock") + " Private</b>", "<span class='muted'>only you can see it</span>"],
            html=True,
        )
        act = ui.box_opener("Make it public…", "/collection?visibility=1", "col-vis", icon_name="user")
    err = _LAST_ERROR.pop(sub, "")
    strip = ""
    if err:
        strip = ui.notice(err, "error", role="alert")
    elif ok == "public":
        strip = ui.notice("Your binder is public on Archidekt.", "ok", role="status")
    elif ok == "private":
        strip = ui.notice("Your binder is private on Archidekt.", "ok", role="status")
    elif ok == "unconfirmed":
        strip = ui.notice(UNCONFIRMED, "warn", role="status")
    box = ui.box(
        "col-vis",
        "Make your binder public?",
        f"<form id='col-vis-f' method='post' action='/account/profile'>{hidden}"
        "<input type='hidden' name='on' value='1'><input type='hidden' name='confirmed' value='1'>"
        "<p>Anyone can then see every card you own, with finish and condition, on your Archidekt profile. "
        "You can make it private again at any time, with one press.</p>"
        + _hist(
            "The setting you have now is kept under History. After saving, the gateway checks the result."
        )
        + "</form>",
        actions=[
            ui.box_button("Keep it private", cancel=True),
            ui.box_button("Make it public", kind="primary", form="col-vis-f", icon_name="user"),
        ],
        open=open_box and not pub,
        close_href="/collection",
        cls="col-visbox",
    )
    return f"<div class='col-vis' id='visibility'><span class='t'>{words}</span>{act}{strip}</div>{box}"


def _gateway_url(url: str | None) -> str | None:
    if not url:
        return None
    if m := _DECK_URL.match(url):
        return f"/decks/{m.group(1)}"
    if m := _THREAD_URL.match(url):
        return f"/forum/thread/{m.group(1)}"
    if m := _USER_URL.match(url):
        return f"/users/{quote(unquote(m.group(1)), safe='')}"
    return url


def add_profile_routes(server: Any, state: Any, h: SimpleNamespace) -> None:
    decks = h.decks
    if forget_list not in decks.write_hooks:
        decks.write_hooks.append(forget_list)
    page = h.page
    check_csrf = h.check_csrf
    s = h.s

    def wants_json(request: Request) -> bool:
        return "application/json" in (request.headers.get("accept") or "")

    def expired(request: Request, sub: str, sid: str | None) -> Response:
        if wants_json(request):
            return JSONResponse(
                {"ok": False, "message": "This form expired. Reload and try again."}, status_code=403
            )
        return page("Account", h.EXPIRED, sub=sub, sid=sid, status=403)

    async def press(sub: str, shown: str | None, **params: Any) -> dict[str, Any]:
        current_client.set(BROWSER_CLIENT_ID)
        p = await decks.propose_action(sub, "profile", **params)
        try:
            return await apply_own_press(state, sub, p["proposal_id"], shown)
        finally:
            forget(sub)

    def verified(out: dict[str, Any]) -> bool | None:
        result = out.get("result") if isinstance(out.get("result"), dict) else {}
        return result.get("verified")

    async def account_again(
        request: Request, sub: str, sid: str | None, *, error: str, error_in: str, values: dict[str, str]
    ) -> Response:
        from .pages import account_response, section_html

        section = "profile" if error_in == "picture" else error_in
        body = await section_html(
            state,
            sub,
            _csrf(s, sid),
            section,
            open_box="picture" if error_in == "picture" else None,
            profile_error=error,
            profile_error_in=error_in,
            profile_values=values,
        )
        return account_response(page, f"<div class='acc'>{body}</div>", sub, sid, status=400, section=section)

    @server.custom_route("/account/profile", methods=["POST"], include_in_schema=False)
    async def profile_post(request: Request) -> Response:
        sub, sid = browser_session(state, request)
        if not sub:
            return login_redirect_here(request, "/account")
        raw = await read_limited(request, PROFILE_FORM_BYTES)
        fields = parse_qs((raw or b"").decode("utf-8", "replace"), keep_blank_values=True)
        data = {k: v[0] for k, v in fields.items()}
        if not check_csrf(sid, data):
            return expired(request, sub, sid)
        action = data.get("action") or ""
        on = data.get("on") == "1"
        shown = data.get("shown")
        back = "/collection" if data.get("next") == "/collection" else section_href("profile")
        card = {"profile": "profile", "email": "email", "preference": "defaults"}.get(action, "")
        saved: list[str] = []
        try:
            if action == "profile":
                forget(sub)
                me = profile.summary(await read_profile(decks, sub))
                unconfirmed = False
                typed = {k: data.get(k) or "" for k in PROFILE_WORDS}
                was = page_read.read(data) or {}
                data |= {k: me[k] for k in typed if k in was and page_read.same(typed[k], was[k])}
                page_read.merged(typed, was, me, PROFILE_WORDS)
                username = (data.get("username") or "").strip()
                bio = data.get("bio") or ""
                if bio.strip() != me["bio"]:
                    out = await press(sub, shown, field="bio", bio=bio)
                    saved.append("bio")
                    unconfirmed = unconfirmed or verified(out) is False
                if username and username != me["username"]:
                    out = await press(sub, shown, field="username", username=username)
                    saved.append("username")
                    unconfirmed = unconfirmed or verified(out) is False
                code = "ok=unconfirmed" if unconfirmed else f"ok=profile&saved={','.join(saved)}"
                return RedirectResponse(section_href("profile", code), status_code=303)
            if action == "email":
                out = await press(sub, shown, field="email", switch=data.get("switch") or "", on=on)
            elif action == "preference":
                value = data.get("value") if "value" in data else ("on" if on else "off")
                out = await press(
                    sub, shown, field="preference", preference=data.get("preference") or "", value=value or ""
                )
            elif action == "collection_public":
                if on and data.get("confirmed") != "1":
                    return RedirectResponse("/collection?visibility=1", status_code=303)
                out = await press(sub, shown, field="collection_public", on=on)
                code = "unconfirmed" if verified(out) is False else ("public" if on else "private")
                return RedirectResponse(f"/collection?ok={code}#visibility", status_code=303)
            else:
                raise DeckError("invalid", "That is not something this page can do.")
        except DeckError as exc:
            if saved:
                exc.args = (f"Your {' and '.join(saved)} went to Archidekt, then it stopped: {exc}",)
            if wants_json(request):
                return busy_json_response(exc) or JSONResponse(
                    {"ok": False, "message": str(exc)}, status_code=400
                )
            if back == "/collection":
                _LAST_ERROR[sub] = str(exc)
                return RedirectResponse("/collection#visibility", status_code=303)
            values = {k: data.get(k, "") for k in ("username", "bio")} if action == "profile" else {}
            return await account_again(
                request, sub, sid, error=str(exc), error_in=card or "profile", values=values
            )
        text = UNCONFIRMED if verified(out) is False else SAVED
        if wants_json(request):
            return JSONResponse({"ok": True, "notice": text, "verified": verified(out)})
        code = "ok=unconfirmed" if verified(out) is False else f"ok={card}"
        return RedirectResponse(section_href(card, code), status_code=303)

    @server.custom_route("/account/picture", methods=["POST"], include_in_schema=False)
    async def picture_post(request: Request) -> Response:
        sub, sid = browser_session(state, request)
        if not sub:
            return login_redirect_here(request, "/account")
        posted = await limited_form(request, PICTURE_BODY_LIMIT, max_files=1, max_fields=10)
        too_big = posted is TOO_BIG
        data: dict[str, str] = {}
        raw = b""
        if not too_big:
            if posted is not None:
                for k, v in posted.multi_items():
                    if hasattr(v, "read"):
                        raw = await v.read()
                        if len(raw) > PICTURE_BODY_LIMIT:
                            raw = raw[: PICTURE_BODY_LIMIT + 1]
                    else:
                        data[k] = str(v)
            if not check_csrf(sid, data):
                return expired(request, sub, sid)
        try:
            if too_big:
                raise DeckError(
                    "invalid", "The picture is larger than 1 MB, Archidekt's limit. Choose a smaller one."
                )
            current_client.set(BROWSER_CLIENT_ID)
            out = await profile.set_avatar(decks, sub, raw)
        except DeckError as exc:
            forget(sub)
            if wants_json(request):
                return JSONResponse({"ok": False, "message": str(exc)}, status_code=400)
            return await account_again(request, sub, sid, error=str(exc), error_in="picture", values={})
        forget(sub)
        unconfirmed = out.get("verified") is False
        text = PICTURE_UNCONFIRMED if unconfirmed else PICTURE_SAVED
        code = "picture_unconfirmed" if unconfirmed else "picture"
        if wants_json(request):
            return JSONResponse({"ok": True, "notice": text, "verified": out.get("verified")})
        return RedirectResponse(section_href("profile", f"ok={code}"), status_code=303)
