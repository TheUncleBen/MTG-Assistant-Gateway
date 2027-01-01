from __future__ import annotations

import base64
import hashlib
import hmac
import html
import re
import secrets
import threading
import time
from dataclasses import dataclass
from urllib.parse import quote

from . import smallpage

CHALLENGE = re.compile(r"[A-Za-z0-9_-]{43}")
VERIFIER = re.compile(r"[A-Za-z0-9_-]{43,128}")
CODE = re.compile(r"[A-Za-z0-9_-]{43}")
SCHEME = "mtgassistant-signin"
SCRIPT = "/static/app-signin.js"
RETURN_PATH = "/login/app-return"
SCHEME_RETURN = "scheme"
INTENT_RETURN = "intent"
CODE_TTL = 120
FRESH_SKEW = 5
SCHEME_REFUSED = f"{SCHEME}://signin?error=sign_in_not_fresh"
MAX_PENDING = 500
CONTINUE_PATH = "/login"
LEG_TTL = 600
LEG_COOKIE = "mtg_app_leg"
TOKEN = re.compile(r"[A-Za-z0-9_-]{43}")


def challenge_of(verifier: str) -> str:
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    return base64.urlsafe_b64encode(digest).decode("ascii").rstrip("=")


@dataclass
class _Pending:
    sub: str
    challenge: str
    next_path: str
    expires: float
    fresh: bool = False
    grant: str | None = None
    shown: bool = False
    new_sign_in: bool = False


@dataclass
class _Leg:
    challenge: str
    next_path: str
    app_return: str | None
    fresh: bool
    expires: float
    source: str = ""


class AppSignins:
    def __init__(self, ttl: int = CODE_TTL, clock=time.monotonic, leg_ttl: int = LEG_TTL):
        self._ttl = ttl
        self._leg_ttl = leg_ttl
        self._clock = clock
        self._lock = threading.Lock()
        self._codes: dict[str, _Pending] = {}
        self._legs: dict[str, _Leg] = {}

    def start_leg(
        self, challenge: str, next_path: str, app_return: str | None, fresh: bool, source: str = ""
    ) -> str:
        token = secrets.token_urlsafe(32)
        now = self._clock()
        with self._lock:
            for k in [k for k, v in self._legs.items() if v.expires <= now]:
                del self._legs[k]
            while len(self._legs) >= MAX_PENDING:
                held: dict[str, int] = {}
                for v in self._legs.values():
                    held[v.source] = held.get(v.source, 0) + 1
                most = max(held, key=lambda k: held[k])
                del self._legs[next(k for k, v in self._legs.items() if v.source == most)]
            self._legs[self._key(token)] = _Leg(
                challenge, next_path, app_return, fresh, now + self._leg_ttl, source
            )
        return token

    def take_leg(self, token: str, cookie: str | None) -> _Leg | None:
        if not TOKEN.fullmatch(token or "") or not cookie or not hmac.compare_digest(token, cookie):
            return None
        with self._lock:
            leg = self._legs.pop(self._key(token), None)
        if leg is None or leg.expires <= self._clock():
            return None
        return leg

    @staticmethod
    def _key(code: str) -> str:
        return hashlib.sha256(code.encode("ascii")).hexdigest()

    def issue(
        self,
        sub: str,
        challenge: str,
        next_path: str,
        *,
        fresh: bool = False,
        grant: str | None = None,
        new_sign_in: bool | None = None,
    ) -> str:
        code = secrets.token_urlsafe(32)
        now = self._clock()
        with self._lock:
            for k in [k for k, v in self._codes.items() if v.expires <= now]:
                del self._codes[k]
            while len(self._codes) >= MAX_PENDING:
                del self._codes[next(iter(self._codes))]
            self._codes[self._key(code)] = _Pending(
                sub,
                challenge,
                next_path,
                now + self._ttl,
                fresh,
                grant,
                new_sign_in=fresh if new_sign_in is None else new_sign_in,
            )
        return code

    def fresh(self, code: str) -> bool:
        if not CODE.fullmatch(code or ""):
            return False
        with self._lock:
            pending = self._codes.get(self._key(code))
        return pending is not None and pending.expires > self._clock() and pending.fresh

    def first_view(self, code: str) -> _Pending | None:
        if not CODE.fullmatch(code or ""):
            return None
        with self._lock:
            pending = self._codes.get(self._key(code))
            if pending is None or pending.shown or pending.expires <= self._clock():
                return None
            pending.shown = True
            return pending

    def redeem(self, code: str, verifier: str) -> _Pending | None:
        if not CODE.fullmatch(code or "") or not VERIFIER.fullmatch(verifier or ""):
            return None
        with self._lock:
            pending = self._codes.pop(self._key(code), None)
        if pending is None or pending.expires <= self._clock():
            return None
        if not hmac.compare_digest(challenge_of(verifier), pending.challenge):
            return None
        return pending


