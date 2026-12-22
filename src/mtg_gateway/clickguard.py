"""Defence against double-clickjacking on the pages whose one button grants something.

The consent page (Approve hands an MCP client a code for the member's account) and the
proposal review page (Apply writes to Archidekt) cannot be framed (``frame-ancestors 'none'``
and ``X-Frame-Options: DENY``), but framing is not needed: a hostile page asks for a
double-click and, between the two clicks, swaps a top-level window (a popup's ``opener``, or
the popup itself) to the gateway page, so the second click lands on the button.

Two layers, both small:

1. The buttons are rendered ``disabled`` and ``static/clickguard.js`` (loaded with
   ``script-src 'self'``; no inline script, so the strict CSP stays) enables them only once
   the page has been visible and focused for ``GUARD_DWELL_MS`` and the person has moved the
   pointer or pressed a key on it, at least ``GUARD_SETTLE_MS`` before. Leaving the page
   (blur, hidden, pagehide) disables them again and restarts both clocks. A click that lands
   right after a window swap therefore hits a disabled button and does nothing.

2. Without JavaScript the disabled form is hidden and a ``<noscript>`` copy with working
   buttons is shown instead (a page with scripts on never renders it, so an attacker cannot
   fall back to it). Every form carries a signed render time (``shown``); the server refuses
   a submit that arrives less than ``MIN_FORM_AGE`` seconds after the page was rendered and
   shows the page again. With JavaScript on that never triggers, because the script waits
   longer than that before enabling anything.

Every guarded form needs its stamp: a POST without a ``shown`` field is refused the same way as
one with a stamp that is too young or not ours (the page is shown again and nothing is granted).
The gateway's own page always carries one, so only a hand-made request lacks it. Scripts and
tests that post the form directly send a stamp made with ``form_stamp`` (aged past
``MIN_FORM_AGE``), or the one from the page after waiting that long.
"""

from __future__ import annotations

import hashlib
import hmac
import html
import time

from .digits import is_digits
from .theme import icon

GUARD_SCRIPT = "/static/clickguard.js"
# The script's timings (kept in step with static/clickguard.js, which reads them from data-*).
GUARD_DWELL_MS = 800
GUARD_SETTLE_MS = 300
# Server-side minimum between rendering a guarded form and accepting its submit.
MIN_FORM_AGE = 0.75
# A render stamp older than this is still accepted (the form's own expiry is checked elsewhere).
_MAX_STAMP_AGE = 7 * 86400


def form_stamp(secret: str, scope: str, now: float | None = None) -> str:
    """Signed render time for a guarded form, bound to ``scope`` (the login or proposal)."""
    ms = int((time.time() if now is None else now) * 1000)
    sig = hmac.new(secret.encode(), f"shown:{scope}:{ms}".encode(), hashlib.sha256).hexdigest()[:32]
    return f"{ms}.{sig}"


def submitted_too_soon(secret: str, scope: str, value: str | None, now: float | None = None) -> bool:
    """True when a guarded form's submit must be refused and the page shown again: its
    ``shown`` stamp is missing, malformed, not ours, or younger than MIN_FORM_AGE."""
    if not value:
        return True
    ms_text, _, sig = value.partition(".")
    if not is_digits(ms_text) or len(ms_text) > 15:
        return True
    expected = hmac.new(secret.encode(), f"shown:{scope}:{ms_text}".encode(), hashlib.sha256).hexdigest()[:32]
    if not hmac.compare_digest(sig.encode(), expected.encode()):
        return True
    age = (time.time() if now is None else now) - int(ms_text) / 1000
    return age < MIN_FORM_AGE or age > _MAX_STAMP_AGE


GUARD_HINT = "Locked for a moment: on a phone, tap once to unlock, then tap your choice."
# the same, said for the screen in use (theme.py shows one of the two: final audit F09)
GUARD_HINT_HTML = (
    "Locked for a moment: <span class='on-touch'>tap once to unlock, then tap your choice.</span>"
    "<span class='on-mouse'>it opens once you move the mouse or press a key.</span>"
)


def guarded_form(
    *,
    hidden: dict[str, str],
    buttons: list[tuple[str, str, str]],
    action: str | None = None,
    extra: str = "",
    tab_reachable: bool = False,
    form_id: str = "",
    opens: dict[str, str] | None = None,
    lead: str = "",
) -> str:
    """HTML for a form whose submit buttons start disabled until ``clickguard.js`` enables them,
    plus a ``<noscript>`` copy with working buttons for browsers without JavaScript.

    ``buttons`` are (value, label, class) of ``<button name='action'>``; ``extra`` is markup
    appended inside the button row (a plain link, for instance). Values must already be safe;
    ``hidden`` values and labels are escaped here. With ``tab_reachable`` the locked buttons are
    marked ``aria-disabled`` instead of ``disabled``, so a fast keyboard user can still Tab to
    them; the script refuses their press until they unlock, as it does for a disabled one.
    ``opens`` maps a button's value to the id of a box the page holds (ui.box): with scripts that
    button opens the box instead of submitting (its label ends in an ellipsis), and the box's own
    button submits this form by its ``form_id``; the ``<noscript>`` copy keeps the plain submit.
    ``lead`` (safe markup) is the sentence saying what the buttons do: it opens the buttons' box, so
    wherever the box is pinned (a phone's bar, a side panel's foot) it never covers it (loop pass 4,
    A31: the pinned box hid "Apply writes these changes…" and its How it works link).
    """
    act = f" action='{html.escape(action)}'" if action else ""
    fid = f" id='{html.escape(form_id)}'" if form_id else ""
    fields = "".join(
        f"<input type='hidden' name='{html.escape(k)}' value='{html.escape(v)}'>" for k, v in hidden.items()
    )

    def row(disabled: bool) -> str:
        locked = " aria-disabled='true'" if tab_reachable else " disabled"
        attrs = f"{locked} data-guard" if disabled else ""
        # the small lock a guarded button wears while locked (theme.py hides it once it opens)
        lk = f"<span class='lk' aria-hidden='true'>{icon('lock')}</span>" if disabled else ""
        out = []
        for value, label, cls in buttons:
            if disabled and opens and value in opens:
                out.append(
                    f"<button type='button' class='{html.escape(cls)}' "
                    f"data-box-open='{html.escape(opens[value])}'{attrs}>{lk}{html.escape(label)}…</button>"
                )
            else:
                out.append(
                    f"<button type='submit' name='action' value='{html.escape(value)}' "
                    f"class='{html.escape(cls)}'{attrs}>{lk}{html.escape(label)}</button>"
                )
        return "".join(out)

    return (
        f"<form{fid} method='post'{act} class='guarded'{' data-tab' if tab_reachable else ''} "
        f"data-dwell='{GUARD_DWELL_MS}' "
        f"data-settle='{GUARD_SETTLE_MS}'>{fields}"
        # the lock's note sits in the buttons' row, above them, so it is in the pinned bar on a phone
        # (the sentence is one span, so the note's flex row holds the icon and one text)
        f"<div class='choice'>{lead}<p class='muted small guard-hint'>{icon('lock')}"
        f"<span class='t'>{GUARD_HINT_HTML}</span></p>"
        f"{row(True)}{extra}</div></form>"
        "<noscript><style>form.guarded{display:none}</style>"
        f"<form method='post'{act}>{fields}<div class='choice'>{lead}{row(False)}{extra}</div>"
        "</form></noscript>"
        f"<script src='{GUARD_SCRIPT}' defer></script>"
    )
