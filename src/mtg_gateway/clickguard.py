from __future__ import annotations

import hashlib
import hmac
import html
import time

from .digits import is_digits
from .theme import icon

GUARD_SCRIPT = "/static/clickguard.js"
GUARD_DWELL_MS = 800
GUARD_SETTLE_MS = 300
MIN_FORM_AGE = 0.75
_MAX_STAMP_AGE = 7 * 86400


def form_stamp(secret: str, scope: str, now: float | None = None) -> str:
    ms = int((time.time() if now is None else now) * 1000)
    sig = hmac.new(secret.encode(), f"shown:{scope}:{ms}".encode(), hashlib.sha256).hexdigest()[:32]
    return f"{ms}.{sig}"


def submitted_too_soon(secret: str, scope: str, value: str | None, now: float | None = None) -> bool:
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
    act = f" action='{html.escape(action)}'" if action else ""
    fid = f" id='{html.escape(form_id)}'" if form_id else ""
    fields = "".join(
        f"<input type='hidden' name='{html.escape(k)}' value='{html.escape(v)}'>" for k, v in hidden.items()
    )

    def row(disabled: bool) -> str:
        locked = " aria-disabled='true'" if tab_reachable else " disabled"
        attrs = f"{locked} data-guard" if disabled else ""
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
        f"<div class='choice'>{lead}<p class='muted small guard-hint'>{icon('lock')}"
        f"<span class='t'>{GUARD_HINT_HTML}</span></p>"
        f"{row(True)}{extra}</div></form>"
        "<noscript><style>form.guarded{display:none}</style>"
        f"<form method='post'{act}>{fields}<div class='choice'>{lead}{row(False)}{extra}</div>"
        "</form></noscript>"
        f"<script src='{GUARD_SCRIPT}' defer></script>"
    )