def scheme_url(code: str) -> str:
    return f"{SCHEME}://signin?code={code}"


def signed_in_since(auth_time: object, started: object, skew: int = FRESH_SKEW) -> bool:
    if isinstance(auth_time, bool) or not isinstance(auth_time, (int, float)):
        return False
    try:
        start = int(str(started))
    except ValueError:
        return False
    return auth_time >= start - skew


CONTINUED = "app_continued"


def auto_return(*, scheme: bool, continued: bool, new_sign_in: bool) -> bool:
    if scheme:
        return new_sign_in
    return continued or new_sign_in


def intent_url(code: str, package: str, fallback: str | None = None) -> str:
    extra = f"S.browser_fallback_url={quote(fallback, safe='')};" if fallback else ""
    return f"intent://signin?code={code}#Intent;scheme={SCHEME};package={package};{extra}end"


def handoff_body(next_path: str, fresh: bool) -> str:
    fresh_q = "&fresh=1" if fresh else ""
    inapp = f"/login?next={quote(next_path, safe='/')}&inapp=1{fresh_q}"
    return (
        f"<div id='app-signin' data-next='{html.escape(next_path)}' data-fresh='{'1' if fresh else '0'}'>"
        + smallpage.panel(
            "Sign in",
            "<p>Sign-in opens in your phone's browser, where your passkey and password manager work. "
            "When you're done there, tap <b>Open the MTG Assistant Gateway app</b> and you're back "
            "here, signed in.</p>",
            "<button class='primary' type='button' id='app-signin-go'>Sign in with the browser</button>",
            f"<p class='muted small' style='margin-bottom:0'><a href='{html.escape(inapp)}'>Sign in inside "
            "the app instead</a> (passkeys and autofill may not work there).</p>",
        )
        + f"</div><script src='{SCRIPT}'></script>"
    )


def confirm_body(site: str, token: str) -> str:
    form = (
        f"<form method='post' action='{CONTINUE_PATH}'>"
        f"<input type='hidden' name='leg' value='{html.escape(token)}'>"
        "<button type='submit' name='action' value='continue' class='primary'>Continue</button>"
        "<button type='submit' name='action' value='cancel' class='btn-plain'>Cancel</button></form>"
    )
    return smallpage.panel(
        "Sign in to the app?",
        f"<p>An app asked to sign in to “{html.escape(site)}”.</p>"
        "<p>Continue only if you just pressed <b>Sign in</b> in the MTG Assistant Gateway app. If you "
        "didn't, press Cancel: an app that signs in this way gets access to your account.</p>",
        form,
        "<p class='muted small' style='margin-bottom:0'>Continue opens your identity provider's "
        "sign-in page.</p>",
    )


def canceled_body() -> str:
    return smallpage.panel(
        "Sign-in canceled",
        "<p>Nothing was signed in. You can close this tab.</p>",
        extra_html="<p class='muted small' style='margin-bottom:0'>To sign in to the MTG Assistant "
        "Gateway app, go back to it and press <b>Sign in</b> again.</p>",
    )


def return_body(code: str, package: str, *, auto: bool = False) -> str:
    url = html.escape(intent_url(code, package))
    once = hashlib.sha256(code.encode("ascii")).hexdigest()[:32]
    flag = f" data-auto='1' data-once='{once}'" if auto else ""
    button = (
        f"<a class='btn btn-primary' id='app-return' href='{url}'{flag}>"
        "Open the MTG Assistant Gateway app</a>"
    )
    small_print = (
        "<p class='muted small' style='margin-bottom:0'>The link works once, for two minutes. If the app "
        "doesn't open, go back to it and sign in again. You stay signed out in this browser. If you "
        "didn't start this sign-in from the MTG Assistant Gateway app, don't tap the button.</p>"
    )
    return (
        smallpage.panel(
            "Signed in",
            "<p>You're signed in. Go back to the MTG Assistant Gateway app to finish.</p>",
            button,
            small_print,
        )
        + f"<script src='{SCRIPT}' defer></script>"
    )


def expired_body(next_path: str) -> str:
    return smallpage.panel(
        "Sign-in failed",
        smallpage.p(smallpage.APP_EXPIRED),
        smallpage.button("Sign in again", f"/login?next={quote(next_path, safe='/')}", primary=True),
    )


__all__ = [
    "AppSignins",
    "CHALLENGE",
    "CODE",
    "RETURN_PATH",
    "challenge_of",
    "expired_body",
    "handoff_body",
    "intent_url",
    "return_body",
    "scheme_url",
]
