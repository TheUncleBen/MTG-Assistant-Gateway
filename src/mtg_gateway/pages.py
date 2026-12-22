"""Browser pages: sign-in, account linking, proposal review.

These are the only pages a person sees. They share the OIDC login with the MCP
flow (the identity provider is the single source of identity), keep a short
server-side session in a cookie, and protect every state change with a form
token bound to that session. Nothing is changed by a GET.
"""

from __future__ import annotations

import hashlib
import hmac
import html
import json
import logging
import re
import secrets
import time
from typing import TYPE_CHECKING, Any
from urllib.parse import parse_qs, quote

from starlette.requests import Request
from starlette.responses import JSONResponse, RedirectResponse, Response

from . import (
    account_hub,
    app_signin,
    assistants,
    backup_place,
    link_disclosure,
    masked,
    modes,
    notify,
    prefs,
    proposals_view,
    smallpage,
    ui,
)
from . import decks as decks_mod
from .archidekt import PATIENCE_SPENT, page_turn
from .auth_provider import BROWSER_COOKIE, BROWSER_KEY, LoginError, cookie_name, login_source
from .avatars import initials_svg
from .busy import outage
from .clickguard import GUARD_DWELL_MS, GUARD_SETTLE_MS, form_stamp, guarded_form, submitted_too_soon
from .db import SESSION_END_NOTICE, session_end_detail
from .decks import (
    ADMIN_CLIENT,
    REVIEW_PAGE,
    DeckError,
    commander_row_texts,
    commander_stays_text,
    current_client,
    custom_card_line,
    detail_word,
    diff_of,
    interrupted_outcome,
    row_label,
    row_line,
    tag_change_text,
)
from .digits import is_digits
from .formatting import DOC_CSS, doc_html
from .membership import session_holder
from .proposals_view import PROPOSALS_CSS
from .refusals import WRITES_OFF_KEPT, WRITES_OFF_KEPT_MANY
from .theme import (
    DEFAULT_CSP,
    LAYOUT_COOKIE,
    THEME_COOKIE,
    VIEW_COOKIE,
    VIEW_KINDS,
    card_size_page,
    display_name,
    icon,
    in_app,
    layout_from_cookie,
    plural,
    render,
    set_card_size,
    theme_from_cookie,
    time_html,
)
from .waiting_strip import LIST_CSS

if TYPE_CHECKING:
    from mcp.server.mcpserver import MCPServer

    from .app import AppState

logger = logging.getLogger(__name__)

SESSION_COOKIE = "mtg_session"
BROWSER_CLIENT_ID = "__browser__"


def add_browser_routes(server: MCPServer, state: AppState) -> None:
    s = state.settings
    secure = s.public_url.startswith("https://")
    fresh_cookie = cookie_name("mtg_fresh_login", s)
    session_cookie = cookie_name(SESSION_COOKIE, s)
    leg_cookie = cookie_name(app_signin.LEG_COOKIE, s)

    def page(
        title: str,
        body: str,
        *,
        status: int = 200,
        sub: str | None = None,
        sid: str | None = None,
        head_extra: str = "",
        current: str | None = None,
        main_class: str = "",
        heading: bool = True,
        signin_link: bool = True,
        form_action: tuple[str, ...] = (),
    ) -> Response:
        return render(
            title,
            body,
            signin_link=signin_link,
            site=s.server_name,
            status=status,
            signed_in=sub is not None,
            csrf=_csrf(s, sid),
            admin=_is_admin(sub),
            head_extra=head_extra,
            current=current,
            sub=sub,
            main_class=main_class,
            heading=heading,
            form_action=form_action,
        )

    def _is_admin(sub: str | None) -> bool:
        # the same top bar (with the Admin link) on every signed-in page, not only the deck pages
        if not sub or not s.admin_group:
            return False
        user = state.db.get_user(sub) or {}
        return s.admin_group in (user.get("groups") or [])

    def current(request: Request) -> tuple[str | None, str | None]:
        return browser_session(state, request)

    async def form(request: Request) -> dict[str, str] | Response:
        raw = await read_limited(request, MAX_FORM)
        if raw is None:
            return small("Too large", smallpage.too_large(request.url.path), status=413)
        return {k: v[0] for k, v in parse_qs(raw.decode("utf-8", "replace"), keep_blank_values=True).items()}

    def small(
        title: str,
        body: str,
        *,
        status: int = 200,
        sub: str | None = None,
        sid: str | None = None,
        signin_link: bool = True,
        form_action: tuple[str, ...] = (),
    ) -> Response:
        """One of the small pages (smallpage.py): the panel carries its own title. ``signin_link``
        False leaves the top bar's Sign in out (the app sign-in's last page, which says Signed in).
        ``form_action``: origins a form's post may be redirected to (the identity provider's)."""
        return page(
            title,
            body,
            status=status,
            sub=sub,
            sid=sid,
            heading=False,
            head_extra=smallpage.HEAD,
            signin_link=signin_link,
            form_action=form_action,
        )

    def login_failed(exc: LoginError, login_href: str) -> Response:
        """The page for a website sign-in that could not be finished, by the error's kind."""
        body = smallpage.login_error(exc.kind, str(exc), assistant=False, login_href=login_href)
        # the panel's Try again is the way in: no second Sign in in the top bar beside it
        return small(
            smallpage.login_error_title(exc.kind),
            body,
            status=exc.status,
            signin_link=exc.kind != "unavailable",
        )

    def check_csrf(sid: str | None, data: dict[str, str]) -> bool:
        return csrf_form_ok(s, sid, data)

    # -- sign in / out ------------------------------------------------------
    @server.custom_route("/login", methods=["GET"], include_in_schema=False)
    async def login(request: Request) -> Response:
        q = request.query_params
        nxt = _safe_next(q.get("next", "/account"))
        # Right after a sign-out on this device, the identity provider is asked to make the person
        # enter their credentials again, so the next person on a shared device or the Android app
        # is not silently signed back in as the previous one. ``fresh=1`` carries that from the
        # app to its browser sign-in; it can only ever ask for more, never less.
        fresh = request.cookies.get(fresh_cookie) == "1" or q.get("fresh") == "1"
        params: dict[str, str] = {"next": nxt}
        challenge = q.get("app_challenge")
        if challenge is not None:
            # The Android app's sign-in, running in the phone's browser (app_signin.py). This
            # browser's own session, if any, is not handed over: the identity provider decides.
            if not app_signin.CHALLENGE.fullmatch(challenge):
                return small("Sign-in failed", smallpage.signin_failed(login_href(nxt)), status=400)
            back = q.get("app_return")
            if back is not None and back not in (app_signin.INTENT_RETURN, app_signin.SCHEME_RETURN):
                return small("Sign-in failed", smallpage.signin_failed(login_href(nxt)), status=400)
            # Any app on the phone can open this address: a page first, and only its Continue goes
            # on to the identity provider (app_continue).
            holder = BROWSER_KEY.get()
            source = login_source(holder.get("client_ip") if holder else None) or ""
            token = state.app_signins.start_leg(  # type: ignore[attr-defined]
                challenge, nxt, back, fresh, source
            )
            resp = small(
                "Sign in to the app?",
                app_signin.confirm_body(s.server_name, token),
                signin_link=False,
                form_action=(await state.provider.idp_origin(),),
            )
            resp.headers["Cache-Control"] = "no-store"
            resp.headers["Referrer-Policy"] = "no-referrer"
            resp.set_cookie(
                leg_cookie,
                token,
                max_age=app_signin.LEG_TTL,
                path="/",
                httponly=True,
                secure=secure,
                samesite="lax",  # a post from another site's page arrives without it
            )
            return resp
        else:
            sub, _sid = current(request)
            if sub:
                return RedirectResponse(nxt, status_code=302)
            sid = request.cookies.get(session_cookie)
            ended = state.db.note_session_expiry(sid) if sid else None
            if ended is not None:
                # Once per session: the member's activity says a sign-in ran out and why, so a
                # sign-in asked for "too often" can be told apart from one the provider ended
                # (membership_unverifiable) or a short Settings time (owner, 2026-11-08).
                who, why, lived = ended
                state.db.audit("browser_session_ended", sub=who, detail=session_end_detail(why, lived))
            if sid and state.db.session_end_reason(sid):
                # This browser's sign-in ended for a reason it should hear first (an unused or
                # longest time, the sign-in service, an admin): the page says why, with Sign in.
                return RedirectResponse(
                    f"/signed-out?next={quote_next(nxt)}",
                    status_code=303,
                    headers={"Cache-Control": "no-store"},
                )
            if in_app() and q.get("inapp") != "1":
                # The fresh cookie stays until a sign-in completes (start_session), so backing out
                # of the browser and coming back here still asks for credentials again.
                resp = small("Sign in", app_signin.handoff_body(nxt, fresh))
                resp.headers["Cache-Control"] = "no-store"
                return resp
        try:
            url = await state.provider.start_idp_login(BROWSER_CLIENT_ID, params, force_login=fresh)
        except LoginError as exc:
            return login_failed(exc, login_href(nxt))
        resp = RedirectResponse(url, status_code=302, headers={"Cache-Control": "no-store"})
        if fresh:
            resp.delete_cookie(fresh_cookie, path="/", secure=secure, httponly=True, samesite="lax")
        return resp

    @server.custom_route(app_signin.CONTINUE_PATH, methods=["POST"], include_in_schema=False)
    async def app_continue(request: Request) -> Response:
        """Continue or Cancel on the page before the identity provider (app_signin.confirm_body).
        The leg's token must be in both the form and this browser's cookie (SameSite=Lax, so
        another site's page posting here arrives without it), and works once."""
        data = await form(request)
        if isinstance(data, Response):
            return data
        leg = state.app_signins.take_leg(data.get("leg", ""), request.cookies.get(leg_cookie))  # type: ignore[attr-defined]
        if leg is None or data.get("action") != "continue":
            resp = small(
                "Sign-in canceled",
                app_signin.canceled_body(),
                status=200 if leg is not None and data.get("action") == "cancel" else 400,
                signin_link=False,
            )
            resp.headers["Cache-Control"] = "no-store"
            resp.delete_cookie(leg_cookie, path="/", secure=secure, httponly=True, samesite="lax")
            return resp
        params = {"next": leg.next_path, "app_challenge": leg.challenge}
        # a person pressed Continue in this browser: the callback may open the app by itself
        # (app_signin.auto_return)
        params[app_signin.CONTINUED] = "1"
        # when the leg started: a sign-in it asks for must be made after this (auth_time)
        params["app_started"] = str(int(time.time()))
        fresh = leg.fresh
        if leg.app_return == app_signin.INTENT_RETURN:
            # The app opened a Custom Tab, not an Auth Tab: after a sign-in made during the leg
            # the callback can send the browser to the intent: link itself (finish_browser_login).
            params["app_return"] = leg.app_return
        elif leg.app_return == app_signin.SCHEME_RETURN:
            # The app's retry, when the verified https Auth Tab can't be used: an Auth Tab on the
            # app's own scheme (app_signin.py). The identity provider is then asked for a
            # sign-in of its own, never a silent pass-through: any app can start this leg, and
            # only a person signing in may finish it. The callback checks auth_time against
            # when the leg started, so it does not rely on the provider honouring prompt=login.
            params["app_return"] = leg.app_return
            fresh = True
        max_age: int | None = None
        if fresh:
            # a sign-in of its own, with max_age=0 as well: only a leg that asked for one can
            # show it was made during the leg (the return page then opens the app by itself)
            params["app_fresh"] = "1"
            max_age = 0
        try:
            url = await state.provider.start_idp_login(
                BROWSER_CLIENT_ID, params, force_login=fresh, max_age=max_age
            )
        except LoginError as exc:
            return login_failed(exc, login_href(leg.next_path))
        resp = RedirectResponse(url, status_code=303, headers={"Cache-Control": "no-store"})
        resp.delete_cookie(leg_cookie, path="/", secure=secure, httponly=True, samesite="lax")
        if fresh:
            resp.delete_cookie(fresh_cookie, path="/", secure=secure, httponly=True, samesite="lax")
        return resp

    @server.custom_route("/logout", methods=["GET"], include_in_schema=False)
    async def logout_confirm(request: Request) -> Response:
        # A link to /logout signs nobody out: it shows a button that posts the form token.
        sub, sid = current(request)
        if not sub:
            return RedirectResponse("/signed-out", status_code=303)
        # one of the small pages (smallpage.panel), as Signed out and the sign-in pages are
        return small(
            "Sign out",
            smallpage.panel(
                "Sign out",
                "<p>Sign out of this gateway on this device?</p>"
                f"<p class='muted small'>{account_hub.DRAFTS_CLEARED}</p>"
                "<form method='post' action='/logout'>"
                f"<input type='hidden' name='csrf' value='{html.escape(_csrf(s, sid) or '')}'>"
                "<div class='ui-actions'>"
                "<button class='primary' data-busy-text='Signing out…'>"
                f"{icon('x')}<span>Sign out</span></button>"
                "<button name='everywhere' value='1' data-busy-text='Signing out…'>"
                f"{icon('x')}<span>Sign out on all my devices</span></button></div></form>"
                "<p class='muted small'>All devices signs out every browser and the Android app. "
                "Connected AI apps keep working; disconnect them under Account details.</p>",
            ),
            sub=sub,
            sid=sid,
        )

    @server.custom_route("/logout", methods=["POST"], include_in_schema=False)
    async def logout(request: Request) -> Response:
        sub, sid = current(request)
        data = await form(request)
        if isinstance(data, Response):
            return data
        if not (sub and sid and check_csrf(sid, data)):
            # Without a valid form token (a cross-site post, an expired form) nothing is cleared:
            # no cookie deletion and no Clear-Site-Data, which would wipe unsaved scan drafts.
            return RedirectResponse("/logout" if sub else "/signed-out", status_code=303)
        state.db.delete_browser_session(sid)
        if data.get("everywhere") == "1":
            n = state.db.delete_browser_sessions_for(sub)
            state.db.audit(
                "signed_out_everywhere", sub=sub, client_id=BROWSER_CLIENT_ID, detail={"sessions": n}
            )
        # Not "/": the dashboard needs a session, so it would send the browser straight to sign-in.
        resp = RedirectResponse("/signed-out", status_code=303)
        resp.delete_cookie(session_cookie, path="/", secure=secure, httponly=True, samesite="lax")
        # Ask the browser to drop site storage (scan drafts and the like) too. Not "cache": clearing
        # the browser's whole HTTP cache is what made sign-out take seconds in Chrome. Ordinary
        # pages are "private, no-cache" (owner decision, 0.7.46): asked again before any use, so
        # after sign-out a kept page can show for a moment until it is asked for again.
        resp.headers["Clear-Site-Data"] = '"storage"'
        resp.set_cookie(
            fresh_cookie, "1", max_age=3600, path="/", secure=secure, httponly=True, samesite="lax"
        )
        return resp

    @server.custom_route("/theme", methods=["POST"], include_in_schema=False)
    async def set_theme(request: Request) -> Response:
        """Light / Dark / System from the account menu: a cookie, so every page (and the Android
        app's pages) renders the choice without script. Signed-in members only, with the form token."""
        sub, sid = current(request)
        data = await form(request)
        if isinstance(data, Response):
            return data
        back = _safe_next(data.get("next"))
        # static/pages.js sends it with fetch and then redraws the page in place, so the choice adds
        # no step to the browser's history (Back went to the same page)
        script = "application/json" in (request.headers.get("accept") or "")
        if not (sub and sid and check_csrf(sid, data)):
            if script:
                return JSONResponse({"ok": False}, status_code=403)
            return RedirectResponse(back, status_code=303)
        theme = theme_from_cookie(data.get("theme"))
        resp: Response = JSONResponse({"ok": True}) if script else RedirectResponse(back, status_code=303)
        if theme == "system":
            resp.delete_cookie(THEME_COOKIE, path="/")
        else:
            # readable by the pages' script: a page restored from memory by Back (feedback.js)
            # checks it against the look it was drawn with
            resp.set_cookie(
                THEME_COOKIE,
                theme,
                max_age=365 * 86400,
                path="/",
                secure=secure,
                httponly=False,
                samesite="lax",
            )
        return resp

    @server.custom_route("/layout", methods=["POST"], include_in_schema=False)
    async def set_layout(request: Request) -> Response:
        """ "Fit the screen" / "Desktop layout" from the account menu: a cookie read by
        theme.render, which then asks the device for a wide viewport like a browser's Desktop site
        switch. Signed-in members only, with the form token."""
        sub, sid = current(request)
        data = await form(request)
        if isinstance(data, Response):
            return data
        back = _safe_next(data.get("next"))
        # static/pages.js sends it with fetch and then redraws the page in place, so the choice adds
        # no step to the browser's history (Back went to the same page)
        script = "application/json" in (request.headers.get("accept") or "")
        if not (sub and sid and check_csrf(sid, data)):
            if script:
                return JSONResponse({"ok": False}, status_code=403)
            return RedirectResponse(back, status_code=303)
        layout = layout_from_cookie(data.get("layout"))
        resp: Response = JSONResponse({"ok": True}) if script else RedirectResponse(back, status_code=303)
        if layout == "auto":
            resp.delete_cookie(LAYOUT_COOKIE, path="/")
        else:
            # readable by the pages' script: a page restored from memory by Back (feedback.js)
            # checks it against the look it was drawn with
            resp.set_cookie(
                LAYOUT_COOKIE,
                layout,
                max_age=365 * 86400,
                path="/",
                secure=secure,
                httponly=False,
                samesite="lax",
            )
        return resp

    @server.custom_route("/signed-out", methods=["GET"], include_in_schema=False)
    async def signed_out(request: Request) -> Response:
        """Says why this browser was signed out, when its (ended) session's cookie tells: the
        cookie outlives its session for that (SESSION_END_NOTICE) and goes here."""
        nxt = _safe_next(request.query_params.get("next", "/"))
        if current(request)[0]:
            # still signed in (an old tab, a bookmark): saying "signed out" would be wrong
            return RedirectResponse(nxt, status_code=303, headers={"Cache-Control": "no-store"})
        sid = request.cookies.get(session_cookie)
        reason = state.db.session_end_reason(sid) if sid else None
        resp = small(
            "Signed out",
            smallpage.panel(
                "Signed out",
                smallpage.p(signed_out_text(reason, state)),
                smallpage.button("Sign in", login_href(nxt), primary=True),
            ),
            signin_link=False,  # the page's own Sign in is the one way on
        )
        resp.headers["Cache-Control"] = "no-store"
        if reason is not None:
            # told once: the next Sign in goes to the identity provider as usual
            resp.delete_cookie(session_cookie, path="/", secure=secure, httponly=True, samesite="lax")
        return resp

    @server.custom_route("/data-deleted", methods=["GET"], include_in_schema=False)
    async def data_deleted(_request: Request) -> Response:
        backups = (
            "The gateway's nightly database backups made before now still hold a copy of what was "
            f"deleted until they age out, after {s.backup_keep_days} days. "
            if s.backup_dir is not None
            else ""
        )
        return small(
            "Your data was deleted",
            smallpage.panel(
                "Your data was deleted",
                smallpage.p(
                    "What this gateway kept for your account was deleted from its database: "
                    f"{DELETED_LIST}. You are signed out."
                )
                + "<div class='notice'><strong>Not touched:</strong> your decks on Archidekt, including any "
                "backup copies the gateway made there.</div>"
                + smallpage.small(
                    f"{backups}The gateway's security log keeps a record that this account existed and was "
                    "deleted until it ages out after a year."
                ),
                smallpage.button("Sign in again", "/login?next=/", primary=True),
            ),
        )

    # -- account ------------------------------------------------------------
    @server.custom_route("/account", methods=["GET"], include_in_schema=False)
    async def account(request: Request) -> Response:
        """The Account page your picture opens (account_hub.py). An address with a notice or a box
        to open (the forms' redirects, the old one-press forms' addresses) is Account details."""
        sub, sid = current(request)
        if not sub:
            return login_redirect_here(request, "/account")
        if request.query_params:
            return await account_details(request)
        resp = page(
            "Account",
            account_hub.hub_html(state, sub, _csrf(s, sid) or "", admin=_is_admin(sub)),
            sub=sub,
            sid=sid,
            current="/account",
            heading=False,
            main_class="ui-narrow",
            head_extra=f"<style>{account_hub.HUB_CSS}</style><script src='{smallpage.SCRIPT}' defer>"
            "</script>",
        )
        return resp

    @server.custom_route("/account/details", methods=["GET"], include_in_schema=False)
    async def account_details(request: Request) -> Response:
        """The list (details_html). A notice or a box that belongs to one section (the redirects
        of 0.7.45, the app's older links) opens that section's page with it."""
        sub, sid = current(request)
        if not sub:
            return login_redirect_here(request, DETAILS)
        q = request.query_params
        ok, err = q.get("ok"), q.get("err")
        if "disconnect" in q or "disconnect_all" in q:
            # the Connected apps card's old addresses: its apps are on the Assistants page now
            return RedirectResponse(
                assistants.PAGE + ("?disconnect_all=1" if "disconnect_all" in q else ""), status_code=303
            )
        section = "profile" if "picture" in q else notice_section(ok, err)
        if section and DETAIL_PAGES:
            # the section's own page, with the same query (only the codes it knows are shown)
            carried = ("ok", "err", "saved", "picture", "connect")
            keep = "&".join(f"{k}={quote(v, safe='')}" for k, v in q.multi_items() if k in carried)
            return RedirectResponse(section_href(section, keep, section), status_code=303)
        if ok == "disconnected":
            # the app's registered name, looked up by the id the redirect carries (never the URL's
            # words), and only among the member's own apps (any other id reads as an unnamed app)
            cid = q.get("app")
            name = state.db.client_name(cid) if state.db.member_used_client(sub, cid) else None
            notice = _ok(f"Disconnected “{ui.app_name(name)}”.")
        else:
            from .profile_page import CARD_NOTICES as PROFILE_NOTICES

            inside = notify.CARD_NOTICES | PROFILE_NOTICES | {"unconfirmed"}
            notice = _notice(None if ok in inside else ok, None if err in notify.CARD_NOTICES else err)
        # The old one-press forms' addresses open the list with the matching box open (no-JS path
        # of the rows): ?signout=1, ?unlink=1, ?delete=1 (and ?picture=1 the profile page's box).
        open_box = next((k for k in ("signout", "unlink", "delete", "picture") if k in q), None)
        body = await details_html(
            state, sub, _csrf(s, sid), open_box=open_box, ok=ok, err=err, saved=q.get("saved") or ""
        )
        return account_response(page, notice + body, sub, sid)

    @server.custom_route(DETAILS + "/{section}", methods=["GET"], include_in_schema=False)
    async def account_section(request: Request) -> Response:
        """One section's page: the form its row on the list replaces (section_html)."""
        sub, sid = current(request)
        section = request.path_params["section"]
        if section not in SECTIONS:
            return Response(status_code=404)
        if not sub:
            return login_redirect_here(request, section_href(section))
        q = request.query_params
        if not DETAIL_PAGES:  # the rows fold open on the list: the list, at that row
            query = "&".join(f"{k}={quote(v, safe='')}" for k, v in q.multi_items())
            return RedirectResponse(section_href(section, query), status_code=303)
        if section in PROFILE_SECTIONS and not state.decks.status(sub)["linked"]:
            return RedirectResponse(section_href("archidekt"), status_code=303)
        ok, err = q.get("ok"), q.get("err")
        from .profile_page import CARD_NOTICES as PROFILE_NOTICES

        inside = notify.CARD_NOTICES | PROFILE_NOTICES | {"unconfirmed"}
        notice = _notice(None if ok in inside else ok, None if err in notify.CARD_NOTICES else err)
        open_box = next((k for k in ("unlink", "picture") if k in q), None)
        body = await section_html(
            state, sub, _csrf(s, sid), section, ok=ok, err=err, open_box=open_box, saved=q.get("saved") or ""
        )
        return account_response(page, notice + f"<div class='acc'>{body}</div>", sub, sid, section=section)

    @server.custom_route("/account/avatar", methods=["GET"], include_in_schema=False)
    async def account_avatar(request: Request) -> Response:
        """The signed-in member's picture for the account menu: the one their identity provider
        gave (avatars.py), else their initials. Never someone else's: there is no parameter."""
        sub, _sid = current(request)
        if not sub:
            return Response(status_code=404)
        stored = state.membership.avatars.get(sub) if state.membership is not None else None
        if stored is not None:
            body, kind = stored
        else:
            user = state.db.get_user(sub) or {}
            name = user.get("name") or user.get("preferred_username") or user.get("email") or ""
            body, kind = initials_svg(str(name), sub), "image/svg+xml"
        return Response(
            body,
            media_type=kind,
            headers={
                "Cache-Control": "private, max-age=300",
                "X-Content-Type-Options": "nosniff",
                # Opened on its own, an image (above all the SVG) can run nothing and load nothing.
                "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; sandbox",
                "Vary": "Cookie",
            },
        )

    # Account details' forms with no action (Link account, Save approval mode, Forget my choices,
    # the Notifications card) post to the page's own address: the same handler as /account.
    @server.custom_route(DETAILS + "/{section}", methods=["POST"], include_in_schema=False)
    @server.custom_route("/account/details", methods=["POST"], include_in_schema=False)
    @server.custom_route("/account", methods=["POST"], include_in_schema=False)
    async def account_post(request: Request) -> Response:
        sub, sid = current(request)
        if not sub:
            return login_redirect_here(request, "/account")
        # Whatever this form does (link, unlink, ...) is the member's own browser acting.
        current_client.set(BROWSER_CLIENT_ID)
        data = await form(request)
        if isinstance(data, Response):
            return data
        if not check_csrf(sid, data):
            return small(
                "Form expired",
                smallpage.form_expired(
                    "Reload Account details",
                    "/account/details",
                    "/account/details",
                    nothing="Nothing was changed.",
                ),
                status=403,
                sub=sub,
                sid=sid,
            )
        action = data.get("action")
        if action in ("disconnect", "disconnect_all"):
            client_id = data.get("client_id") if action == "disconnect" else None
            n = state.db.revoke_client_for_user(sub, client_id)
            # the mode chosen for it goes too, once none of the assistant's apps is connected (all
            # of them with every app): the member's Disconnect, by either route (R3-03)
            key = assistants.assistant_key(state.db, client_id) if client_id else None
            if client_id is None:
                state.db.forget_assistant(sub, None)
            elif key and not any(a.key == key for a in assistants.connected(state.db, sub)):
                state.db.forget_assistant(sub, key)
            # A disconnected app's pending proposals go with it: they stay visible, rejected, and
            # can no longer be applied from the review page.
            closed = state.db.reject_client_proposals(sub, client_id)
            state.db.audit(
                "apps_disconnected",
                sub=sub,
                client_id=client_id,
                detail={"tokens": n, "by": "user", "proposals_rejected": len(closed)},
            )
            for pid in closed:
                state.db.audit(
                    "proposal_rejected",
                    sub=sub,
                    client_id=BROWSER_CLIENT_ID,
                    detail={"proposal_id": pid, "origin": "browser", "reason": "app disconnected"},
                )
            done = f"ok=disconnected&app={quote(client_id, safe='')}" if client_id else "ok=disconnected_all"
            return RedirectResponse(f"/account/details?{done}#apps", 303)
        if action == "unlink":
            state.decks.unlink(sub)
            from . import account_lists  # (imports archidekt first: not at the top)

            account_lists.forget_counts(sub)  # the My lists counts were that account's
            return RedirectResponse("/account/details?ok=unlinked", status_code=303)
        if action == "approval_mode":
            # The only place a mode can be set: the member's own browser session, never an
            # assistant over MCP or the API (modes.py).
            mode = data.get("mode", "")
            # the cap as it is now: the Settings page changes it without a restart (LiveSettings)
            cap = str(state.live.get("approval_mode_max"))
            if not modes.valid_mode(mode) or modes.rank(mode) > modes.rank(cap):
                return RedirectResponse(f"{assistants.DEFAULT_PAGE}?err=mode_invalid", status_code=303)
            before = state.decks.mode_of(sub)
            state.db.set_approval_mode(sub, mode)
            state.db.audit(
                "approval_mode_set",
                sub=sub,
                client_id=BROWSER_CLIENT_ID,
                detail={"from": before, "to": mode, "by": "user"},
            )
            return RedirectResponse(f"{assistants.DEFAULT_PAGE}?ok=mode_{mode}", status_code=303)
        if action == "forget_choices":
            if data.get("confirm") != "yes":
                return RedirectResponse(section_href("choices", "err=confirm_forget"), status_code=303)
            n = prefs.forget(state.db, sub)
            state.db.audit("view_choices_forgotten", sub=sub, client_id=BROWSER_CLIENT_ID, detail={"n": n})
            resp = RedirectResponse(section_href("choices", "ok=choices_forgotten"), status_code=303)
            for kind in VIEW_KINDS:  # this browser's pre-0.7.29 view cookies, if any are left
                resp.delete_cookie(VIEW_COOKIE + kind, path="/", secure=secure, httponly=True, samesite="lax")
            return resp
        if action == "delete_data":
            if data.get("confirm") != "yes":
                return RedirectResponse("/account/details?delete=1&err=confirm_delete", status_code=303)
            if getattr(state, "reports", None) is not None:  # their unfinished Forge games stop too
                state.reports.forget_member(sub)
            state.db.delete_member_data(sub)
            state.decks.forget_member(sub)
            if state.membership is not None:
                state.membership.avatars.delete(sub)
            resp = RedirectResponse("/data-deleted", status_code=303)
            resp.delete_cookie(session_cookie, path="/", secure=secure, httponly=True, samesite="lax")
            resp.headers["Clear-Site-Data"] = '"storage"'  # as /logout
            return resp
        if action == "link":
            login_name = data.get("archidekt_login", "").strip()
            password = data.get("archidekt_password", "")

            async def again(message: str, *, read: bool) -> Response:
                # The member ticked the box after opening the detail: keep it open, not folded again.
                body = await section_html(state, sub, _csrf(s, sid), "archidekt", disclosure_read=read)
                body = _err(message) + f"<div class='acc'>{body}</div>"
                return account_response(page, body, sub, sid, status=400, section="archidekt")

            if data.get("accept_risk") != "1":
                words = "Tick the box to confirm you have read what linking Archidekt gives this gateway."
                return await again(words, read=False)
            if not login_name or not password:
                return await again("Enter your Archidekt username or email and password.", read=True)
            try:
                await state.decks.link(sub, login_name, password)
            except DeckError as exc:
                return await again(str(exc), read=True)
            return RedirectResponse("/account/details?ok=linked", status_code=303)
        if action in backup_place.ACTIONS:
            try:
                code = await backup_place.post(state.decks, sub, action, data)
            except DeckError as exc:
                body = await section_html(state, sub, _csrf(s, sid), "backups", profile_error=str(exc))
                return account_response(
                    page, f"<div class='acc'>{body}</div>", sub, sid, status=400, section="backups"
                )
            return RedirectResponse(section_href("backups", f"ok={code}"), status_code=303)
        done = await notify.account_action(state, sub, action or "", data)
        if done is not None:
            anchor = "summary" if action in ("summary_save", "summary_send") else "notifications"
            return RedirectResponse(section_href("notifications", done, anchor), status_code=303)
        return account_response(page, _err("Unknown action."), sub, sid, status=400)

    # -- Account › Assistants: each connected assistant's own approval mode (assistants.py) ------
    def assistants_page(title: str, body: str, sub: str, sid: str | None) -> Response:
        return page(
            title,
            body,
            sub=sub,
            sid=sid,
            current="/account/details",
            heading=False,
            main_class="ui-narrow",
            head_extra=ACCOUNT_HEAD + f"<style>{account_hub.HUB_CSS}{assistants.CSS}</style>",
        )

    def assistants_form_expired(sub: str, sid: str | None, back: str) -> Response:
        return small(
            "Form expired",
            smallpage.form_expired("Reload the page", back, back, nothing="Nothing was changed."),
            status=403,
            sub=sub,
            sid=sid,
        )

    def disconnect_apps(sub: str, client_ids: list[str] | None) -> None:
        """Disconnect apps (every one with None), as Account details' Disconnect always did: their
        tokens revoked and their waiting proposals rejected (still listed)."""
        for client_id in client_ids if client_ids is not None else [None]:
            n = state.db.revoke_client_for_user(sub, client_id)
            closed = state.db.reject_client_proposals(sub, client_id)
            state.db.audit(
                "apps_disconnected",
                sub=sub,
                client_id=client_id,
                detail={"tokens": n, "by": "user", "proposals_rejected": len(closed)},
            )
            for pid in closed:
                state.db.audit(
                    "proposal_rejected",
                    sub=sub,
                    client_id=BROWSER_CLIENT_ID,
                    detail={"proposal_id": pid, "origin": "browser", "reason": "app disconnected"},
                )

    @server.custom_route(assistants.PAGE, methods=["GET"], include_in_schema=False)
    async def assistants_list(request: Request) -> Response:
        sub, sid = current(request)
        if not sub:
            return login_redirect_here(request, assistants.PAGE)
        q = request.query_params
        notice = ""
        if q.get("ok") == "disconnected_assistant":
            # only a name the gateway gives (one of the two checked assistants) is repeated from the
            # address, never words a link chose
            name = q.get("name")
            notice = _ok(
                f"Disconnected “{name}”." if name in assistants.BRAND_NAMES.values() else "Disconnected."
            )
        elif q.get("ok") == "disconnected_all":
            notice = _ok("Every assistant was disconnected.")
        csrf_in = f"<input type='hidden' name='csrf' value='{html.escape(_csrf(s, sid) or '')}'>"
        body = assistants.list_html(
            state.db,
            sub,
            state.decks.mode_of(sub),
            csrf_in,
            open_box="disconnect_all" in q,
            back="account" if q.get("from") == "account" else "details",
        )
        return assistants_page("Assistants", notice + body, sub, sid)

    @server.custom_route(assistants.PAGE, methods=["POST"], include_in_schema=False)
    async def assistants_list_post(request: Request) -> Response:
        sub, sid = current(request)
        if not sub:
            return login_redirect_here(request, assistants.PAGE)
        current_client.set(BROWSER_CLIENT_ID)
        data = await form(request)
        if isinstance(data, Response):
            return data
        if not check_csrf(sid, data):
            return assistants_form_expired(sub, sid, assistants.PAGE)
        if data.get("action") != "disconnect_all":
            return RedirectResponse(assistants.PAGE, status_code=303)
        disconnect_apps(sub, None)
        state.db.forget_assistant(sub, None)
        return RedirectResponse(f"{assistants.PAGE}?ok=disconnected_all", status_code=303)

    @server.custom_route(assistants.DEFAULT_PAGE, methods=["GET"], include_in_schema=False)
    async def assistants_default(request: Request) -> Response:
        """Default for new assistants: the approval mode list Account details had (its folds say
        what each mode does), posting to Account details' own form action."""
        sub, sid = current(request)
        if not sub:
            return login_redirect_here(request, assistants.DEFAULT_PAGE)
        q = request.query_params
        ok = q.get("ok") if str(q.get("ok") or "").startswith("mode_") else None
        notice = _notice(ok, q.get("err") if q.get("err") == "mode_invalid" else None)
        csrf_in = f"<input type='hidden' name='csrf' value='{html.escape(_csrf(s, sid) or '')}'>"
        body = (
            account_hub.back_head(assistants.PAGE, "Assistants", "Default for new assistants")
            + notice
            + f"<div class='acc'>{_mode_card(state, sub, csrf_in)}</div>"
        )
        return assistants_page("Default for new assistants", body, sub, sid)

    @server.custom_route(assistants.PAGE + "/{slug}", methods=["GET"], include_in_schema=False)
    async def assistant_page(request: Request) -> Response:
        sub, sid = current(request)
        slug = request.path_params["slug"]
        if not sub:
            return login_redirect_here(request, f"{assistants.PAGE}/{quote(slug, safe='')}")
        a = assistants.find(state.db, sub, slug)
        if a is None:
            # disconnected, or never this member's: the list says what is connected
            return RedirectResponse(assistants.PAGE, status_code=303)
        q = request.query_params
        default = state.decks.mode_of(sub)
        cap = str(state.live.get("approval_mode_max"))
        notice = ""
        ok = str(q.get("ok") or "")
        if ok.startswith("mode_") and (ok[5:] in modes.MODES or ok[5:] == "default"):
            notice = _ok(assistants.saved_text(a, ok[5:], default))
        elif q.get("err") == "mode_invalid":
            notice = _err(ERR_MESSAGES["mode_invalid"])
        confirm = str(q.get("confirm") or "")
        to_default = confirm == "default"
        if to_default:
            confirm = default
        if confirm not in ("semi", "auto") or modes.rank(confirm) > modes.rank(cap):
            confirm = ""
        csrf_in = f"<input type='hidden' name='csrf' value='{html.escape(_csrf(s, sid) or '')}'>"
        body = assistants.app_html(
            state,
            sub,
            a,
            default,
            cap,
            csrf_in,
            confirm=confirm,
            confirm_default=to_default,
            open_disconnect="disconnect" in q,
        )
        state.db.mark_assistant_opened(sub, a.key)  # seen: no longer New, no notice on Home
        return assistants_page(a.name, notice + body, sub, sid)

    @server.custom_route(assistants.PAGE + "/{slug}", methods=["POST"], include_in_schema=False)
    async def assistant_post(request: Request) -> Response:
        sub, sid = current(request)
        slug = request.path_params["slug"]
        if not sub:
            return login_redirect_here(request, f"{assistants.PAGE}/{quote(slug, safe='')}")
        # Whatever this form does is the member's own browser acting, never an assistant (modes.py)
        current_client.set(BROWSER_CLIENT_ID)
        data = await form(request)
        if isinstance(data, Response):
            return data
        a = assistants.find(state.db, sub, slug)
        back = a.href if a is not None else assistants.PAGE
        if not check_csrf(sid, data):
            return assistants_form_expired(sub, sid, back)
        if a is None:
            return RedirectResponse(assistants.PAGE, status_code=303)
        action = data.get("action")
        if action == "disconnect":
            disconnect_apps(sub, a.client_ids)
            state.db.forget_assistant(sub, a.key)
            said = quote(a.name if a.brand else "", safe="")
            return RedirectResponse(
                f"{assistants.PAGE}?ok=disconnected_assistant&name={said}", status_code=303
            )
        if action != "mode":
            return RedirectResponse(back, status_code=303)
        choice = data.get("mode", "")
        cap = str(state.live.get("approval_mode_max"))
        default = state.decks.mode_of(sub)
        if choice == "default":
            after, stored = default, None
        elif modes.valid_mode(choice) and modes.rank(choice) <= modes.rank(cap):
            after, stored = choice, choice
        else:
            return RedirectResponse(f"{back}?err=mode_invalid", status_code=303)
        before = state.decks.mode_of(sub, a.client_ids[0])
        # Loosening asks first, in a box that names the app (its Allow sends confirm=yes);
        # tightening takes effect at once, for its changes already waiting too.
        if assistants.loosens(before, after) and data.get("confirm") != "yes":
            return RedirectResponse(f"{back}?confirm={choice}", status_code=303)
        state.db.set_assistant_mode(sub, a.key, stored)
        state.db.audit(
            "assistant_mode_set",
            sub=sub,
            client_id=BROWSER_CLIENT_ID,
            detail={
                "assistant": a.name,
                "from": before,
                "to": after,
                "own": stored is not None,
                "by": "user",
            },
        )
        return RedirectResponse(f"{back}?ok=mode_{choice}", status_code=303)

    # -- proposals ----------------------------------------------------------
    @server.custom_route("/proposals", methods=["GET"], include_in_schema=False)
    async def proposals(request: Request) -> Response:
        sub, sid = current(request)
        if not sub:
            return login_redirect_here(request, "/proposals")
        notice = _notice(request.query_params.get("ok"), request.query_params.get("err"))
        query = proposals_view.read_query(request.query_params)
        body = proposals_view.list_html(state, sub, _csrf(s, sid), query, notice=notice)
        return page(
            "Assistant: Proposals",
            ui.split(body),
            sub=sub,
            sid=sid,
            current="/proposals",
            head_extra=LIST_STYLE + PROPOSALS_STYLE,
            main_class="ui-wide",
            heading=False,
        )

    @server.custom_route("/proposals/select", methods=["POST"], include_in_schema=False)
    async def proposals_select(request: Request) -> Response:
        """The checked rows of a waiting list (the Proposals page, the deck strip): Apply shows the
        confirm with the order they will run in; Reject rejects them at once (FLEX flow C)."""
        sub, sid = current(request)
        if not sub:
            return login_redirect_here(request, "/proposals")
        raw = await read_limited(request, MAX_FORM)
        if raw is None:
            return page("Too large", "<p>That form was too large.</p>", status=413)
        multi = parse_qs(raw.decode("utf-8", "replace"), keep_blank_values=True)
        data = {k: v[0] for k, v in multi.items()}
        action = data.get("action")
        back = _list_back(data.get("back"))
        if not check_csrf(sid, data) or action not in ("apply", "reject", "rest"):
            nothing = "Nothing was rejected." if action == "reject" else "Nothing was applied."
            if data.get("box") == "1":
                return JSONResponse({"ok": False, "message": "This form expired. Reload the page."}, 403)
            return small(
                "Form expired",
                smallpage.form_expired("Reload Proposals", "/proposals", back, nothing=nothing),
                status=403,
                sub=sub,
                sid=sid,
            )
        picks = [p for p in multi.get("pick", []) if re.fullmatch(r"[A-Za-z0-9_-]{1,64}", p)][:MAX_PICKS]
        versions = _picked_versions(data, picks)
        if not picks:
            return RedirectResponse(_with_query(back, "err=none_selected"), status_code=303)
        if any(p not in versions for p in picks) and action == "apply":
            # Each checked change applies only as the version the list showed
            return RedirectResponse(_with_query(back, "err=changed_some"), status_code=303)
        if action == "reject" and data.get("sure") != "1":
            # A short confirm first (the list's script asks in the bar itself)
            return page(
                "Reject changes",
                _reject_confirm(picks, versions, back, _csrf(s, sid)),
                sub=sub,
                sid=sid,
                current="/proposals",
                head_extra=LIST_STYLE,
            )
        if action == "reject":
            current_client.set(BROWSER_CLIENT_ID)
            for pid in picks:
                try:
                    state.decks.reject(sub, pid, via="browser", reason=str(data.get("reason") or ""))
                except DeckError:
                    continue  # already closed: nothing to do for it
            return RedirectResponse(_with_query(back, "ok=rejected_some"), status_code=303)
        try:
            the_plan = state.decks.plan_selection(sub, picks, versions)
        except DeckError as exc:
            if data.get("box") == "1" and exc.kind == "pick_one":
                return JSONResponse({"ok": False, "message": str(exc)}, status_code=409)
            return _pick_one_page(exc, back, sub, sid)
        stamp = form_stamp(s.session_secret, f"select:{sub}")
        if data.get("box") == "1":
            # the list's script (static/proposals.js) opens the confirm as a box over the page
            # (POPUP-INVENTORY: Apply checked); the page below stays the no-script fallback
            box = _apply_box_html(the_plan, _csrf(s, sid), stamp, versions, back, s.writes_enabled)
            return JSONResponse({"ok": True, "box": box}, headers={"Cache-Control": "no-store"})
        return page(
            "Apply these changes?",
            _confirm_body(the_plan, _csrf(s, sid), stamp, versions, back, s.writes_enabled),
            sub=sub,
            sid=sid,
            current="/proposals",
            head_extra=LIST_STYLE,
        )

    def _pick_one_page(exc: DeckError, back: str, sub: str, sid: str | None) -> Response:
        """A selection with a change and its replacement: refused, the pair named."""
        if exc.kind != "pick_one":
            raise exc
        return page(
            "Apply these changes?",
            smallpage.panel(
                "Apply these changes?",
                smallpage.error_strip(str(exc)),
                smallpage.button("Back to Proposals", back),
            ),
            status=409,
            sub=sub,
            sid=sid,
            current="/proposals",
            heading=False,
            head_extra=smallpage.HEAD,
        )

    @server.custom_route("/proposals/apply", methods=["POST"], include_in_schema=False)
    async def proposals_apply(request: Request) -> Response:
        """The confirm's Apply: the member's one press for the whole selection (batch.py)."""
        sub, sid = current(request)
        if not sub:
            return login_redirect_here(request, "/proposals")
        data = await form(request)
        if isinstance(data, Response):
            return data
        back = _list_back(data.get("back"))
        if not check_csrf(sid, data) or data.get("action") != "apply":
            return small(
                "Form expired",
                smallpage.form_expired(
                    "Reload Proposals", "/proposals", back, nothing="Nothing was applied."
                ),
                status=403,
                sub=sub,
                sid=sid,
            )
        picks = [p for p in (data.get("picks") or "").split(",") if re.fullmatch(r"[A-Za-z0-9_-]{1,64}", p)]
        picks = picks[:MAX_PICKS]
        versions = _picked_versions(data, picks)
        if any(p not in versions for p in picks):  # a change not at the version shown, as on the list
            return RedirectResponse(_with_query(back, "err=changed_some"), status_code=303)
        if submitted_too_soon(s.session_secret, f"select:{sub}", data.get("shown")):
            # Faster than a person reads the confirm (or a stamp that is not ours): nothing is
            # applied and the same confirm is shown again, as the single review page does.
            try:
                state.decks.plan_selection(sub, picks, versions)
            except DeckError as exc:
                return _pick_one_page(exc, back, sub, sid)
            return page(
                "Apply these changes?",
                _confirm_body(
                    state.decks.plan_selection(sub, picks, versions),
                    _csrf(s, sid),
                    form_stamp(s.session_secret, f"select:{sub}"),
                    versions,
                    back,
                    s.writes_enabled,
                ),
                sub=sub,
                sid=sid,
                current="/proposals",
                head_extra=LIST_STYLE,
            )
        current_client.set(BROWSER_CLIENT_ID)
        try:
            run = state.decks.apply_selection(
                sub, picks, via=REVIEW_PAGE, versions=versions, shown=_picked_shown(data, picks)
            )
        except DeckError as exc:
            if exc.kind == "pick_one":
                return _pick_one_page(exc, back, sub, sid)
            code = (
                "writes_disabled_some" if exc.kind == "writes_disabled" and len(picks) > 1 else _err_code(exc)
            )
            return RedirectResponse(_with_query(back, f"err={code}"), status_code=303)
        await state.decks.batches.wait(run["batch_id"], decks_mod.BROWSER_APPLY_WAIT_SECONDS)
        return RedirectResponse(f"/proposals/applied/{run['batch_id']}", status_code=303)

    @server.custom_route("/proposals/applied/{bid}", methods=["GET"], include_in_schema=False)
    async def proposals_applied(request: Request) -> Response:
        bid = request.path_params["bid"]
        sub, sid = current(request)
        if not sub:
            return login_redirect_here(request, "/proposals")
        run = state.decks.batches.get(sub, bid)
        if run is None:
            return page(
                "This result is no longer kept",
                smallpage.panel(
                    "This result is no longer kept",
                    "<p>Each change shows its own outcome on the <a href='/proposals'>Proposals</a> page "
                    "and in History.</p>",
                    smallpage.button("Back to Proposals", "/proposals", primary=True),
                ),
                status=404,
                sub=sub,
                sid=sid,
                current="/proposals",
                heading=False,
                head_extra=smallpage.HEAD,
            )
        # While applying, static/applied-live.js asks for this page every 3 s and swaps in only the
        # rows that changed (no reload, the scroll stays); without scripts the page reloads itself.
        head = (
            LIST_STYLE
            + UNDO_SCRIPT
            + (
                "<noscript><meta http-equiv='refresh' "
                f"content='3;url=/proposals/applied/{quote(bid, safe='')}'></noscript>"
                f"<script src='{APPLIED_LIVE_SCRIPT}' defer></script>"
                if run["state"] == "applying"
                else ""
            )
        )
        return page(
            "Applying" if run["state"] == "applying" else "Applied",
            _result_body(run, _csrf(s, sid)),
            sub=sub,
            sid=sid,
            current="/proposals",
            head_extra=head,
        )

    @server.custom_route("/proposals/undo", methods=["POST"], include_in_schema=False)
    async def proposals_undo(request: Request) -> Response:
        """Undo of an apply (flow G): first what it puts back, and a warning when that is more
        than the apply; then, on the guarded Undo, the restore."""
        sub, sid = current(request)
        if not sub:
            return login_redirect_here(request, "/proposals")
        data = await form(request)
        if isinstance(data, Response):
            return data
        snapshot_id = data.get("snapshot") or ""
        applied = [
            p for p in (data.get("applied") or "").split(",") if re.fullmatch(r"[A-Za-z0-9_-]{1,64}", p)
        ]
        if not check_csrf(sid, data) or data.get("action") not in ("preview", "undo"):
            # Reload the change: its review page when the form names one change, else Proposals
            change = f"/proposals/{applied[0]}" if len(applied) == 1 else "/proposals"
            return small(
                "Form expired",
                smallpage.form_expired(
                    "Reload the change", change, "/proposals", nothing="Nothing was undone."
                ),
                status=403,
                sub=sub,
                sid=sid,
            )
        after_at = int(data["after"]) if is_digits(data.get("after") or "") else 0
        current_client.set(BROWSER_CLIENT_ID)
        if data.get("action") == "undo":
            if submitted_too_soon(s.session_secret, f"undo:{sub}:{snapshot_id}", data.get("shown")):
                return RedirectResponse("/proposals", status_code=303)
            try:
                done = await state.decks.undo(
                    sub, snapshot_id, seen=data.get("deck_seen") or "", applied=applied
                )
            except DeckError as exc:
                return page(
                    "Undo",
                    smallpage.panel(
                        "Undo",
                        smallpage.error_strip(str(exc)),
                        smallpage.button("Back to Proposals", "/proposals"),
                    ),
                    status=409,
                    sub=sub,
                    sid=sid,
                    current="/proposals",
                    heading=False,
                    head_extra=smallpage.HEAD,
                )
            made = state.db.get_proposal(done["proposal_id"], sub) or {}
            back = undo_back(data.get("back"), str(made.get("deck_id") or ""))
            if back and done.get("state") == "applied":  # back where the member pressed Undo
                return RedirectResponse(undone_url(back), status_code=303)
            return RedirectResponse(f"/proposals/{done['proposal_id']}?ok=undone", status_code=303)
        try:
            look = await state.decks.undo_preview(sub, snapshot_id, applied=applied, after_at=after_at)
        except DeckError as exc:
            return page(
                "Undo",
                smallpage.panel(
                    "Undo",
                    smallpage.error_strip(str(exc)),
                    smallpage.button("Back to Proposals", "/proposals"),
                ),
                status=404,
                sub=sub,
                sid=sid,
                current="/proposals",
                heading=False,
                head_extra=smallpage.HEAD,
            )
        stamp = form_stamp(s.session_secret, f"undo:{sub}:{snapshot_id}")
        back = undo_back(data.get("back"), str(look.get("deck_id") or ""))
        return page(
            "Undo this change?",
            _undo_body(look, _csrf(s, sid), stamp, applied, after_at, back),
            sub=sub,
            sid=sid,
            current="/proposals",
            head_extra=LIST_STYLE,
        )

    @server.custom_route("/proposals/{pid}", methods=["GET"], include_in_schema=False)
    async def proposal(request: Request) -> Response:
        pid = request.path_params["pid"]
        sub, sid = current(request)
        if not sub:
            return login_redirect_here(request, f"/proposals/{pid}")
        try:
            p = state.decks.describe(sub, pid)
        except DeckError:
            return page(
                "Proposal not found",
                "<p>This proposal could not be found. It may belong to another account, or its link "
                "may be wrong.</p>"
                f"<p><a class='btn btn-primary' href='/proposals'>{icon('back')} Back to Assistant</a></p>",
                status=404,
                sub=sub,
                sid=sid,
                current="/proposals",
            )
        err = request.query_params.get("err")
        ok = request.query_params.get("ok")
        if ok == "applying" and p["state"] != "applying":
            # The press's address after the apply ended (the page's own updates ask for it, and a
            # reload or Back does): the outcome's notice, never "Applying" over a finished change.
            ok, err = ("applied", None) if p["state"] == "applied" else (None, err or "failed")
        on_top = _failure_on_top(p, err)
        # the stored proposal's own words only, never the URL's, so a crafted link adds nothing
        notice = _err(_page_step(p)) if on_top else _notice(ok, err)
        if not on_top and ok == "applied" and p.get("applied_text"):
            # an account action or binder change says what it did, not that a deck matches
            notice = f"<div class='notice ok'>{html.escape('Applied. ' + p['applied_text'])}</div>"
        title = (
            f"{_new_what(p)}: {p['deck_name']}"
            if p.get("kind") == "create_deck"
            else f"Proposal for {p['deck_name'] or p['deck_id']}"
        )
        stamp = form_stamp(s.session_secret, f"proposal:{sub}:{pid}")
        query = proposals_view.read_query(request.query_params)
        if "show" not in request.query_params and p["state"] != "pending":
            query["show"] = "all"  # a closed one is in the All list, not under Waiting
        others = (
            [r for r in state.db.pending_board(sub, str(p["deck_id"])) if r["id"] != pid]
            if p["state"] == "pending" and is_digits(str(p.get("deck_id") or ""))
            else []
        )
        if p["state"] == "replaced":
            p["replaced_by"] = _replacement(state, sub, pid)
        if getattr(state, "reports", None) is not None:  # simulations of its resulting deck
            p["sim_reports"] = state.reports.for_proposal(sub, pid)
            p["can_test"] = getattr(state.reports, "mf", None) is not None
        close = proposals_view.panel_close_href(query)
        full = request.query_params.get("full") == "1"
        # a failed one keeps its number while no change waiting on the deck took it (heading_no)
        live = (
            state.db.pending_board(sub, str(p["deck_id"]))
            if p["state"] == "failed" and p.get("board_no") and is_digits(str(p.get("deck_id") or ""))
            else others
        )
        number = heading_no(p, live)
        no = f"#{number} " if number else ""
        where = p.get("deck_name") or "your account"
        # While it applies, static/applied-live.js asks for this page every 3 s and swaps in the
        # panel's body (and the list's row) once they change, so the outcome shows without a reload.
        live = " data-applied-live" if p["state"] == "applying" else ""
        panel = ui.side_panel(
            proposal_heading(p, number),
            f"<div id='proposal-live' aria-live='polite'{live}>"
            + notice
            + _proposal_body(
                p,
                _csrf(s, sid),
                stamp,
                step=not on_top,
                others=others,
            )
            + "</div>"
            + (
                ""
                if full
                else "<p class='ui-hint panel-only'>"
                + ui.cap_link("Open as a full page", f"/proposals/{quote(pid, safe='')}?full=1")
                + "</p>"
            ),
            label=f"Proposal {no}for {where}",
            close_href=close,
            back_text="Proposals",
            # its own page (a phone, a Fold, "Open as a full page") has the page's title, which
            # carries the number: the heading under it then says only what changes
            page_title=f"Proposal {no}for {where}",
        )
        if full:
            body = f"<div class='pr-full'>{ui.split('', panel)}</div>"
        else:
            body = ui.split(proposals_view.list_html(state, sub, _csrf(s, sid), query, open_id=pid), panel)
        return page(
            title,
            body,
            sub=sub,
            sid=sid,
            current="/proposals",
            main_class="ui-wide",
            heading=False,
            # While a long apply runs in the background the page updates itself (applied-live.js);
            # without scripts it reloads the plain page, so the "Applying" notice goes once it ends.
            head_extra=(
                "<noscript><meta http-equiv='refresh' "
                f"content='5;url=/proposals/{quote(pid, safe='')}'></noscript>"
                f"<script src='{APPLIED_LIVE_SCRIPT}' defer></script>"
                if p["state"] == "applying"
                else ""
            )
            + DOC_STYLE
            + LIST_STYLE
            + PROPOSALS_STYLE
            + UNDO_SCRIPT,
        )

    @server.custom_route("/proposals/{pid}", methods=["POST"], include_in_schema=False)
    async def proposal_post(request: Request) -> Response:
        pid = request.path_params["pid"]
        sub, sid = current(request)
        if not sub:
            return login_redirect_here(request, f"/proposals/{pid}")
        data = await form(request)
        if isinstance(data, Response):
            return data
        action = data.get("action")
        if not check_csrf(sid, data) or action not in ("apply", "reject", "rest"):
            return page(
                "Proposal",
                _err("This form expired. Reload the page and try again."),
                status=403,
                sub=sub,
                sid=sid,
            )
        if submitted_too_soon(s.session_secret, f"proposal:{sub}:{pid}", data.get("shown")):
            # Faster than a person reads the page (double-clickjacking), or a stamp that is
            # missing or not ours: nothing is applied or rejected and the page is shown again.
            return RedirectResponse(f"/proposals/{pid}", status_code=303)
        current_client.set(BROWSER_CLIENT_ID)  # the audit rows name the browser as the actor
        try:
            if action == "rest":
                # "Propose the rest" of a change that stopped partway: a new proposal to review
                made = await state.decks.propose_rest(sub, pid)
                return RedirectResponse(f"/proposals/{made['proposal_id']}", status_code=303)
            if action == "reject":
                state.decks.reject(sub, pid, via=REVIEW_PAGE)
            else:
                seen = data.get("version") or ""
                row = state.db.get_proposal(pid, sub)
                if not is_digits(seen) and row is not None and row.get("state") == "pending":
                    # Apply refuses a change that is not the version the page showed; a form
                    # without one (an old page, or one made by hand) is refused the same way
                    return RedirectResponse(f"/proposals/{pid}?err=changed", status_code=303)
                at = data.get("seen_status_at") or ""
                result = await state.decks.apply(  # the one path
                    sub,
                    pid,
                    via=REVIEW_PAGE,
                    version=int(seen) if is_digits(seen) else None,
                    # a page drawn before the status field was added sends none: as before
                    shown_status=str(data["seen_status"])[:20] if "seen_status" in data else None,
                    shown_status_at=int(at) if is_digits(at) and len(at) < 16 else None,
                    # a person is at the page: a short wait, then the progress, which updates itself
                    wait=decks_mod.BROWSER_APPLY_WAIT_SECONDS,
                )
        except DeckError as exc:
            # Only a code goes in the URL; _notice maps it to fixed text, so a crafted link cannot
            # put words of its choosing in the page's error box. Failure details are in the result.
            code = _err_code(exc, proposal_exists=state.db.get_proposal(pid, sub) is not None)
            return RedirectResponse(f"/proposals/{pid}?err={code}", status_code=303)
        if action == "reject":
            ok = "rejected"
        else:
            # A large apply keeps running in the background; the page then shows its progress.
            ok = "applying" if result.get("state") == "applying" else "applied"
        return RedirectResponse(f"/proposals/{pid}?ok={ok}", status_code=303)

    # -- completion of the browser sign-in (called from /auth/callback) ----
    async def finish_browser_login(request: Request) -> Response:
        q = request.query_params
        try:
            session, identity = await state.provider.finish_idp_leg(
                state=q.get("state"),
                code=q.get("code"),
                error=q.get("error"),
                cookie_value=request.cookies.get(cookie_name(BROWSER_COOKIE, s)),
            )
        except LoginError as exc:
            return login_failed(exc, "/login")
        nxt = _safe_next(str(session["params"].get("next", "/account")))
        if identity is None:
            return small("Sign-in canceled", smallpage.signin_canceled(login_href(nxt)))
        challenge = session["params"].get("app_challenge")
        if isinstance(challenge, str) and app_signin.CHALLENGE.fullmatch(challenge):
            # The Android app's sign-in: no session in this browser, a one-time code for the app,
            # handed over at the gateway's own address, where the app's Auth Tab closes by itself.
            headers = {"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"}
            back = session["params"].get("app_return")
            scheme = back == app_signin.SCHEME_RETURN
            # a sign-in made during this leg, which the leg asked for (prompt=login, max_age=0)
            fresh_in = session["params"].get("app_fresh") == "1" and app_signin.signed_in_since(
                identity.raw_claims.get("auth_time"), session["params"].get("app_started")
            )
            if scheme and not fresh_in:
                # Any app can open this leg, and the scheme goes back to whichever did: without
                # proof of a sign-in made during the leg, no code. The app finishes in a Custom Tab.
                logger.warning(
                    "app sign-in on the app's scheme refused: the identity provider's ID token %s",
                    "has no auth_time" if "auth_time" not in identity.raw_claims else "shows no new sign-in",
                )
                return RedirectResponse(app_signin.SCHEME_REFUSED, status_code=303, headers=headers)
            # The return page and the Custom Tab's redirect open the app by itself after the
            # person's Continue (app_signin.auto_return); the scheme leg only after a new sign-in,
            # which it has to show above.
            auto = app_signin.auto_return(
                scheme=scheme,
                continued=session["params"].get(app_signin.CONTINUED) == "1",
                new_sign_in=fresh_in,
            )
            code = state.app_signins.issue(  # type: ignore[attr-defined]
                identity.sub,
                challenge,
                nxt,
                fresh=auto,
                grant=session.get("grant_holder"),
                new_sign_in=fresh_in,
            )
            if back == app_signin.INTENT_RETURN and auto:
                # A Custom Tab: Chrome opens an intent: link only from a navigation the person
                # started, which the return page's script is not, so this redirect ends the one
                # their own Continue press started. The link names only the app's package; the
                # page with the button is the fallback for a browser that won't open the app.
                from . import app_page  # imports this module

                fallback = f"{s.public_url.rstrip('/')}{app_signin.RETURN_PATH}?code={code}"
                return RedirectResponse(
                    app_signin.intent_url(code, app_page.app_package(), fallback),
                    status_code=303,
                    headers=headers,
                )
            return RedirectResponse(
                # the retry's Auth Tab on the app's own scheme (no Digital Asset Links check); else
                # the gateway's address: the verified https Auth Tab, or the page with the button
                app_signin.scheme_url(code) if scheme else f"{app_signin.RETURN_PATH}?code={code}",
                status_code=303,
                headers=headers,
            )
        return start_session(identity.sub, nxt, via=None, grant=session.get("grant_holder"))

    @server.custom_route(app_signin.RETURN_PATH, methods=["GET"], include_in_schema=False)
    async def login_app_return(request: Request) -> Response:
        """Where the browser sign-in hands the code back (app_signin.py). The app's Auth Tab takes
        this address and closes before it loads; any other browser shows the page whose button
        opens the app. Showing it does not use the code up: only /login/app does."""
        from . import app_page  # imports this module

        code = request.query_params.get("code", "")
        if app_signin.CODE.fullmatch(code):
            auto = state.app_signins.fresh(code)  # type: ignore[attr-defined]
            first = state.app_signins.first_view(code)  # type: ignore[attr-defined]
            if first is not None:
                # The browser drew the page, so this sign-in did not come back by itself (an Auth
                # Tab never loads it): the member's activity says so, once per code.
                reason = "after a new sign-in" if first.new_sign_in else "no new sign-in"
                state.db.audit("app_signin_tap_page", sub=first.sub, detail={"reason": reason})
            resp = small(
                "Signed in",
                app_signin.return_body(code, app_page.app_package(), auto=auto),
                signin_link=False,
            )
        else:
            resp = small("Sign-in failed", app_signin.expired_body("/"), status=400)
        resp.headers["Cache-Control"] = "no-store"
        resp.headers["Referrer-Policy"] = "no-referrer"
        return resp

    def start_session(
        sub: str, nxt: str, *, via: str | None, grant: str | None, status: int = 302
    ) -> Response:
        """Sign this browser in as ``sub``, with the provider grant its sign-in left at ``grant``
        as the session's own (membership.py)."""
        sid = secrets.token_urlsafe(32)
        ttl = min(
            state.live.seconds("browser_session_ttl"), state.db.session_max_age()
        )  # the Settings page's
        state.db.create_browser_session(sid, sub, ttl)
        if grant and state.membership is not None:
            state.membership.adopt(grant, session_holder(sid))
        state.db.audit("browser_login", sub=sub, detail={"via": via} if via else None)
        resp = RedirectResponse(nxt, status_code=status, headers={"Cache-Control": "no-store"})
        if via is not None:
            resp.delete_cookie(fresh_cookie, path="/", secure=secure, httponly=True, samesite="lax")
        resp.set_cookie(
            session_cookie,
            sid,
            max_age=ttl + SESSION_END_NOTICE,  # kept past the session's end to be told why it ended
            path="/",
            httponly=True,
            secure=secure,
            samesite="lax",
        )
        return resp

    @server.custom_route("/login/app", methods=["POST"], include_in_schema=False)
    async def login_app(request: Request) -> Response:
        """The Android app finishing its browser sign-in: the one-time code and the app's verifier.

        Only the app may post here: the app's user agent, and never from another site's page.
        Without that, someone could sign in as themselves in their own browser, then make a
        victim's browser post their code and verifier, signing the victim in as them."""
        if not in_app() or request.headers.get("sec-fetch-site", "none") not in ("none", "same-origin"):
            resp = small(
                "Sign-in failed",
                smallpage.panel("Sign-in failed", smallpage.p(smallpage.APP_ONLY), smallpage.home()),
                status=403,
            )
            resp.headers["Cache-Control"] = "no-store"
            return resp
        data = await form(request)
        if isinstance(data, Response):
            return data
        pending = state.app_signins.redeem(data.get("code", ""), data.get("verifier", ""))  # type: ignore[attr-defined]
        if pending is None:
            resp = small("Sign-in failed", app_signin.expired_body("/"), status=400)
            resp.headers["Cache-Control"] = "no-store"
            return resp
        return start_session(
            pending.sub, _safe_next(pending.next_path), via="android_app", grant=pending.grant, status=303
        )

    state.finish_browser_login = finish_browser_login  # type: ignore[attr-defined]


# -- helpers -----------------------------------------------------------------
# Headers for a private answer no cache may keep (JSON for the page scripts).
NO_STORE = {"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"}


def press_stamp(s: Any, sub: str) -> str:
    """The render stamp (``shown``) of a page whose own press applies an account action: the
    Account page's profile switches and My collection's Visibility line (profile_page). It is the
    review page's click-timing guard (clickguard.py), by the scope ``press:<sub>``."""
    return form_stamp(s.session_secret, f"press:{sub}")


async def apply_own_press(state: Any, sub: str, pid: str, shown: str | None) -> dict[str, Any]:
    """The member's own press on their signed-in page applies the account action the page just
    proposed (profile_page: the profile fields, the e-mail switches, the new device settings, the
    collection's visibility). It is the review page's press and carries the same guards: the
    caller checked the page's CSRF token, and the render stamp refuses a submit that comes faster
    than a person reads the page. No other route, and never an assistant, applies such a
    proposal (decks.apply refuses kind "action" by any other way)."""
    if submitted_too_soon(state.settings.session_secret, f"press:{sub}", shown):
        raise DeckError("too_soon", "The page was only just drawn. Make the change again.")
    current_client.set(BROWSER_CLIENT_ID)  # the audit rows name the browser as the actor
    return await state.decks.apply(sub, pid, via=REVIEW_PAGE)


def _csrf_key(s: Any, sid: str) -> bytes:
    return hmac.new(s.session_secret.encode(), f"csrf:{sid}".encode(), hashlib.sha256).digest()


def _csrf(s: Any, sid: str | None) -> str | None:
    """This browser session's form token, different on every load (masked.py), so compressed
    pages (compress.py) can't be used to guess it from their sizes (BREACH)."""
    return masked.mask(_csrf_key(s, sid)) if sid else None


def _csrf_matches(s: Any, sid: str | None, given: str) -> bool:
    return bool(sid) and masked.matches(_csrf_key(s, sid or ""), given)


def csrf_form_ok(s: Any, sid: str | None, data: dict[str, str]) -> bool:
    """Whether a posted form's ``csrf`` field is this browser session's token."""
    return _csrf_matches(s, sid, data.get("csrf", ""))


def csrf_header_ok(s: Any, sid: str | None, request: Request) -> bool:
    """Whether a script's ``X-CSRF-Token`` header is this browser session's token."""
    return _csrf_matches(s, sid, request.headers.get("x-csrf-token", ""))


def browser_session(state: Any, request: Request) -> tuple[str | None, str | None]:
    """(subject, session id) for the signed-in person, or (None, None).

    A browser session is only created after a sign-in that passed MTG_REQUIRED_GROUP. Before the
    request reaches here, MembershipMiddleware has asked the identity provider for the person's
    current groups (membership.py) and revoked everything of a removed member, and the recorded
    groups were updated; they are checked again here, so a removal at the provider, a changed
    MTG_REQUIRED_GROUP or an admin disabling the account all lock the session out.
    """
    sid = request.cookies.get(cookie_name(SESSION_COOKIE, state.settings))
    sub = state.db.get_browser_session(sid) if sid else None
    if not sub:
        return None, None
    user = state.db.get_user(sub)
    if user is None or user.get("disabled_at"):
        return None, None  # a disabled account keeps no browser session either
    if not state.settings.grants_access(user["groups"]):
        return None, None
    sync = state.sync
    if sync is not None:
        sync.opened(sub)  # opening the app checks the member's decks on Archidekt (sync.py)
    page = card_size_page(request.url.path)  # each page keeps its own card size
    set_card_size(prefs.card_sizes(state.db, sub, page), page)  # drawn on <html> (theme.render)
    # this request is the member's own page: its Archidekt reads go first (archidekt.page_turn);
    # set after sync.opened, so the deck sync's check started above does not take that turn
    page_turn.set(True)
    return sub, sid


def _length(seconds: int) -> str:
    """A sign-in setting's length in words: "7 days", "12 hours", "30 minutes"."""
    for unit, size in (("day", 86400), ("hour", 3600), ("minute", 60)):
        if (seconds >= size and seconds % size == 0) or unit == "minute":
            return plural(max(1, round(seconds / size)), unit)
    raise AssertionError  # the loop ends on minutes


def signed_out_text(reason: str | None, state: Any) -> str:
    """What the signed-out page says, by why the session ended (db.SESSION_END_REASONS)."""
    if reason == "unused":
        unused = _length(state.live.seconds("browser_session_ttl"))
        return f"Your sign-in on this device ended because it wasn't used for {unused}."
    if reason == "longest":
        longest = _length(state.db.session_max_age())
        return (
            f"Your sign-in on this device reached the longest time a sign-in lasts ({longest}), so it ended."
        )
    if reason == "idp":
        return "The sign-in service asked you to sign in again on this device. Your AI apps stay connected."
    if reason == "removed":
        return (
            "Your account is no longer in the group that may use this gateway, so you were signed out "
            "on every device and your AI apps were disconnected. If that's a mistake, ask the "
            "gateway's admin."
        )
    if reason == "elsewhere":
        return "You signed out on all your devices from another device."
    if reason == "admin":
        return "An admin of this gateway signed you out on every device."
    if reason == "disabled":
        return "An admin turned off your account on this gateway. Ask them to turn it back on."
    return "You are signed out of this gateway."


def quote_next(next_path: str) -> str:
    """A return address made safe (``_safe_next``) and encoded as one query value: its own ``&``
    and ``#`` are escaped, so the whole address, query and all, comes back after the sign-in."""
    from urllib.parse import quote

    return quote(_safe_next(next_path), safe="/?=")


def login_href(next_path: str) -> str:
    """The sign-in link that comes back to ``next_path``: the one way every page builds it."""
    return f"/login?next={quote_next(next_path)}"


def login_redirect(next_path: str) -> Response:
    return RedirectResponse(login_href(next_path), status_code=302)


def login_redirect_here(request: Request, fallback: str = "/account") -> Response:
    """Sign in and come back to this very page. A GET keeps its whole address, path and query
    (a shared thread link, a price alert's ``?open=``, a folder, a filter), so the member lands
    where the link pointed. A POST cannot be replayed after the sign-in, so it comes back to
    ``fallback``, the page its form lives on (0.7.46 audit QG-05)."""
    if request.method in ("GET", "HEAD"):
        return login_redirect(request_path(request))
    return login_redirect(fallback)


def request_path(request: Request) -> str:
    """The request's path with its query, as the browser sent it (same-origin, no host)."""
    query = request.url.query
    return request.url.path + (f"?{query}" if query else "")


def _safe_next(value: str | None) -> str:
    """Only a relative address on this site: never another host (``//evil``) or a backslash a
    browser might read as one. A long query (a search's filters) keeps its whole address."""
    if not value or not value.startswith("/") or value.startswith("//") or "\\" in value:
        return "/account"
    return value[:1000]


MAX_FORM = 16_384

# Notices a redirect may ask for. Only these codes are accepted from ?ok= and ?err=; anything
# else shows nothing, so a link cannot make the page display text of its choosing.
OK_MESSAGES = {
    "linked": "Archidekt account linked. Your assistant can now read your decks.",
    "unlinked": "Unlinked. The gateway's copy of the session was deleted.",
    "applied": "Applied. Archidekt now matches this proposal.",
    "applying": "Applying. Archidekt is updated a step at a time to stay within its limits. You can "
    "leave this page; the progress below updates by itself.",
    "rejected": "Rejected. Nothing was sent to Archidekt.",
    "disconnected": "The app was disconnected.",  # the Account page names the app when it can
    "disconnected_all": "All apps were disconnected.",
    "choices_forgotten": "Done. Every page starts with its usual view again, on all your devices.",
    "mode_manual": "Saved as your default: an assistant that follows it asks you every time.",
    "mode_semi": "Saved as your default: an assistant that follows it applies low-risk changes without "
    "asking (a small deck or binder edit, or a private copy of a deck) and asks for everything else. "
    "A change to one of your decks keeps a snapshot you can restore from History; a binder change "
    "keeps none. Restoring a snapshot does "
    "not put back a deck's folder, tags, cover or custom cards.",
    "mode_auto": "Saved as your default: an assistant that follows it applies changes without asking. "
    "Restoring a snapshot, a commander or companion change, a new deck, an edit of more rows than "
    "Full auto applies by itself, making a deck public or unlisted, any edit of a description that "
    "has formatting, such as "
    "bold text, links or pictures, actions on your Archidekt account, taking custom cards out of a deck "
    "and deleting a deck still wait for you. So does a held change, a change waiting for another "
    "change first, one another app had a hand "
    "in, one that replaces another app's change, or one that another app's waiting change would replace. "
    "When a change waits for "
    "your press, its card and review page say why. A change to one of your decks keeps a snapshot you "
    "can restore from History; a binder change keeps none. Restoring a snapshot does not put back "
    "a deck's folder, tags, cover or custom cards.",
    # 0.7.29: several waiting changes applied with one press (batch.py), and Undo
    "rejected_some": "Rejected. Nothing was sent to Archidekt.",
    "undone": "Undone. The deck is back as it was before that change.",
}
ERR_MESSAGES = {
    "confirm_delete": "Nothing was deleted. Tick the box to confirm, then press Delete my data.",
    "confirm_forget": "Nothing was forgotten. Tick the box to confirm, then press Forget my view choices.",
    "mode_invalid": "That approval mode does not exist, or this gateway does not allow it. Nothing changed.",
    "failed": "This proposal could not be applied. Details are in the result below, if any.",
    "writes_disabled": WRITES_OFF_KEPT,
    "writes_disabled_some": WRITES_OFF_KEPT_MANY,  # a list's selection
    "not_found": "No such proposal for your account.",
    "missing": "Something this proposal needs was not found on Archidekt: a card, a printing, a deck or "
    "a snapshot. Nothing more was changed. The result below names it.",
    "already_applied": "This proposal was already applied; nothing was sent again.",
    "not_pending": "This proposal is no longer pending, so nothing was done.",
    "stale": "Not applied: the deck changed on Archidekt, and this change would now do something "
    "different from what you reviewed. Nothing was sent. It is still waiting, marked Needs a look: "
    "it can't be applied as it is. Ask your assistant to update it, or reject it.",
    "changed": "A newer version of this change was made since you opened it. Nothing was sent. Review "
    "the new version below.",
    "now_held": "This change is held for a reason that came up after you opened this page, so nothing "
    "was sent. The page now says why under Held. Apply it again if you still want it.",
    "changed_some": "One of the checked changes is not the version this page showed, so nothing was "
    "sent. Look over the list again below.",
    "none_selected": "Check at least one waiting change first. Nothing was done.",
    "backup_failed": "The backup copy of the deck could not be made on Archidekt, so nothing was "
    "changed. The proposal is still pending; try again once Archidekt answers.",
    "backup_relink": "The backup copy of the deck could not be made on Archidekt, as Archidekt no "
    "longer accepts the stored session, so nothing was changed. The proposal is still pending: relink "
    "under Account details, then apply it again.",
    "not_linked": "Your Archidekt account is not linked, or Archidekt no longer accepts the stored "
    "session. Relink it under Account details.",
    "forbidden": "Archidekt did not allow this change, so nothing more was changed. The reason is in "
    "the result below. Your Archidekt link is fine; there is no need to relink.",
    "other_account": "This new deck was proposed for another Archidekt account than the one linked now, "
    "so nothing was created. Ask for a new proposal.",
    "verify_mismatch": "Archidekt accepted the change but the deck does not fully match the proposal. "
    "A snapshot of the deck from before the change was kept; see the result below.",
}


async def read_limited(request: Request, limit: int) -> bytes | None:
    """The request body, or None once it is longer than ``limit`` bytes. Stops reading at the
    limit instead of buffering the whole body first."""
    declared = request.headers.get("content-length", "")
    if is_digits(declared) and int(declared) > limit:
        return None
    buf = bytearray()
    async for chunk in request.stream():
        buf += chunk
        if len(buf) > limit:
            return None
    return bytes(buf)


TOO_BIG = object()  # limited_form's answer for a body over its limit


async def limited_form(request: Request, limit: int, **kw: Any) -> Any:
    """The request's form, read only up to ``limit`` bytes (read_limited) whether or not it says
    its length; TOO_BIG past the limit, None when the body is not a form. ``kw`` go to
    ``request.form`` (max_files, max_fields)."""
    body = await read_limited(request, limit)
    if body is None:
        return TOO_BIG
    request._body = body  # request.form() reads the buffered body, never the stream again
    try:
        return await request.form(**kw)
    except Exception:  # noqa: BLE001  # a body that is not a form
        return None


def _err_code(exc: DeckError, *, proposal_exists: bool = False) -> str:
    """The notice code for a failed apply. ``not_found`` from an apply of a proposal that does exist
    means a card, printing, deck or snapshot was missing on Archidekt, not the proposal itself."""
    kind = exc.kind
    if kind == "backup_failed" and exc.extra.get("relink"):
        return "backup_relink"
    if kind == "not_found" and proposal_exists:
        return "missing"
    return kind if kind in ERR_MESSAGES else "failed"


def _err(msg: str) -> str:
    return f"<div class='notice error'>{html.escape(msg)}</div>"


def _ok(msg: str) -> str:
    return f"<div class='notice ok'>{html.escape(msg)}</div>"


# What "Delete my data" deletes, word for word on the Account page's card and on the "Your data
# was deleted" page (db.py MEMBER_TABLES is the code's list; tests keep the two in step).
DELETED_LIST = (
    "proposals, snapshots, test reports, scan sessions, deck covers, your watchlist, your card "
    "models, your push notification and view choices, your Archidekt link, connected assistants and your "
    "sign-in"
)

# Account details (mockup screen 7, 0.7.46): the same grouped list as the Account page, each row
# opening the form it replaces. The two choices the owner has not answered yet, each one constant:
DETAILS = "/account/details"
# each row opens its own small page (False: the row folds its form open on the list itself)
DETAIL_PAGES = True
# the four groups' names, in the list's order
GROUP_NAMES = ("Archidekt", "Assistant", "This gateway", "Your data")
# The sections with a page of their own (DETAIL_PAGES): the address under /account/details, the
# page's title, and the row's icon.
SECTIONS: dict[str, tuple[str, str]] = {
    "archidekt": ("Archidekt account", "link"),
    "profile": ("Archidekt profile", "account"),
    "email": ("Email and alerts on Archidekt", "bell"),
    "defaults": ("New device defaults", "settings"),
    "backups": ("Backup folder", "folder"),
    "notifications": ("Push notifications", "bell"),
    "choices": ("Your view choices", "grid"),
}
# the sections drawn from the member's Archidekt profile (profile_page): only while linked
PROFILE_SECTIONS = ("profile", "email", "defaults")
# Where an old list address's notice belongs (the redirects of 0.7.45 and the app's older links):
# ``?ok=email`` opens Email and alerts, a push notification's ``?ok=notify_saved`` the
# Push notifications page.
NOTICE_SECTIONS = {
    "profile": "profile",
    "picture": "profile",
    "unconfirmed": "profile",
    "email": "email",
    "defaults": "defaults",
    "choices_forgotten": "choices",
    "confirm_forget": "choices",
}


def section_href(section: str, query: str = "", anchor: str = "") -> str:
    """The address of one section: its page, or (DETAIL_PAGES off) its fold on the list."""
    q = f"?{query}" if query else ""
    if DETAIL_PAGES:
        return f"{DETAILS}/{section}{q}{f'#{anchor}' if anchor else ''}"
    return f"{DETAILS}{q}#{anchor or section}"


def notice_section(ok: str | None, err: str | None) -> str | None:
    """The section a notice code belongs to, or None for one the list shows itself."""
    for code in (ok, err):
        if code in NOTICE_SECTIONS:
            return NOTICE_SECTIONS[code]
        if code in notify.CARD_NOTICES:
            return "notifications"
    return None


# The Account details pages: the list's folds and red row, a section's cards, the disclosure as
# a tinted strip, buttons that wrap.
ACCOUNT_CSS = (
    # the way back a level is the shared ui.back_link (account_hub.back_head)
    ".yhub.ydetails{max-width:none;margin:0 auto}"
    # a row that folds open on the list (Your Archidekt lists, What your sign-in shares): its
    # words start under the row's label
    ".ydetails .yfold{padding:0 1rem .9rem calc(1.8rem + 20px);font-size:.95rem;line-height:1.4}"
    ".ydetails .yfold p{margin:.3rem 0}.ydetails .yfold dl.meta{margin:.2rem 0}"
    # a fold narrow in its own text (under 15em: 200% text in the two-column list) puts each value
    # under its key, instead of a 26 px value column (batch 10, AB3)
    ".ydetails .yfold{container-type:inline-size}"
    "@container (max-width:15em){.ydetails .yfold dl.meta{grid-template-columns:1fr}}"
    ".ydetails .yfold .ui-caps{margin:.4rem 0}"
    # a row's value and chevron: the shared list row (account_hub.HUB_CSS, C17), no copy here
    ".ydetails .yme .sub{overflow-wrap:break-word}"
    # the one red row: Delete my data…
    ".ygrp .yrow.ydanger,.ygrp .yrow.ydanger > svg.i{color:var(--danger-text)}"
    # one centred column on every screen (as iOS Settings and the Account page): the groups in the
    # mockup's order (Archidekt, Assistant, This gateway, Your data), not column by column
    ".ydetails .ycols{display:flex;flex-direction:column;align-items:stretch}"
    ".ydetails .ycol{display:contents}"
    ".ydetails .ygrp[data-g='1']{order:1}.ydetails .ygrp[data-g='2']{order:2}"
    ".ydetails .ygrp[data-g='3']{order:3}"
    # a section's page: one card, as wide as the list's column at most; the list itself as wide
    # as the Account page (two columns from 700 px)
    ".acc{max-width:44rem;margin-left:auto;margin-right:auto}"
    ".acc .card{margin-bottom:1rem}"
    ".acc .ui-actions .btn,.acc .ui-actions button{white-space:normal;max-width:100%;text-align:center}"
    ".acc form.inbox{margin:0}.acc form.inbox p{margin:0 0 .5rem}"
    "@media (max-width:599.98px){.acc .ui-actions .btn,.acc .ui-actions button{flex:1 1 auto}}"
)
ACCOUNT_HEAD = f"<style>{ACCOUNT_CSS}</style><script src='{smallpage.SCRIPT}' defer></script>"


async def profile_cards(state: Any, sub: str, csrf: str | None, **kw: Any) -> dict[str, str]:
    """The Archidekt profile sections while Archidekt is linked (profile_page: one read, kept a
    short while), or none. ``kw`` are profile_page.cards' notices and typed values."""
    from . import profile_page

    if not state.decks.status(sub)["linked"]:
        return {}
    now = await profile_page.profile_or_none(state.decks, sub)
    return profile_page.cards(now, csrf, stamp=press_stamp(state.settings, sub), **kw)


async def section_html(
    state: Any,
    sub: str,
    csrf: str | None,
    section: str,
    *,
    ok: str | None = None,
    err: str | None = None,
    open_box: str | None = None,
    saved: str = "",
    profile_error: str = "",
    profile_error_in: str = "",
    profile_values: dict[str, str] | None = None,
    disclosure_read: bool = False,
) -> str:
    """One section's cards: the form the row replaces. ``open_box`` names the box drawn open
    (the old one-press addresses: unlink, picture), ``saved`` what a profile save changed,
    ``profile_error``/``profile_error_in`` Archidekt's refusal and the card it belongs to,
    ``profile_values`` what was typed, kept in the fields after a refusal."""
    csrf_in = f"<input type='hidden' name='csrf' value='{html.escape(csrf or '')}'>"
    if section == "archidekt":
        return _archidekt_card(state, sub, csrf_in, open_box=open_box, disclosure_read=disclosure_read)
    if section == "backups":
        return await backup_place.card_html(state.decks, sub, csrf_in, ok=ok, error=profile_error)
    if section in PROFILE_SECTIONS:
        cards = await profile_cards(
            state,
            sub,
            csrf,
            ok=ok or "",
            saved=saved,
            error=profile_error,
            error_in=profile_error_in,
            values=profile_values,
            open_box=open_box,
            heading=False,
        )
        if section == "profile":  # what stays on Archidekt, at the foot of the profile page
            return cards.get("profile", "") + cards.get("only", "")
        return cards.get(section, "")
    if section == "notifications":
        return notify.account_card_html(state, sub, csrf_in, ok=ok, err=err, heading=False)
    if section == "choices":
        return _forget_choices_card(csrf_in)
    return ""


async def details_html(
    state: Any, sub: str, csrf: str | None, *, open_box: str | None = None, **section_kw: Any
) -> str:
    """The list: the member at the top, then the four groups, balanced into two columns on a wide
    screen as the Account page is. With DETAIL_PAGES off every section folds open under its row
    (``section_kw`` are the sections' notices)."""
    info = state.decks.status(sub)
    user = state.db.get_user(sub) or {}
    linked = bool(info["linked"])
    csrf_in = f"<input type='hidden' name='csrf' value='{html.escape(csrf or '')}'>"
    folds: dict[str, str] = {}
    if not DETAIL_PAGES:
        for name in SECTIONS:
            if linked or name not in PROFILE_SECTIONS:
                folds[name] = await section_html(state, sub, csrf, name, open_box=open_box, **section_kw)

    def row(section: str, value: str = "") -> str:
        title, ic = SECTIONS[section]
        if section in folds:
            return _yfold(title, ic, folds[section], value=value, rid=section)
        return _yrow(title, ic, href=section_href(section), value=value)

    who = ui.breakable(user.get("email") or user.get("preferred_username") or sub)
    writes = "on" if info["writes_enabled"] else "off"
    me = (
        "<div class='yme'><img class='av' src='/account/avatar' alt='' width='56' height='56'>"
        f"<span class='who'><b>{html.escape(display_name(user) or 'You')}</b>"
        f"<span class='sub'>{ui.facts([who, f'Archidekt writes {writes}'], html=True)}</span></span></div>"
    )
    archidekt = [
        row("archidekt", f"{info['archidekt_username']} · linked" if linked else "Not linked"),
    ]
    if linked:
        archidekt += [row("profile"), row("email"), row("defaults"), _lists_fold(sub)]
    apps = assistants.connected(state.db, sub)
    n = len(apps)
    default = state.decks.mode_of(sub)
    # the default for new assistants (each one can have its own, on the Assistants page), named as
    # its own page names it, and saying which assistant does not follow it (independent review 2, M4)
    own = [a for a in apps if a.mode is not None and a.mode != default]
    differs = (
        ""
        if not own
        else f" · {own[0].name} has its own"
        if len(own) == 1
        else f" · {len(own)} assistants have their own"
    )
    assistant = [
        _yrow(
            "Assistants", "shield", href=assistants.PAGE, value=f"{n} connected" if n else "Not connected yet"
        ),
        _yrow(
            "Default for new assistants",
            "shield",
            href=assistants.DEFAULT_PAGE,
            value=modes.MODE_LABELS.get(default, "") + differs,
        ),
    ]
    assistant.append(row("notifications", _notifications_value(state, sub)))
    gateway = [
        _yfold("What your sign-in shares", "account", _identity_details(user), rid="identity"),
        _yfold(
            "Archidekt writes",
            "edit",
            _writes_fold(info["writes_enabled"]),
            value="On" if info["writes_enabled"] else "Off",
            rid="writes",
        ),
        # where the gateway keeps its backup copies on Archidekt: moved or renamed there
        *([row("backups", state.decks.backup_folder)] if linked else []),
        # the price alert every card the member watches gets (mockup screen 8): its box on the
        # watchlist, one press from here
        _yrow(
            "Price alert defaults",
            "tag",
            href="/binder/settings",
            value=_alert_defaults_value(state, sub),
        ),
        row("choices"),
    ]
    data = [
        _yrow(
            "Sign out on all my devices…",  # it asks first in a box, as its neighbours (L10)
            "x",
            href=f"{DETAILS}?signout=1",
            attrs=ui.box_open_attr("signout"),
            chev=False,
        )
    ]
    if linked:
        data.append(
            _yrow(
                "Unlink Archidekt…",
                "link",
                href=f"{DETAILS}?unlink=1",
                attrs=ui.box_open_attr("unlink"),
                chev=False,
            )
        )
    data.append(
        _yrow(
            "Delete my data…",
            "trash",
            href=f"{DETAILS}?delete=1",
            attrs=f"id='delete-data' {ui.box_open_attr('delete')}",
            cls="ydanger",
            chev=False,
        )
    )
    # Two columns on a wide screen, even (the owner: balanced columns; review 2, L10): Archidekt over
    # Your data, Assistant over This gateway (the mockup's Archidekt over This gateway stood 9
    # rows against 6); one under the other on a phone in the mockup's order, Your data (the
    # actions that ask first) last.
    cols = [
        [(0, GROUP_NAMES[0], archidekt, ""), (3, GROUP_NAMES[3], data, "")],
        [(1, GROUP_NAMES[1], assistant, "apps"), (2, GROUP_NAMES[2], gateway, "")],
    ]
    s = state.settings
    boxes = _signout_box(csrf_in, open=open_box == "signout") + _delete_box(
        csrf_in, s.backup_keep_days if s.backup_dir is not None else None, open=open_box == "delete"
    )
    if linked:
        boxes += _unlink_box(csrf_in, open=open_box == "unlink")
    # an old link to a part of the list (#notifications, #profile, …) opens that section's page
    # (static/pages.js); the list's own folds (#lists, #identity, #writes, #apps) stay
    parts = {
        "notifications": "notifications",
        "summary": "notifications",
        "profile": "profile",
        "picture": "profile",
        "archidekt-only": "profile",
        "email": "email",
        "defaults": "defaults",
        "archidekt": "archidekt",
        "archidekt-disclosure": "archidekt",
        "choices": "choices",
    }
    pages = {k: section_href(v) for k, v in parts.items()} if DETAIL_PAGES else {}
    return (
        "<div class='acc acc-list'>"
        f"<div class='yhub ydetails' data-section-pages='{html.escape(json.dumps(pages))}'>"
        + me
        + "<div class='ycols'>"
        + "".join(f"<div class='ycol'>{''.join(_ygroup(g) for g in c)}</div>" for c in cols)
        + f"</div></div>{boxes}</div>"
    )


def _yrow(
    label: str, ic: str, *, href: str, value: str = "", attrs: str = "", cls: str = "", chev: bool = True
) -> str:
    """A row that opens a page or a box: the icon, the label, its value at the right, and a
    chevron where it opens a page."""
    val = ui.row_value(value)
    ch = f"<span class='ch'>{icon('chev')}</span>" if chev else ""
    a = f" {attrs}" if attrs else ""
    c = f" {cls}" if cls else ""
    return (
        f"<a class='yrow{c}' href='{html.escape(href)}'{a}>{icon(ic)}"
        f"<span class='lbl'>{html.escape(label)}</span>{val}{ch}</a>"
    )


def _yfold(label: str, ic: str, body: str, *, value: str = "", rid: str = "") -> str:
    """A row that folds open in place (as Theme on the Account page): ``body`` under the row."""
    val = ui.row_value(value)
    i = f" id='{rid}'" if rid else ""
    return (
        f"<details class='yrow'{i}><summary>{icon(ic)}<span class='lbl'>{html.escape(label)}</span>{val}"
        f"<span class='ch'>{icon('chev')}</span></summary><div class='yfold'>{body}</div></details>"
    )


def _ygroup(g: tuple[int, str, list[str], str]) -> str:
    gid = f" id='{g[3]}'" if g[3] else ""
    return (
        f"<section class='ygrp' data-g='{g[0]}'{gid}><h2 class='ui-group'>{html.escape(g[1])}</h2>"
        f"<div class='rows'>{''.join(g[2])}</div></section>"
    )


def _notifications_value(state: Any, sub: str) -> str:
    """The Push notifications row's value: On or Off, or "Alerts only" on a gateway with no
    notification server (each type's alerts still show under Alerts)."""
    n = state.notifier
    if n is None or not n.enabled:
        return "Alerts only"
    p = notify.prefs(state.db, sub)
    return "On" if p["ntfy_on"] and bool(p["ntfy_topic"]) else "Off"


def _alert_defaults_value(state: Any, sub: str) -> str:
    """The Price alert defaults row's value, short enough for one line beside its label
    (independent review 2, L10): "10% under, 20% over", "5% move, Below $2.00"; the box says it
    in full. Commas, not dots: the row wraps at 320 px and a dot may not end or start a line."""
    from . import prefs, watchlist_page

    alerts = prefs.alert_defaults(state.db, sub)
    parts = [
        f"{alerts[k]:g}% {word}"
        for k, word in (("drop", "under"), ("rise", "over"), ("pct", "move"))
        if alerts.get(k) is not None
    ]
    parts += [
        f"{word} {watchlist_page.money(alerts[k], 'usd')}"
        for k, word in (("above", "Above"), ("below", "Below"))
        if alerts.get(k) is not None
    ]
    return ", ".join(parts) or "None"


def _writes_fold(on: bool) -> str:
    """Archidekt writes, folded under its row: the label and the same words as the deck page's
    writes-off texts, with no variable names."""
    return (
        f"<p>{ui.label('On', 'green', 'check') if on else ui.label('Off', 'grey', 'x')}</p>"
        "<p class='muted small'>Set for the whole gateway by the person who runs it. While they are "
        "off, changes can be reviewed but not applied.</p>"
    )


def account_response(
    page: Any,
    body: str,
    sub: str,
    sid: str | None,
    *,
    status: int = 200,
    section: str | None = None,
) -> Response:
    """An Account details page rendered: the list, or one section's page (its way back is the
    list). Its own style and scripts (pages.js, profile.js), and a page policy that lets the
    chosen picture show before it is sent (a blob: address)."""
    from .profile_page import CSS as PROFILE_CSS

    if section:
        title = SECTIONS[section][0]
        # back to the list, as a phone's settings go back a level
        head = account_hub.back_head(DETAILS, "Account details", title)
    else:
        title = "Account details"
        head = account_hub.back_head("/account", "Account", "Account details")
    resp = page(
        title,
        head + body,
        sub=sub,
        sid=sid,
        status=status,
        current=DETAILS,
        heading=False,
        main_class="ui-narrow",
        head_extra=ACCOUNT_HEAD + f"<style>{PROFILE_CSS}{account_hub.HUB_CSS}{assistants.CSS}</style>"
        "<script src='/static/profile.js' defer></script>",
    )
    resp.headers["Content-Security-Policy"] = ACCOUNT_CSP
    return resp


ACCOUNT_CSP = DEFAULT_CSP.replace("img-src 'self'", "img-src 'self' blob:")


def _notice(ok: str | None, err: str | None) -> str:
    if ok in OK_MESSAGES:
        return f"<div class='notice ok'>{html.escape(OK_MESSAGES[ok])}</div>"
    if ok in notify.ACCOUNT_OK:
        return f"<div class='notice ok'>{html.escape(notify.ACCOUNT_OK[ok])}</div>"
    if err in ERR_MESSAGES:
        return _err(ERR_MESSAGES[err])
    if err in notify.ACCOUNT_ERR:
        return _err(notify.ACCOUNT_ERR[err])
    return ""


def _badge(state: str) -> str:
    return {
        "applied": "ok",
        "pending": "warn",
        "failed": "danger",
        "expired": "",
        "applying": "warn",
        "rejected": "",
    }.get(state, "")


def _when(ts: int | None) -> str:
    return time_html(ts)


def actor_html(label: str | None) -> str:
    """An actor label (decks.actor_label) as a badge: the app's registered name, with its client
    id in the tooltip; the member's own browser and the administrator as they are."""
    if not label:
        return ""
    m = re.fullmatch(r"app: (.+) \((.+)\)", label)
    if m:
        return f"<span class='badge' title='{html.escape(label)}'>app: {html.escape(m.group(1))}</span>"
    if label.startswith("app: "):  # no registered name: never the raw client id
        return f"<span class='badge' title='{html.escape(label)}'>an assistant</span>"
    return f"<span class='badge' title='{html.escape(label)}'>{html.escape(label)}</span>"


def _lists_fold(sub: str) -> str:
    """Your Archidekt lists, folded under its row: the account-wide lists that shape decks with
    the counts known so far (each count comes from that tab's last read, account_lists.counts),
    one press from Binder › Lists (mockup screen 8); the pinned cards keep their own page there."""
    from . import account_lists  # (imports archidekt first: not at the top)
    from .lists_page import ACCOUNT_TABS, HUB, PAGE, WANTS

    counts = account_lists.counts(sub)
    words = {
        "templates": ("category template", "category templates"),
        "default_categories": ("card with default categories", "cards with default categories"),
        "color_tags": ("color tag", "color tags"),
        "custom_cards": ("custom card", "custom cards"),
        "collection_tags": ("binder tag", "binder tags"),
    }
    parts = []
    for t in ACCOUNT_TABS:
        n = counts.get(t.kind)
        one, many = words[t.kind]
        text = many if n is None else f"{n:,} {one if n == 1 else many}"
        parts.append(ui.cap_link(text, f"{PAGE}/{t.slug}"))
    body = (
        "<p>Lists that shape every deck, kept on Archidekt:</p>"
        f"<p class='ui-caps'>{''.join(parts)}</p>"
        f"<p class='muted'>The cards you pin on Archidekt: "
        f"{ui.text_link('Pinned cards', WANTS)}.</p>"
        f"<div class='ui-actions'><a class='btn' href='{HUB}'>{icon('list')} Open Binder › Lists</a>"
        "</div>"
    )
    return _yfold("Your Archidekt lists", "list", body, rid="lists")


def _unlink_box(csrf_in: str, *, open: bool = False) -> str:
    """Unlink Archidekt: the box behind the list's row and the Archidekt account page's button."""
    return ui.box(
        "unlink",
        "Unlink Archidekt?",
        f"<form id='unlinkf' class='inbox' method='post' action='/account'>{csrf_in}"
        "<input type='hidden' name='action' value='unlink'>"
        "<p>The gateway deletes its copy of your Archidekt session at once. Whether the session "
        "also stops working on Archidekt's side is not known. Your decks on Archidekt are not "
        "touched.</p></form>",
        actions=[
            ui.box_button("Keep it", cancel=True),
            ui.box_button("Unlink and delete stored session", kind="danger-solid", form="unlinkf"),
        ],
        open=open,
        close_href=DETAILS,
    )


def _archidekt_card(
    state: Any, sub: str, csrf_in: str, *, open_box: str | None = None, disclosure_read: bool = False
) -> str:
    """Archidekt account: while linked, whose account, when, and what linking gives this gateway
    (folded), with Unlink behind its box; otherwise the Link form under the disclosure.
    ``disclosure_read`` (the form came back after a failed link the member had already ticked)
    leaves the disclosure open and unlocked."""
    info = state.decks.status(sub)
    if info["linked"]:
        expires = _when(info.get("link_expires_at"))
        return (
            "<div class='card' id='archidekt'>"
            f"<p>Linked to <strong>{html.escape(info['archidekt_username'] or '')}</strong> "
            f"{ui.label('Active', 'green', 'check')}</p>"
            f"<p class='muted small'>Linked {ui.when(info['linked_at'])}. "
            f"Last used {ui.when(info['last_used_at']) or 'never'}."
            + (f" Archidekt's session stops working on {expires}; then you link again." if expires else "")
            + "</p>"
            "<div class='ui-actions'>"
            + ui.box_opener(
                "Unlink and delete stored session", f"{DETAILS}?unlink=1", "unlink", kind="danger"
            )
            + "</div>"
            "<p class='muted small'>Unlinking deletes the gateway's copy of the session at once. "
            "Whether the session also stops working on Archidekt's side is not known.</p>"
            f"{link_disclosure.linked_html(_sweep_on(state))}"
            f"{_unlink_box(csrf_in, open=open_box == 'unlink')}</div>"
        )
    return (
        "<div class='card' id='archidekt'><h2>Link your Archidekt account</h2>"
        f"{link_disclosure.form_html(_sweep_on(state), read=disclosure_read)}"
        f"<form method='post' autocomplete='off'>{csrf_in}"
        "<input type='hidden' name='action' value='link'>"
        "<label for='l'>Archidekt username or email</label>"
        "<input id='l' type='text' name='archidekt_login' required autocomplete='username'>"
        "<label for='p'>Archidekt password</label>"
        "<input id='p' type='password' name='archidekt_password' required "
        "autocomplete='current-password'>"
        # the fold above says what opening it does; static/disclosure.js keeps the box locked
        # until the detail was opened
        "<label class='check'><input type='checkbox' name='accept_risk' value='1' required> "
        f"<span>{html.escape(link_disclosure.ACKNOWLEDGE)}</span></label>"
        "<button class='primary'>Link account</button></form></div>"
    )


def _identity_details(user: dict[str, Any]) -> str:
    """What the sign-in service told the gateway about this person, for their eyes only. The
    assistant gets far less (whoami: a display name; never the email or groups)."""
    groups = [str(g) for g in (user.get("groups") or [])]
    rows = [
        ("Name", user.get("name")),
        ("Username", user.get("preferred_username")),
        ("Email", user.get("email")),
        ("Groups", ", ".join(groups) if groups else None),
    ]
    facts = "".join(f"<dt>{k}</dt><dd>{ui.breakable(str(v))}</dd>" for k, v in rows if v)
    return (
        f"<dl class='meta'>{facts or '<dt>Nothing</dt><dd></dd>'}</dl>"
        "<p class='muted small'>The gateway uses your groups only to check you may use it. "
        "Your assistant is told your name and nothing else from this list.</p>"
    )


def _sweep_on(state: Any) -> bool:
    """Whether this gateway runs the removed-member clean-up (idp_sweep.py)."""
    sweep = state.sweep
    return bool(sweep is not None and sweep.enabled)


# Under an approval mode above the gateway's cap
NOT_ALLOWED = "<span class='small muted'> (not allowed on this gateway)</span>"


def _mode_card(state: Any, sub: str, csrf_in: str, *, primary: bool = True) -> str:
    """The member's default approval mode (modes.py), on Assistants › Default for new assistants:
    every assistant starts with it and follows it until given its own (assistants.py). Three radio
    choices, the current one checked,
    choices above the gateway's cap shown disabled. A tight list (the owner, 2026-10-22): each choice
    is one row, its name, with what it means in a fold opened by the chevron at the row's end.
    The whole warning (AUTO_WARNING) is in the two auto modes' details, and nowhere else on the
    page: no line about it under the list (the owner, 2026-10-23, "line hide").
    ``primary`` makes Save the page's orange button (not while Link account is)."""
    live = state.decks.live  # the admin's Settings page values, read now
    current = state.decks.mode_of(sub)
    big = int(live.get("auto_big_edit_rows"))
    rows = int(live.get("auto_apply_max_rows"))
    choices = []
    for mode in modes.MODES:
        allowed = modes.rank(mode) <= modes.rank(str(live.get("approval_mode_max")))
        label = html.escape(modes.MODE_LABELS[mode])
        body = ""
        for lead, points in modes.mode_points(mode, max_rows=rows, big_rows=big):
            cls = " class='warn'" if lead == modes.AUTO_WARNING else ""
            body += f"<p{cls}>{html.escape(lead)}</p>"
            if points:
                body += "<ul>" + "".join(f"<li>{html.escape(p)}</li>" for p in points) + "</ul>"
        choices.append(
            f"<div class='mode-opt{'' if allowed else ' off'}'><label class='mode-pick'>"
            f"<input type='radio' name='mode' value='{mode}'{' checked' if mode == current else ''}"
            f"{'' if allowed else ' disabled'}><span>{label}"
            f"{'' if allowed else NOT_ALLOWED}</span></label>"
            f"<details class='mode-info'><summary title='What this mode does'>"
            "<span class='disc round'></span>"
            f"<span class='sr-only'>What this mode does: {label}</span></summary>"
            f"<div class='mode-body'>{body}</div></details></div>"
        )
    return (
        "<div class='card' id='mode'><h2>Approval mode</h2>"
        "<p>How much an assistant may change on Archidekt without asking you first. A newly connected "
        "assistant starts with this, and every assistant you have not given its own mode follows it. "
        "It applies to your account only, and to nobody else.</p>"
        f"<form method='post' action='/account'>{csrf_in}"
        "<input type='hidden' name='action' value='approval_mode'>"
        f"<div class='mode-list'>{''.join(choices)}</div>"
        f"<div class='ui-actions form-save'><button class='{'primary' if primary else 'btn-plain'}'>"
        "Save approval mode</button></div></form></div>"
    )


def _forget_choices_card(csrf_in: str) -> str:
    """Once view choices follow the account, signing out no longer resets them; this does. The
    button opens the box every action that can't be undone asks in (ui.box: Cancel, then Forget;
    audit D17); without scripts the box is a plain panel under the card."""
    return (
        "<div class='card' id='choices'>"
        "<p>Your views, card size, stats choices and dismissed tips follow your "
        "account to every device. Light or dark mode stays on each device.</p>"
        "<div class='ui-actions'><button type='button' class='btn-plain' "
        f"{ui.box_open_attr('forget-choices')}>Forget my view choices…</button></div></div>"
        + ui.box(
            "forget-choices",
            "Forget your view choices?",
            f"<form id='forgetf' method='post'>{csrf_in}"
            "<input type='hidden' name='action' value='forget_choices'>"
            "<input type='hidden' name='confirm' value='yes'>"
            "<p>Every device goes back to the usual views, card size, stats choices and tips. "
            "Light or dark mode stays as it is on each device.</p></form>",
            actions=[
                ui.box_button("Keep them", cancel=True),
                ui.box_button("Forget my view choices", kind="danger-solid", form="forgetf"),
            ],
            close_href=section_href("choices"),
        )
    )


def _signout_box(csrf_in: str, *, open: bool = False) -> str:
    """Sign out on all my devices asks first (the owner, 2026-10-28: every action that can't be undone
    asks in a box): the same /logout form the card's button posted, inside the box."""
    return ui.box(
        "signout",
        "Sign out on all my devices?",
        f"<form id='signoutf' class='inbox' method='post' action='/logout'>{csrf_in}"
        "<p>Every browser and the Android app where you are signed in to this gateway are signed "
        "out, this one too. Connected assistants keep working; disconnect them under Assistants.</p>"
        "</form>",
        actions=[
            ui.box_button("Keep them", cancel=True),
            "<button type='submit' class='danger' form='signoutf' name='everywhere' value='1' "
            f"data-busy-text='Signing out…'>{icon('x')}Sign out on all my devices</button>",
        ],
        open=open,
        close_href=DETAILS,
    )


def _delete_box(csrf_in: str, backup_days: int | None = None, *, open: bool = False) -> str:
    """Deleting your data is as easy to find as everything else on the list: no hiding it, no
    guilt-trip wording. The red row "Delete my data…" opens this box, which says what goes, and
    holds the tick and the solid red final button (as Admin › Users' Delete data…)."""
    kept = (
        f" Nightly database backups keep a copy until they age out after {backup_days} days."
        if backup_days
        else ""
    )
    return ui.box(
        "delete",
        "Delete my data?",
        f"<form id='deletef' class='inbox' method='post' action='/account'>{csrf_in}"
        "<input type='hidden' name='action' value='delete_data'>"
        f"<p>Delete everything this gateway keeps for your account: {DELETED_LIST}.{kept}</p>"
        "<p>Everything this gateway keeps for your account is deleted and you are signed out. Your "
        "decks on Archidekt are not touched. This can't be undone.</p>"
        "<label class='check'><input type='checkbox' id='delete-tick' name='confirm' value='yes' required>"
        "<span>Yes, delete my data from this gateway</span></label></form>",
        actions=[
            ui.box_button("Keep it", cancel=True),
            # static/pages.js keeps it disabled until the tick; without scripts `required` holds the form
            ui.box_button(
                "Delete my data", kind="danger-solid", form="deletef", attrs="data-enabled-by='delete-tick'"
            ),
        ],
        open=open,
        close_href=DETAILS,
    )


# What a lists proposal's row is called on the review page (account_lists.KINDS)
LIST_LABELS = {
    "templates": "Template",
    "default_categories": "Default categories",
    "color_tags": "Color tag",
    "pins": "Pin",
    "custom_cards": "Custom card",
    "collection_tags": "Binder tag",
}


def _li(kind: str, label: str, name_html: str, qty_html: str = "") -> str:
    return (
        f"<li class='{kind}'><span class='act'>{html.escape(label)}</span>"
        f"<span class='name'>{name_html}</span><span class='qty'>{qty_html}</span></li>"
    )


def _was_now(was: Any, now: Any) -> str:
    return f"<span class='was'>{html.escape(str(was))}</span> &rarr; {html.escape(str(now))}"


def _restore_count(r: dict[str, Any]) -> str:
    """A restore head's count: its review lines, or (saved before that) its write entries."""
    if "changes" in r:
        n = int(r.get("changes") or 0)
        return f"{n} change{'' if n == 1 else 's'}"
    return f"{r.get('rows', 0)} rows"


def _change_rows(rows: list[dict[str, Any]] | None, diff: str) -> tuple[str, dict[str, int], int]:
    """Render a proposal's structured review rows (``decks.row_line`` describes each kind) as
    list items; return (html, counts by kind, net card delta).

    Rows are rendered from their fields, never from the text diff, so no card name, category or
    deck name can pass itself off as another row. A proposal stored before rows existed shows its
    diff lines verbatim, one plain item per line.
    """
    out: list[str] = []
    counts = {"add": 0, "del": 0, "chg": 0, "cat": 0}
    net = 0
    if rows is None:
        for line in filter(None, (ln.strip() for ln in diff.splitlines())):
            # "+1 Opt" / "-2 Opt": Add 1 Opt / Remove 2 Opt, as every count change reads (owner's
            # pass-4 answer Q16: never "Change +1")
            m = re.fullmatch(r"([+-])(\d+) (.+)", line)
            if m:
                grow = m.group(1) == "+"
                counts["add" if grow else "del"] += 1
                net += int(m.group(2)) if grow else -int(m.group(2))
                text = html.escape(f"{m.group(2)} {m.group(3)}")
                out.append(_li("add" if grow else "del", "Add" if grow else "Remove", text))
                continue
            counts["chg"] += 1
            out.append(_li("chg", "Change", html.escape(line)))
        return "".join(out), counts, net
    for r in rows:
        kind = r.get("kind")
        name = html.escape(row_label(r) + (" (the deck's companion)" if r.get("companion_card") else ""))
        if kind == "add":
            qty = int(r.get("qty") or 0)
            counts["add"] += 1
            net += qty
            out.append(_li("add", "Add", name, f"+{qty}"))
        elif kind == "remove":
            qty = int(r.get("qty") or 0)
            counts["del"] += 1
            net -= qty
            out.append(_li("del", "Remove", name, f"-{qty}"))
        elif kind == "change":
            before, after = int(r.get("before") or 0), int(r.get("after") or 0)
            delta = after - before
            counts["chg"] += 1
            net += delta
            # the owner's pass-4 answer Q16: a count change reads "Add 1 X" / "Remove 1 X" (the Add and
            # Remove rows' look), never "Change +1/-1"; the copies before and after follow it
            grow = delta >= 0
            out.append(
                _li(
                    "add qtychg" if grow else "del qtychg",
                    "Add" if grow else "Remove",
                    f"{abs(delta)} {name}",
                    f"{'+' if grow else '-'}{abs(delta)} "
                    f"<span class='small'>(<span class='sr-only'>copies </span>"
                    f"<span class='was'>{before}</span> &rarr; {after})</span>"
                    + (
                        " " + html.escape(commander_stays_text(r["fold"]))
                        if isinstance(r.get("fold"), dict)
                        else ""
                    ),
                )
            )
        elif kind == "category" and r.get("leaves"):
            # Moved into a category the deck does not count (Maybeboard, Sideboard): the copies
            # leave the deck proper, so this is shown and counted as a removal.
            qty = int(r.get("leaves") or 0)
            counts["del"] += 1
            net -= qty
            out.append(
                _li(
                    "del",
                    "Move out of deck",
                    name,
                    _was_now(r.get("before", ""), r.get("after", "")) + f" (leaves the deck, -{qty})",
                )
            )
        elif kind == "category":
            counts["cat"] += 1
            out.append(_li("chg", "Category", name, _was_now(r.get("before", ""), r.get("after", ""))))
        elif kind == "commander":
            counts["cat"] += 1
            texts = commander_row_texts(r)
            out.append(
                _li(
                    "chg",
                    "Commander",
                    html.escape(str(r.get("after", ""))),
                    html.escape(" ".join(texts))
                    if texts
                    else _was_now(r.get("before", ""), r.get("after", "")),
                )
            )
        elif kind == "finish":
            counts["cat"] += 1
            out.append(_li("chg", "Finish", name, _was_now(r.get("before", ""), r.get("after", ""))))
        elif kind in ("label", "mana_value", "companion", "back_face"):
            counts["cat"] += 1
            where = " (maybeboard/sideboard)" if r.get("zone") == "side" else ""
            out.append(
                _li(
                    "chg",
                    {
                        "label": "Color tag",
                        "mana_value": "Custom mana value",
                        "companion": "Companion",
                        "back_face": "Show back face",
                    }[kind],
                    name + html.escape(where),
                    _was_now(r.get("before", ""), r.get("after", "")),
                )
            )
        elif kind == "printing":
            counts["cat"] += 1
            out.append(_li("chg", "Printing", name, _was_now(r.get("before", ""), r.get("after", ""))))
        elif kind == "clone":
            out.append(
                _li(
                    "add",
                    "Clone",
                    html.escape(str(r.get("name", ""))),
                    html.escape(
                        f"copy of {r.get('source', '')}, {plural(int(r.get('cards') or 0), 'card')}, private"
                    ),
                )
            )
        elif kind == "new_deck":
            visibility = "private" if r.get("private") else "PUBLIC"
            what = (
                f"{plural(int(r.get('cards') or 0), 'card')}, {visibility}; {r['package']}"
                if r.get("package")
                else f"{r.get('format', '')}, {plural(int(r.get('cards') or 0), 'card')}, {visibility}"
            )
            if r.get("folder"):
                what += f"; in folder “{r['folder']}”"
            out.append(
                _li(
                    "chg",
                    "New card package" if r.get("package") else "New deck",
                    html.escape(str(r.get("name", ""))),
                    html.escape(what),
                )
            )
        elif kind == "action":
            # an Archidekt account action (actions.py): what happens, the comment text in full
            # (as it will be posted, and what it replaces or deletes) and whether it can be undone
            counts["chg"] += 1
            extra = ""
            if r.get("before_text"):
                extra += (
                    "<span class='small muted'>Now:</span>"
                    f"<blockquote class='said'>{html.escape(str(r['before_text']))}</blockquote>"
                )
            if r.get("after_text"):
                extra += (
                    "<span class='small muted'>Will say:</span>"
                    f"<blockquote class='said'>{html.escape(str(r['after_text']))}</blockquote>"
                    + _formatted_preview(r)
                )
            if r.get("note"):
                extra += f"<span class='small'>{html.escape(str(r['note']))}</span>"
            out.append(
                _li(
                    "del action" if r.get("cannot_undo") else "chg action",
                    str(r.get("label") or "Action"),
                    html.escape(str(r.get("text") or "")) + extra,
                    "Can't be undone on Archidekt" if r.get("cannot_undo") else "",
                )
            )
        elif kind == "list":
            # a change to one of the member's account-wide lists (account_lists.py)
            counts["chg"] += 1
            note = f"<span class='small'>{html.escape(str(r['note']))}</span>" if r.get("note") else ""
            out.append(
                _li(
                    "del action" if r.get("destructive") else "chg action",
                    LIST_LABELS.get(str(r.get("list")), "List"),
                    html.escape(str(r.get("text") or "")) + note,
                    "Waits for your press" if r.get("destructive") else "",
                )
            )
        elif kind == "custom_card":
            # one of the member's custom cards in the deck (decks.custom_card_line says it all)
            before, after = int(r.get("before") or 0), int(r.get("after") or 0)
            net += after - before
            css, key, word = (
                ("add", "add", "Add")
                if r.get("action") == "add"
                else ("del", "del", "Remove")
                if r.get("action") == "remove"
                else ("chg", "chg", "Change")
            )
            counts[key] += 1
            out.append(_li(css, word, html.escape(custom_card_line(r))))
        elif kind == "package":  # where the adds below come from (packages.py); not a change itself
            out.append(_li("chg", "Card package", html.escape(str(r.get("text", "")))))
        elif kind == "restore":
            out.append(
                _li(
                    "chg",
                    "Restore",
                    html.escape(f"as the deck stood on {r.get('taken', '')}"),
                    html.escape(_restore_count(r)),
                )
            )
        else:
            counts["chg"] += 1
            out.append(_li("chg", "Change", html.escape(row_line(r))))
    return "".join(out), counts, net


def _category_rows(rows: list[dict[str, Any]] | None, diff: str) -> tuple[str, int]:
    """A categories proposal's rows, each the one line the settings page, the chat card, History
    and Activity show (decks.category_line)."""
    if rows is None:
        items = [
            _li("chg", "Category", html.escape(ln)) for ln in filter(None, map(str.strip, diff.splitlines()))
        ]
        return "".join(items), len(items)
    items = [_li("chg", "Category", html.escape(ln)) for ln in diff_of(rows).splitlines()]
    return "".join(items), len(items)


def _detail_rows(rows: list[dict[str, Any]] | None, diff: str) -> tuple[str, int]:
    """A details proposal's fields, before and after. The description is shown in full (both the
    current and the proposed text), so the user sees exactly what an apply will write."""
    items: list[str] = []
    if rows is None:
        for line in filter(None, (ln.strip() for ln in diff.splitlines())):
            items.append(_li("chg", "Change", html.escape(line)))
        return "".join(items), len(items)
    for r in rows:
        if r.get("kind") == "description":
            after = str(r.get("after_text") or "")
            before = str(r.get("before_text") or "")
            summary = f"changed, {len(after)} chars" if after else "cleared"
            full = (
                "<div class='description-change'>"
                "<p><strong>New description</strong></p>"
                f"<pre class='diff'>{html.escape(after) if after else '(empty)'}</pre>"
                + _formatted_preview(r)
                + "<details><summary class='fold-btn'>Current description</summary>"
                f"<pre class='diff'>{html.escape(before) if before else '(empty)'}</pre></details></div>"
            )
            items.append(_li("chg", "description", html.escape(summary) + full))
        elif r.get("kind") == "detail":
            said = tag_change_text(r)  # tags: which are added and which taken off, not only the lists
            items.append(
                _li(
                    "chg",
                    detail_word(r.get("field")),
                    _was_now(r.get("before", ""), r.get("after", ""))
                    + (
                        f"<br><span class='small'>{html.escape(said[0].upper() + said[1:])}</span>"
                        if said
                        else ""
                    ),
                )
            )
        else:
            items.append(_li("chg", "Change", html.escape(row_line(r))))
    return "".join(items), len(items)


# The review page's words for a proposal the re-check (recheck.py) marked Needs a look: the deck
# changed after it was made and the change no longer fits. The reason follows when known.
OUT_OF_DATE_PAGE = (
    "Needs a look: the deck changed after this change was made and it no longer fits, so it can't be "
    "applied as it is. Ask your assistant to update it, or reject it."
)


# A failure that sent nothing: the reason first (_page_step), then this, by who made the change.
# A change the member made on the website is made again there; there is no assistant to ask.
FAILED_PLAIN_STEP = (
    "Nothing was changed on Archidekt. Ask your assistant for a new proposal if you still want these edits."
)
FAILED_PLAIN_STEP_OWN = "Nothing was changed on Archidekt. Make the change again if you still want it."


def _deck_after_html(p: dict[str, Any]) -> str:
    """A waiting deck edit's line under its summary: the deck once applied (decks.deck_after_block,
    what an assistant is told as ``deck_after``): its size, whether it is legal, and its price with
    the change, from the prices known. A card with no known price is named, not guessed."""
    after = p.get("deck_after")
    if not isinstance(after, dict) or p.get("kind") not in (None, "edit"):
        return ""
    parts = []
    n = after.get("card_count")
    if isinstance(n, int):
        parts.append(f"{n:,} card{'' if n == 1 else 's'}")
    if after.get("legal") is True:
        parts.append("legal")
    elif after.get("legal") is False:
        parts.append("not legal")
    total, change = after.get("price_total"), after.get("price_change")
    if isinstance(total, int | float):
        price = f"${float(total):,.2f}"
        if isinstance(change, int | float) and round(float(change), 2):
            price += f" ({'up' if change > 0 else 'down'} ${abs(float(change)):,.2f})"
        elif isinstance(change, int | float):
            price += " (no change)"
        parts.append(price)
    else:
        parts.append("no price is known for its cards")
    line = "Once applied: " + ", ".join(parts) + "."
    unpriced = [str(x) for x in after.get("unpriced_added") or [] if x]
    if unpriced:
        named = ", ".join(f"“{x}”" for x in unpriced[:5]) + (
            f" and {len(unpriced) - 5} more" if len(unpriced) > 5 else ""
        )
        line += (
            f" No price is known for {named}, so {'it is' if len(unpriced) == 1 else 'they are'} not counted."
        )
    return f"<p class='ui-why pr-after'>{html.escape(line)}</p>"


def _cut_off_step(p: dict[str, Any], result: dict[str, Any], outcome: str) -> str:
    """An apply cut off before it finished (a restart, a crash, one that ran past six hours):
    decks.interrupted_outcome says whether any write had begun, or what the deck read back
    afterwards showed. "Nothing was changed" only when that is known."""
    again = FAILED_PLAIN_STEP_OWN if _made_by_member(p) else FAILED_PLAIN_STEP
    if outcome == "all":
        return (
            "Applying was cut off before the gateway recorded it, but the deck read again afterwards "
            "has all of this change, so there is nothing more to do."
        )
    if outcome == "none":
        return "Applying was cut off, and the deck read again afterwards has none of this change. " + again
    if outcome == "nothing":
        return "Applying was cut off before anything was sent to Archidekt. " + again
    if p.get("rest_offered"):
        found = (
            "and the deck read again afterwards has part of it"
            if outcome == "part"
            else "so part or all of it may be on the deck"
        )
        return (
            f"Applying was cut off while this change was being sent to Archidekt, {found}. Propose "
            "the rest reads the deck and makes a new proposal of only what is still missing, for you "
            "to review."
        )
    undo = (
        "; the snapshot taken just before it can be restored from History."
        if result.get("snapshot_id")
        else "."
    )
    return (
        "Applying was cut off while this change was being sent to Archidekt, so part or all of it may "
        f"be there. Check before making it again{undo}"
    )


def _made_by_member(p: dict[str, Any]) -> bool:
    """Whether the member made this change on the gateway's own pages (or it predates a maker)."""
    return p.get("created_by_client") in (None, "", BROWSER_CLIENT_ID, ADMIN_CLIENT)


def _failure_on_top(p: dict[str, Any], err: str | None) -> bool:
    """Right after a failed Apply (?err=failed), a failure the page explains on its own
    (Archidekt's waits ran out, part of it reached Archidekt) is that one message, in the error
    box, instead of the general "could not be applied" box above the same message lower down.
    The same for an apply that Archidekt's waits stopped before it changed anything, which left
    the proposal pending: its one message, with the Apply button below."""
    if err != "failed":
        return False
    if p.get("state") == "pending":
        result = p.get("result") if isinstance(p.get("result"), dict) else {}
        return (
            (result.get("error") == "rate_limited" or bool(p.get("try_again")))
            and bool(p.get("writes_enabled"))
            and not p.get("out_of_date")
        )
    return p.get("state") == "failed"


# a refusal written for the assistant's call (a field "must be" a list, a non-empty list, a dict)
_DEVELOPER_WORDS = re.compile(
    r"\bmust be a (non-empty )?(list|dict|whole number|integer)|non-empty list|\bJSON\b"
)


def _page_step(p: dict[str, Any]) -> str:
    """What happens next, said to the person reading the review page. next_step speaks to the
    assistant (call this tool, do not call that one), so the page words it on its own."""
    state = p.get("state")
    result = p.get("result") if isinstance(p.get("result"), dict) else {}
    if state == "pending" and not p.get("writes_enabled"):
        return "Review only: Archidekt writes are switched off on this gateway, so this can't be applied yet."
    if state == "pending" and p.get("out_of_date"):
        why = str(p.get("status_reason") or "").strip()
        return OUT_OF_DATE_PAGE + (f" Why: {why}" if why else "")
    if state == "pending" and result.get("error") == "rate_limited":
        # Archidekt's waits stopped the last apply before it changed anything there
        kept = f" {result['backup_note']}" if result.get("backup_note") else ""
        return (
            f"{PATIENCE_SPENT} Nothing was changed on Archidekt.{kept} The proposal is still pending, "
            "so you can apply it again later."
        )
    if state == "pending" and p.get("try_again"):
        # Archidekt didn't answer the last apply, and nothing changed there (decks.TRY_AGAIN_KINDS)
        return f"{outage('stopped')} The change is waiting again: press Try again."
    if state == "pending":
        retry = (
            "The last try stopped before anything changed, because Archidekt's backup copy couldn't be made"
            + (
                ": Archidekt no longer accepts the stored session. Relink under Account details, "
                "then apply it again. "
                if result.get("relink")
                else ". "
            )
            if result.get("error") == "backup_failed"
            else ""
        )
        if p.get("assistant_may_apply"):
            return retry + (
                "Your approval mode lets your assistant apply this one itself. You can also apply or "
                "reject it here."
            )
        return retry + "Nothing changes on Archidekt until you apply it. You can apply or reject it here."
    if state == "applying":
        return (
            "Archidekt is being updated a step at a time to stay within its limits. You can leave "
            "this page; it refreshes by itself until the change is done."
        )
    if state == "applied" and p.get("applied_text"):
        return f"Done. {p['applied_text']}"
    if state == "applied":
        return "Done. Archidekt matches this proposal."
    if state == "failed" and result.get("error") == "rate_limited":
        return _rate_limited_step(p, result)
    if state == "failed" and p.get("kind") in ("create_deck", "clone") and result.get("deck_id"):
        return _made_but(p, result)
    if state == "failed" and p.get("kind") == "lists" and result.get("done"):
        n = int(result["done"])
        return (
            f"{n} of the changes {'was' if n == 1 else 'were'} made on Archidekt before this stopped. "
            "Check Binder › Lists; the entries as they were just before are under Before, below."
        )
    cut_off = interrupted_outcome(result) if state == "failed" else ""
    if cut_off:
        return _cut_off_step(p, result, cut_off)
    if state == "failed" and p.get("rest_offered"):
        return (
            "Part of this change reached Archidekt before it stopped. Propose the rest makes a new "
            "proposal of what is still missing, for you to review."
        )
    if state == "failed" and (result.get("sent_entries") or result.get("answer_lost")):
        kind = p.get("kind")
        where = (
            "your binder"
            if kind == "collection"
            else "your decks on Archidekt"
            if kind in ("create_deck", "clone")
            else "your Archidekt account"
            if kind in ("lists", "action")
            else "the deck"
        )
        undo = (
            "; the snapshot taken just before it can be restored from History."
            if result.get("snapshot_id")
            else "."
        )
        if not result.get("sent_entries"):
            # a write went out and Archidekt never answered it (0.7.46 audit PA-3): it may have landed
            return (
                "Archidekt stopped answering, so this change may have reached it, in part or in full. "
                f"Check {where} before making it again{undo}"
            )
        return f"Part of this change reached Archidekt before it stopped. Check {where}{undo}"
    if state == "failed":
        # the reason, in the gateway's words (DeckError messages: no codes), then what is left
        why = str(result.get("detail") or "").strip()
        if _DEVELOPER_WORDS.search(why):
            # a proposal whose own content failed the checks (an empty or malformed change list):
            # the validator's words are for the assistant, not the member (0.7.46 audit QG-21);
            # said once, with what is left (final audit N09)
            return (
                "This change could not be applied: the proposal is empty or damaged. "
                "Nothing was changed on Archidekt. Ask your assistant for a new one."
            )
        lead = (
            f"This change could not be applied: {why.rstrip('.')}. "
            if why
            else "This change could not be applied. "
        )
        return lead + (FAILED_PLAIN_STEP_OWN if _made_by_member(p) else FAILED_PLAIN_STEP)
    if state == "rejected":
        by = {
            "assistant": " by your assistant (its reject_proposal call)",
            "card": " on the proposal card in your chat",
            "review_page": " here, on the review page",
            "browser": " in the gateway's pages",
            "api": " through the gateway's API",
            "disconnected": " when you disconnected the app that made it",
        }.get(str(p.get("closed_by") or ""), "")
        why = str(p.get("reject_reason") or "").strip()
        # the member's own words from the card (escaped where the line is drawn, _step_html)
        said = f" Your reason: “{why}”" if why else ""
        return f"This proposal was rejected{by}. Nothing was changed.{said}"
    if state == "replaced" and p.get("replace_note"):
        return str(p["replace_note"])  # "Replaced by #5."
    return "This proposal can no longer be applied."


def _new_what(p: dict[str, Any]) -> str:
    """ "New card package" for a proposal that makes one, else "New deck"."""
    rows = p.get("rows") if isinstance(p.get("rows"), list) else []
    package = any(isinstance(r, dict) and r.get("kind") == "new_deck" and r.get("package") for r in rows)
    return "New card package" if package else "New deck"


def _made_but(p: dict[str, Any], result: dict[str, Any]) -> str:
    """A new deck or package made on Archidekt before the apply stopped: what differs, when the
    check after it said so (the result's detail), and what to do."""
    what = "card package" if _new_what(p) == "New card package" else "deck"
    if result.get("error") == "verify_mismatch" and result.get("detail"):
        return (
            f"{result['detail']} Check the new {what} on Archidekt, and change it there or delete it from "
            "its deck page if you don't want it."
        )
    return (
        f"A new {what} was made on Archidekt before this stopped, so it may not match the proposal. "
        "Check it, and delete it from its deck page if you don't want it."
    )


def _rate_limited_step(p: dict[str, Any], result: dict[str, Any]) -> str:
    """The review page's one message for an apply that stopped because Archidekt asked the gateway
    to wait longer than an apply may: why, how far it got, and to try again later."""
    again = "Try again later: ask your assistant for a new proposal."
    where = "your binder" if p.get("kind") == "collection" else "the deck"
    undo = (
        " The snapshot taken just before it can be restored from History."
        if result.get("snapshot_id") and p.get("kind") != "collection"
        else ""
    )
    if p.get("kind") in ("create_deck", "clone") and result.get("deck_id"):
        got = _made_but(p, result)
    elif result.get("sent_entries"):
        sent, of = int(result["sent_entries"]), result.get("of_entries")
        got = (
            f"{sent} of {int(of)} changes reached Archidekt first, so {where} is partly changed."
            if isinstance(of, int)
            else f"Part of this change reached Archidekt first, so {where} is partly changed."
        ) + f" Check {where}.{undo}"
    elif result.get("deck_written"):
        got = f"Part of this change reached Archidekt first. Check {where}.{undo}"
    else:
        got = "Nothing was changed on Archidekt."
    return f"{PATIENCE_SPENT} {got} {again}"


def _progress_html(p: dict[str, Any]) -> str:
    """How far a large apply running in the background got (the page refreshes itself)."""
    if p.get("state") != "applying":
        return ""
    g = p.get("progress") or {}
    bits = []
    if g.get("of_cards"):
        bits.append(f"looked up {int(g.get('resolved_cards') or 0)} of {int(g['of_cards'])} cards")
    if g.get("of_entries"):
        bits.append(f"sent {int(g.get('sent_entries') or 0)} of {int(g['of_entries'])} changes")
    text = "Applying to Archidekt" + (": " + ", ".join(bits) if bits else "") + "."
    if g.get("waiting_for_archidekt"):
        text += (
            f" {outage('slow_down')} The gateway waits about "
            f"{int(g['waiting_for_archidekt'])} seconds, then carries on by itself."
        )
    return f"<p class='notice warn' role='status'>{html.escape(text)}</p>"


def _risk_words(p: dict[str, Any]) -> str:
    """ "Low: 2 card rows, no commander change": the status word and the one-line reason."""
    key = ui.ALIASES.get(str(p.get("risk")), str(p.get("risk")))
    word = ui.LABELS[key].word if key in ui.RISK_KEYS else str(p.get("risk"))
    why = _risk_reason(p)
    return f"{word}: {why}" if why else word


def _risk_reason(p: dict[str, Any]) -> str:
    """The risk's one-line reason; a closed change's is the one stored when it closed (none for
    one closed before 0.7.46)."""
    return str(p.get("risk_reason") or "").strip()


def _future(ts: int | None, now: float) -> str:
    """ "in 7 days (date)" or, once past, "2 days ago (date)": the review page's Made and Expires."""
    if not ts:
        return ""
    left = int(ts) - int(now)
    if left > 0:
        from .proposals_view import _span

        rel = f"in {_span(left)}"
    else:
        rel = ui.when_text(ts, now=now)
    return f"{html.escape(rel)} ({time_html(ts)})"


def _deck_meta(p: dict[str, Any]) -> tuple[str, str]:
    """The Deck (or Target) row: a new deck, the collection, the account, or the deck's link."""
    if p.get("kind") == "create_deck" and p["deck_id"] == "new":
        return "Deck", "Creates a new deck"
    if p.get("kind") == "collection":
        return "Target", "Your binder"
    if p.get("kind") == "action" and p["deck_id"] == "account":
        return "Target", "Your Archidekt account"
    if p.get("kind") == "action" and str(p["deck_id"]).startswith("forum:"):
        tid = str(p["deck_id"]).removeprefix("forum:")
        title = html.escape(str(p.get("deck_name") or tid))
        return "Forum thread", f"<a href='/forum/thread/{quote(tid, safe='')}'>{title}</a>"
    if p.get("kind") == "lists":
        return "Target", "<a href='/collection/lists'>Your Archidekt lists</a>"
    return (
        "Deck",
        f"<a href='/decks/{quote(str(p['deck_id']), safe='')}'>"
        f"{html.escape(str(p.get('deck_name') or p['deck_id']))}</a>",
    )


def _before_line(kind: str, e: dict[str, Any]) -> str:
    """One entry of a lists change's "before" copy, in words."""
    if kind == "templates":
        flags = [
            w
            for k, w in (("in_deck", "in deck"), ("in_price", "in price"), ("premier", "Premier"))
            if e.get(k)
        ]
        return f"{e.get('name', '')}: {', '.join(flags) or 'not in deck or price'}"
    if kind in ("color_tags", "collection_tags"):
        return f"{e.get('name', '')}: {e.get('color', '')}"
    if kind == "pins":
        note = f", note “{e['notes']}”" if e.get("notes") else ""
        where = f"{e.get('set_code', '')} {e.get('collector_number', '')}".strip()
        return f"{e.get('name', '')} ({where}), {e.get('quantity', 1)}x {e.get('finish', '')}{note}"
    if kind == "custom_cards":
        return f"{e.get('name', '')}: {e.get('frontTypes') or ''} {e.get('frontText') or ''}".strip()
    return str(e.get("name", ""))


def _lists_before(p: dict[str, Any]) -> str:
    """An applied lists change: the entries as they were just before it (account_lists.apply)."""
    result = p.get("result") if isinstance(p.get("result"), dict) else {}
    before = result.get("before")
    if p.get("kind") != "lists" or not isinstance(before, list) or not before:
        return ""
    kind = str((p.get("changes") or {}).get("list") or result.get("list") or "")
    items = "".join(
        f"<li>{html.escape(_before_line(kind, e))}</li>" for e in before[:200] if isinstance(e, dict)
    )
    return (
        "<details class='raw'><summary class='fold-btn'>Before: your list as it was just before</summary>"
        f"<ul class='small'>{items}</ul></details>"
    )


def heading_no(p: dict[str, Any], live: list[dict[str, Any]] | None = None) -> int | None:
    """The board number the panel's heading shows: a waiting change's, as on the list, and a
    failed one's while no change waiting on the deck (``live``: pending_board) holds it, so the
    member still sees which one they pressed Apply on and the board never shows a number twice."""
    no = p.get("board_no")
    if not no:
        return None
    if p.get("state") == "pending":
        return int(no)
    if p.get("state") == "failed" and not any(o.get("board_no") == no for o in live or []):
        return int(no)
    return None


def proposal_heading(p: dict[str, Any], no: int | None = None) -> str:
    """The panel's heading: "#1 +1 Arcane Signet, −1 Counterspell" ("New deck: {name}" for a new
    deck), with ``no`` (heading_no) when given."""
    if p.get("kind") == "create_deck":
        return html.escape(f"{_new_what(p)}: {p['deck_name']}")
    lines = str(p.get("diff") or "").splitlines()
    text = ", ".join(lines[:4]) + (f" (+{len(lines) - 4} more)" if len(lines) > 4 else "")
    text = text[:300] or str(p.get("deck_name") or "Proposal")
    # the number is the panel's (beside the list); as its own page the page title has it
    return (f"<span class='no panel-only'>#{int(no)} </span>" if no else "") + html.escape(text)


def _also_waiting(p: dict[str, Any], others: list[dict[str, Any]] | None) -> str:
    """ "#2 and #3 also wait on this deck. Review all 3": the deck's other waiting changes."""
    if not others or p.get("state") != "pending":
        return ""
    nos = [f"#{o['board_no']}" for o in others if o.get("board_no")]
    if nos and len(nos) <= 3:  # more than three: "14 other changes also wait"
        who = nos[0] if len(nos) == 1 else ", ".join(nos[:-1]) + " and " + nos[-1]
        text = f"{who} also wait{'s' if len(nos) == 1 else ''} on this deck."
    else:
        n = len(others)
        text = f"{n} other change{'s' if n != 1 else ''} also wait{'s' if n == 1 else ''} on this deck."
    href = f"/proposals?deck_id={quote(str(p['deck_id']), safe='')}"
    return (
        f"<p class='ui-hint pr-also'>{html.escape(text)} "
        f"{ui.text_link(f'Review all {len(others) + 1}', href)}.</p>"
    )


# The confirm box a destructive approval opens from its Apply button (ui.box, static/box.js): the
# title names the thing in curly quotes, the body says what happens and that it cannot be undone,
# Keep it first, the one solid red button last; that button submits the review page's guarded form
# (``form='applyf'``), so the stamp, version, status and CSRF checks are the same as for one press.
CONFIRM_BOX = "confirm-delete"


def _confirm_box(title: str, body: str, keep: str, final: str) -> str:
    return ui.box(
        CONFIRM_BOX,
        title,
        body,
        actions=[
            ui.box_button(keep, cancel=True),
            ui.box_button(
                final, kind="danger-solid", name="action", value="apply", form="applyf", icon_name="trash"
            ),
        ],
        cls="dangerbox",
    )


def _delete_deck_box(p: dict[str, Any]) -> str:
    """Deleting a deck: the deck and its size, the snapshot kept first (no backup copy on Archidekt,
    whatever the backups setting: decks.DELETE_KEEPS_NO_COPY)."""
    name = str(p.get("deck_name") or "this deck")
    changes = p.get("changes") if isinstance(p.get("changes"), dict) else {}
    size = f" ({plural(int(changes['cards']), 'card')})" if is_digits(str(changes.get("cards") or "")) else ""
    body = (
        f"<p>This deletes <strong>“{html.escape(name)}”</strong>{size} from your Archidekt account. "
        "The gateway keeps a snapshot of it under History first and checks that the deck is unchanged "
        "since this proposal. No copy is made on Archidekt, and a snapshot can't be restored onto a "
        "deleted deck. <strong>Archidekt itself has no undo.</strong></p>"
        "<p class='small muted'>Only you can approve this, in every approval mode. Nothing is sent until "
        "you press Delete this deck.</p>"
    )
    return _confirm_box(f"Delete “{name}”?", body, "Keep it", "Delete this deck")


def _clear_binder_box(p: dict[str, Any]) -> str:
    """Clearing the whole binder (actions.py clear_collection): how many entries go, the copy kept
    under History first, and that Archidekt has no undo."""
    changes = p.get("changes") if isinstance(p.get("changes"), dict) else {}
    n = int(changes.get("entries") or 0)
    size = plural(n, "entry", "entries") if n else "every entry"
    if isinstance(changes.get("cards"), int):
        size += f" ({plural(int(changes['cards']), 'card')})"
    body = (
        f"<p>This removes <strong>{html.escape(size)}</strong> from your binder on Archidekt. The "
        "gateway keeps a copy of your whole binder under History first: download it as a CSV, or put it "
        "back with “Restore to my binder”. <strong>Archidekt itself has no undo.</strong></p>"
        "<p class='small muted'>Only you can approve this, in every approval mode. Nothing is sent until "
        "you press Clear my binder.</p>"
    )
    return _confirm_box("Clear your whole binder?", body, "Keep it", "Clear my binder")


def _purge_box(p: dict[str, Any]) -> str:
    """Removing a removed card's row for good (actions.py ``purge_removed``): the card, the deck,
    and that neither Archidekt nor a snapshot can bring the row back."""
    changes = p.get("changes") if isinstance(p.get("changes"), dict) else {}
    card = str(changes.get("name") or "this card")
    deck = str(p.get("deck_name") or "this deck")
    body = (
        f"<p>This deletes the row Archidekt keeps for <strong>“{html.escape(card)}”</strong>, taken out of "
        f"“{html.escape(deck)}”. The gateway reads the deck again first. The gateway's snapshots don't "
        "hold these rows. <strong>Archidekt itself has no undo.</strong></p>"
        "<p class='small muted'>Only you can approve this, in every approval mode. Nothing is sent until "
        "you press Remove for good.</p>"
    )
    return _confirm_box(f"Remove “{card}” for good?", body, "Keep it", "Remove for good")


def _custom_cards_box(p: dict[str, Any]) -> str:
    """Taking custom cards out of a deck (modes.custom_cards_risk): each card that ends with
    fewer copies, by name; a snapshot restore does not put them back."""
    name = str(p.get("deck_name") or "this deck")
    fewer = []
    for r in p.get("rows") or []:
        try:
            before, after = int(r.get("before") or 0), int(r.get("after") or 0)
        except (TypeError, ValueError):
            continue
        if after < before:
            fewer.append((str(r.get("name") or ""), before, after))
    n = len(fewer) or 1

    def copies(before: int, after: int) -> str:
        return f" ({before} copies → {after})" if after else ""

    if len(fewer) == 1:
        card, before, after = fewer[0]
        what = (
            f"This takes <strong>“{html.escape(card)}”</strong> out of the deck on Archidekt"
            f"{copies(before, after)}."
        )
    elif fewer:
        cards = ", ".join(f"<strong>“{html.escape(c)}”</strong>{copies(b, a)}" for c, b, a in fewer)
        what = f"This takes {n} custom cards out of the deck on Archidekt: {cards}."
    else:
        what = "This takes custom cards out of the deck on Archidekt."
    body = (
        f"<p>{what} The gateway checks the deck again first and reads it back after. "
        "<strong>Restoring a snapshot doesn't put custom cards back.</strong> To have one again, add it "
        "from Binder › Lists › Custom cards.</p>"
        "<p class='small muted'>Only you can approve this, in every approval mode. Nothing is sent until "
        "you press Take them out.</p>"
    )
    title = f"Take {plural(n, 'custom card')} out of “{name}”?"
    return _confirm_box(title, body, "Keep them", "Take them out")


def _lists_delete_box(p: dict[str, Any]) -> str:
    """A list change that deletes (account_lists.DELETES): the entries that go, by name; the
    proposal's other changes are applied with them."""
    rows = p.get("rows") or []
    gone = [str(r.get("text") or "") for r in rows if r.get("destructive")]
    rest = len(rows) - len(gone)
    items = "".join(f"<li>{html.escape(t)}</li>" for t in gone)
    others = (
        " The other change in this proposal is applied with it."
        if rest == 1
        else f" The other {rest} changes in this proposal are applied with it."
        if rest
        else ""
    )
    body = (
        f"<p>This deletes from your lists on Archidekt:</p><ul>{items}</ul>"
        f"<p>The gateway reads the list again first and keeps a copy of the entries it changes from just "
        f"before, then reads the list back.{others} <strong>Archidekt itself has no undo.</strong></p>"
        "<p class='small muted'>Only you can approve this, in every approval mode. Nothing is sent until "
        f"you press Delete {plural(len(gone), 'entry', 'entries')}.</p>"
    )
    final = f"Delete {plural(len(gone), 'entry', 'entries')}"
    return _confirm_box("Delete from your Archidekt lists?", body, "Keep them", final)


# Proposals the website can test (owner decision C7): a deck edit (paired against the deck as it is)
# and a new deck's list.
TESTABLE_KINDS = frozenset({"edit", "create_deck"})
# and in every state but one whose apply is under way or did not finish (reports.run_proposal): an
# applied one as it was applied, a closed one as what it would make of the deck now
UNTESTABLE_STATES = frozenset({"applying", "failed"})
TEST_THIS_CHANGE = "Test this change"


def _proposal_tests(p: dict[str, Any], csrf: str | None, *, now: float) -> str:
    """The proposal's test reports, newest first, and a Test this change button (UNTESTABLE_STATES)."""
    links = [
        ui.button_link(
            f"Report, {ui.when_text(x.get('taken_at'), now=now)}", f"/history/reports/{x['report_id']}"
        )
        for x in p.get("sim_reports") or []
    ]
    if (
        p.get("state") not in UNTESTABLE_STATES
        and p.get("can_test")
        and (p.get("kind") or "edit") in TESTABLE_KINDS
    ):
        links.insert(
            0,
            f"<form method='post' action='/proposals/{html.escape(str(p['proposal_id']))}/test' "
            "class='inline'>"
            f"<input type='hidden' name='csrf' value='{html.escape(csrf or '')}'>"
            "<button type='submit' class='btn btn-plain' data-busy-label='Testing…'>"
            f"{icon('play')}<span class='label'>{TEST_THIS_CHANGE}</span></button></form>",
        )
    return f"<span class='ui-actions'>{''.join(links)}</span>" if links else ""


PAIRED_RUNNING = "Testing the change against the deck now. This page shows the result once it is in."


def _proposal_paired(p: dict[str, Any]) -> str:
    """The newest test's paired result (the deck after the change against the deck as it is, game for
    game): its verdict and one row per number, with a way to the full report."""
    from .report_view import ab_deltas, ab_verdict

    for x in p.get("sim_reports") or []:
        block = x.get("paired")
        if not isinstance(block, dict):
            if x.get("status") == "running":
                return f"<p class='ui-sub pr-test' role='status'>{html.escape(PAIRED_RUNNING)}</p>"
            continue
        rows = ab_deltas(block)
        if not block.get("ok") or not rows:
            continue
        verdict = ab_verdict(rows)
        meta = [
            (
                str(r["label"]),
                html.escape(str(r["words"]))
                # better or worse only when the difference is not within chance
                + (
                    {"better": " · Better", "worse": " · Worse"}.get(str(r["way"]), "")
                    if r["clear"] is not False
                    else ""
                )
                + {True: " · Clear difference", False: " · Could be chance"}.get(r["clear"], ""),
            )
            for r in rows
        ]
        return (
            "<section class='pr-test' aria-labelledby='pr-test-h'>"
            "<h3 class='ui-section' id='pr-test-h'>Against the deck now</h3>"
            "<p class='ui-sub'>The deck after this change against the deck as it is, game for game under "
            "the same seeds (solo test).</p>"
            + (f"<p class='b'>{html.escape(verdict)}</p>" if verdict else "")
            + ui.meta(meta)
            + "<p class='ui-actions'>"
            + ui.button_link("Open the test", f"/history/reports/{x['report_id']}")
            + "</p></section>"
        )
    return ""


def _proposal_body(
    p: dict[str, Any],
    csrf: str | None,
    shown: str,
    *,
    step: bool = True,
    others: list[dict[str, Any]] | None = None,
) -> str:
    """One proposal's review: the panel beside the list from 1100 px, its own page below that
    (a side panel on wide screens). ``step=False``: what happens next is already in the error box above
    (_failure_on_top). ``others``: the deck's other waiting changes."""
    if p.get("kind") == "details":
        rows, total = _detail_rows(p.get("rows"), p["diff"])
        summary = [
            f"<span class='ui-lbl plain'>{total} deck detail{'s' if total != 1 else ''} changed; "
            "no cards change</span>"
        ]
        heading, aria = "Deck details that will change", "Deck details"
    elif p.get("kind") == "categories":
        # the deck's own categories (decks.category_line): said in words, no card count
        rows, total = _category_rows(p.get("rows"), p["diff"])
        summary = [
            f"<span class='ui-lbl plain'>{total} category change{'s' if total != 1 else ''}; "
            "no cards change</span>"
        ]
        heading, aria = "Categories that will change", "Category changes"
    else:
        rows, counts, net = _change_rows(p.get("rows"), p["diff"])
        # one look for the summary's pills: every one a status label (C12 of the 0.7.48 round 2: the
        # totals were tags beside labels); the colour says what kind of change, the totals are plain
        total = sum(counts.values())
        summary = [f"<span class='ui-lbl plain'>{total} change{'s' if total != 1 else ''}</span>"]
        if counts["add"]:
            summary.append(f"<span class='ui-lbl green'>{counts['add']} added</span>")
        if counts["del"]:
            summary.append(f"<span class='ui-lbl red'>{counts['del']} removed</span>")
        if counts["chg"]:
            summary.append(f"<span class='ui-lbl orange'>{plural(counts['chg'], 'count')} changed</span>")
        if counts["cat"]:
            summary.append(f"<span class='ui-lbl orange'>{counts['cat']} recategorized</span>")
        summary.append(
            f"<span class='ui-lbl plain'>Net {'+' if net > 0 else ''}{net} "
            f"card{'s' if abs(net) != 1 else ''}</span>"
        )
        heading, aria = "What will change", "Card changes"
        if p.get("kind") == "lists":  # the member's account-wide lists: no cards change
            summary = [
                f"<span class='ui-lbl plain'>{total} change{'s' if total != 1 else ''} to your Archidekt "
                "lists; no deck changes</span>"
            ]
            heading, aria = "What will change", "List changes"
        if p.get("kind") == "action":  # an Archidekt account action: no cards change
            summary = [
                f"<span class='ui-lbl plain'>{total} Archidekt action{'s' if total != 1 else ''}; "
                "no cards change</span>"
            ]
            heading, aria = "What will happen", "Archidekt action"
    raw = "<pre class='diff'>" + html.escape(p["diff"]) + "</pre>"
    import time as _time

    now = _time.time()
    state = str(p.get("state") or "")
    pending = state == "pending"
    status = p.get("status") if pending else None
    # Status and risk labels: the status (Waiting, Needs a look, Held; Updated beside Waiting), then the risk
    pills = [
        ui.status_label(
            status if status in ("needs_look", "held") else ("waiting" if pending else state),
            title=str(p.get("status_reason") or "") if status else "",
        )
    ]
    if status == "updated":
        pills.append(ui.status_label("updated", title=str(p.get("status_reason") or "")))
    # a closed one with nothing to judge it by shows no risk label at all (no lone dash)
    if p.get("risk") and ui.ALIASES.get(str(p["risk"]), str(p["risk"])) in ui.RISK_KEYS:
        pills.append(ui.risk_label(str(p["risk"]), title=_risk_reason(p)))
    under = []
    if p.get("risk"):
        under.append(f"<p class='ui-why pr-why'>{html.escape(_risk_words(p))}</p>")
    if pending and status == "held" and p.get("status_reason"):
        # every cause it is held for, as the card's "Held." note says them
        under.append(f"<p class='ui-why pr-held'>{html.escape(str(p['status_reason']))}</p>")
    if pending and (p.get("press_reason") or p.get("replace_note")):
        # why it waits for the member's own press, and a replace that waits
        waits = " ".join(
            x
            for x in (
                p.get("replace_note") or "",
                # the Held line above already says why: said once
                "It needs your press."
                if p.get("press_reason") and status == "held" and _held_repeat(p["press_reason"])
                else f"This one {p['press_reason']}, so it needs your press."
                if p.get("press_reason")
                else "",
            )
            if x
        )
        under.append(f"<p class='ui-why pr-waits'>{html.escape(waits)}</p>")
    deck_key, deck_val = _deck_meta(p)
    meta_rows: list[tuple[str, str]] = [(deck_key, deck_val)]
    if (
        p.get("kind") == "create_deck"
        and isinstance(p.get("changes"), dict)
        and p["changes"].get("archidekt_username")
    ):
        meta_rows.append(("Archidekt account", html.escape(str(p["changes"]["archidekt_username"]))))
    if p.get("created_by"):
        meta_rows.append(
            (
                "Proposed by",
                ui.app_chip(_chip_name(str(p["created_by"])), client_id=p.get("created_by_client")),
            )
        )
    meta_rows.append(("Made", _future(p.get("created_at"), now)))
    if p.get("state") == "pending":  # a closed one no longer expires
        meta_rows.append(("Expires", _future(p.get("expires_at"), now)))
    elif p.get("state") == "applied" and p.get("applied_at"):
        meta_rows.append(("Applied", _future(p.get("applied_at"), now)))
    if p.get("changed_by"):  # an amended change says who changed it and what
        meta_rows.append(
            (
                "Version",
                f"{int(p['version'])}, changed by {_changed_by_names(p)}"
                + (f". Last change: {html.escape(p['what_changed'])}" if p.get("what_changed") else ""),
            )
        )
    else:
        meta_rows.append(("Version", str(int(p.get("version") or 1))))
    tested = _proposal_tests(p, csrf, now=now)
    if tested:
        meta_rows.append(("Tests", tested))
    # Needs a look: said once, in the orange box with its reason, not again as the next step (A21)
    why_stale = str(p.get("status_reason") or "").strip()
    stale = (
        f"<p class='notice warn' role='status'>{html.escape(OUT_OF_DATE_PAGE)}"
        + (f" Why: {html.escape(why_stale)}" if why_stale else "")
        + "</p>"
        if pending and p.get("out_of_date")
        else ""
    )
    step = step and not (stale and _page_step(p).startswith(OUT_OF_DATE_PAGE))
    body = (
        f"<div class='pills'>{''.join(pills)}</div>"
        + "".join(under)
        + (f"<p class='ui-next'>{_step_html(p)}</p>" if step else "")
        + _progress_html(p)
        + ui.meta(meta_rows)
        + _proposal_paired(p)
        + stale
        # a failed change will change nothing: what it asked for
        + f"<h3 class='ui-section'>{'What it asked for' if p.get('state') == 'failed' else heading}</h3>"
        f"<div class='pills summary-pills'>{''.join(summary)}</div>"
        + _deck_after_html(p)
        + f"<ul class='changes' aria-label='{aria}'>{rows}</ul>"
        f"<details class='raw'><summary class='fold-btn'>Plain-text diff</summary>{raw}</details>"
        + _lists_before(p)
        + _also_waiting(p, others)
    )
    if pending and p["writes_enabled"] and not p.get("out_of_date"):
        # the member-only tier is shared: deleting a deck, deleting from the lists (below) and
        # taking custom cards out of a deck each say what they do, and each asks once more in the
        # site's one confirm box (_confirm_box) before the solid red button sends it
        destroy = p.get("risk") == "destructive" and p.get("kind") == "action"
        box = lead = ""
        if p.get("risk") == "destructive" and p.get("kind") == "custom_cards":
            ask = (
                "<div class='apply destroy'><h3 class='ui-section'>Take custom cards out of the deck?</h3>"
                "<p class='notice warn'><strong>Restoring a snapshot doesn't put custom cards back.</strong> "
                "To have one again, add it from Binder › Lists › Custom cards.</p>"
                "<p class='small'>The gateway checks the deck again first and reads it back after. Only "
                "you can approve this, in every approval mode. Nothing happens until you tap "
                "Take them out on Archidekt.</p>"
            )
            apply_button = ("apply", "Take them out on Archidekt", "btn-outline-danger")
            box = _custom_cards_box(p)
        elif destroy and (p.get("changes") or {}).get("action") == "clear_collection":
            ask = (
                "<div class='apply destroy'><h3 class='ui-section'>Clear your whole binder on Archidekt?"
                "</h3><p class='notice error'><strong>This removes every entry from your binder on "
                "Archidekt. Archidekt itself has no undo.</strong></p>"
                "<p class='small'>The gateway first keeps a copy of your whole binder under History, where "
                "you can download it as a CSV or put it back with Restore to my binder, and checks that "
                "your binder still has the entries reviewed here. Only you can approve this, in every "
                "approval mode. Nothing happens until you tap Clear.</p>"
            )
            apply_button = ("apply", "Clear my binder on Archidekt", "btn-outline-danger")
            box = _clear_binder_box(p)
        elif destroy and (p.get("changes") or {}).get("action") == "purge_removed":
            ask = (
                "<div class='apply destroy'><h3 class='ui-section'>Remove this card's row for good?</h3>"
                "<p class='notice error'><strong>This deletes the row Archidekt keeps for a card taken out "
                "of the deck. Archidekt itself has no undo.</strong></p>"
                "<p class='small'>The gateway reads the deck again first and stops if the card is back in "
                "the deck. Only you can approve this, in every approval mode. Nothing happens until you "
                "tap Remove for good.</p>"
            )
            apply_button = ("apply", "Remove for good on Archidekt", "btn-outline-danger")
            box = _purge_box(p)
        elif destroy:
            ask = (
                "<div class='apply destroy'><h3 class='ui-section'>Delete this deck on Archidekt?</h3>"
                "<p class='notice error'><strong>This deletes the deck from your Archidekt account. "
                "Archidekt itself has no undo.</strong></p>"
                "<p class='small'>The gateway checks that the deck is unchanged since this proposal and "
                "keeps a snapshot of it first. Only you can approve this, in every approval mode. "
                "Nothing happens until you tap Delete.</p>"
            )
            apply_button = ("apply", "Delete this deck on Archidekt", "btn-outline-danger")
            box = _delete_deck_box(p)
        elif p.get("kind") == "lists":
            deletes = any(r.get("destructive") for r in p.get("rows") or [])
            if deletes:
                box = _lists_delete_box(p)
            ask = (
                "<div class='apply'><h3 class='ui-section'>Apply to your Archidekt lists?</h3>"
                "<p>Applying writes these changes to your lists on Archidekt. The gateway reads the list "
                "again first and keeps a copy of the entries it changes from just before, then reads "
                "the list back. Nothing happens until you tap Apply.</p>"
                + (
                    "<p class='small'><strong>This deletes from your lists.</strong> Only you can "
                    "approve it, in every approval mode.</p>"
                    if deletes
                    else ""
                )
            )
            apply_button = ("apply", "Apply to my Archidekt lists", "primary btn-primary")
        elif p.get("kind") == "action":
            ask = (
                "<div class='apply'><h3 class='ui-section'>Do this on Archidekt?</h3>"
                "<p><strong>This acts on your Archidekt account, under your name.</strong></p>"
            )
            lead = (
                "<p class='choice-lead small'>Only you can approve it, every time, in every approval mode. "
                "Nothing happens until you tap Apply.</p>"
            )
            apply_button = ("apply", "Apply: do this on Archidekt", "primary btn-primary")
        else:
            where = "your binder" if p.get("kind") == "collection" else "your deck"
            # one line and a way to the longer story (0.7.46 audit QG-23): the Guide tells how
            # the apply checks the deck, keeps a snapshot and reads the result back. The line
            # opens the buttons' box (lead), so the pinned box never covers it (loop pass 4, A31)
            ask = "<div class='apply'><h3 class='ui-section'>Apply to Archidekt?</h3>"
            lead = (
                f"<p class='choice-lead small'>Undo can put {where} back. "
                + ui.text_link("How it works", "/guide#how-approve")
                + ".</p>"
            )
            apply_button = ("apply", "Apply these changes to Archidekt", "primary btn-primary")
        if p.get("try_again"):  # Archidekt didn't answer the last apply; nothing changed
            apply_button = ("apply", "Try again", "primary btn-primary")
        body += (
            ask
            # Apply and Reject stay disabled until the click guard sees the page in use: a
            # connected app must not get its own proposal applied by a double-click on a page it
            # controls that swaps this window in (clickguard.py). A destructive one's Apply opens
            # the confirm box, whose red button submits this form (CONFIRM_BOX).
            + guarded_form(
                form_id="applyf",
                opens={"apply": CONFIRM_BOX} if box else None,
                # The version shown; an apply of a proposal amended since is refused
                hidden={
                    "csrf": csrf or "",
                    "shown": shown,
                    "version": str(p.get("version") or 1),
                    # the status this page showed: a change held since is refused, nothing sent
                    "seen_status": str(p.get("status") or ""),
                    "seen_status_at": str(p.get("status_at") or ""),
                },
                buttons=[
                    apply_button,
                    ("reject", "Reject this proposal", "btn-outline-danger"),
                ],
                extra="<a class='btn btn-plain' href='/proposals'>Not now</a>",
                lead=lead,
            )
            + "</div>"
            + box
        )
    elif pending:
        body += (
            "<form method='post' class='reject'>"
            f"<input type='hidden' name='csrf' value='{html.escape(csrf or '')}'>"
            f"<input type='hidden' name='shown' value='{html.escape(shown)}'>"
            "<input type='hidden' name='action' value='reject'>"
            "<button class='btn-outline-danger'>Reject this proposal</button></form>"
        )
    actions = []
    if (
        state == "applied"
        and p.get("kind") in ("edit", "details", "restore", "categories")
        and p.get("snapshot_id")
        and csrf
    ):
        # Flow G: one tap shows what Undo would put back, then asks once
        actions.append(
            "<form method='post' action='/proposals/undo' class='undo' data-undo-box>"
            f"<input type='hidden' name='csrf' value='{html.escape(csrf)}'>"
            "<input type='hidden' name='action' value='preview'>"
            f"<input type='hidden' name='snapshot' value='{html.escape(str(p['snapshot_id']))}'>"
            f"<input type='hidden' name='applied' value='{html.escape(p['proposal_id'])}'>"
            f"<input type='hidden' name='after' value='{int(p.get('applied_at') or 0)}'>"
            "<button class='btn-plain'>Undo this change</button></form>"
        )
    if p.get("rest_offered") and csrf:
        # a deck change that stopped partway: the gateway proposes what is still missing
        actions.append(
            "<form method='post' class='rest'>"
            f"<input type='hidden' name='csrf' value='{html.escape(csrf)}'>"
            f"<input type='hidden' name='shown' value='{html.escape(shown)}'>"
            "<input type='hidden' name='action' value='rest'>"
            "<button class='btn'>Propose the rest</button></form>"
        )
    elif p.get("rest_proposal_id"):
        actions.append(
            f"<a class='btn btn-plain' href='/proposals/{html.escape(str(p['rest_proposal_id']))}'>"
            "Open the proposal of the rest</a>"
        )
    # who rejected it (closed_by, said above) is not a result worth a box of its own
    result = p.get("result")
    if isinstance(result, dict):
        result = {k: v for k, v in result.items() if k not in ("rejected_by", "client", "reject_reason")}
    url = result.get("deck_url") if isinstance(result, dict) and result else None
    if url:
        actions.append(
            f"<a class='btn btn-plain' href='{html.escape(url)}' rel='noreferrer'>"
            "Open the deck on Archidekt</a>"
        )
    if actions:
        body += f"<div class='ui-actions'>{''.join(actions)}</div>"
    if result:
        # the raw record stays one tap away, not as member text (approved: "Technical details")
        body += (
            "<details class='raw pr-tech'><summary class='fold-btn'>Technical details</summary>"
            f"<pre>{html.escape(_pretty(result))}</pre></details>"
        )
    return body


def _step_html(p: dict[str, Any]) -> str:
    """The next-step line; on a replaced proposal its "Replaced by #n." links the newer one."""
    text = _page_step(p)
    rb = p.get("replaced_by")
    if p.get("state") == "replaced" and isinstance(rb, dict) and rb.get("board_no"):
        no = f"#{rb['board_no']}"
        if text == f"Replaced by {no}.":
            return f"Replaced by <a href='/proposals/{quote(str(rb['id']), safe='')}'>{html.escape(no)}</a>."
    return html.escape(text)


def _chip_name(label: str) -> str | None:
    """An actor label as the app chip names it: the app's name ("app: Claude (id)" -> Claude),
    "You" for the member's own browser, "The administrator"; never a client id."""
    m = re.fullmatch(r"app: (.+) \((.+)\)", label)
    if m:
        return m.group(1)
    if label.startswith("app: "):
        return "An assistant"
    return {"browser": "You", "administrator": "The administrator", "admin": "The administrator"}.get(
        label, label or None
    )


def _pretty(obj: Any) -> str:
    import json

    return json.dumps(obj, indent=2, sort_keys=True)


# -- 0.7.29: the waiting changes as a list with checkboxes, applied together (batch.py) ------------

MAX_PICKS = 100  # one press may apply every change a member can have waiting (decks.MAX_SELECTION)
LIST_STYLE = f"<style>{LIST_CSS}</style>"
# The Undo buttons open their confirm in a box (static/undo-box.js); the "Undo this change?" page
# stays as the answer without scripts. The Applied page's rows update in place while applying.
UNDO_SCRIPT = "<script src='/static/undo-box.js' defer></script>"
APPLIED_LIVE_SCRIPT = "/static/applied-live.js"
PROPOSALS_STYLE = f"<style>{PROPOSALS_CSS}</style>"
# A document drawn with its formatting; the review page's toggles are 44 px tall
DOC_STYLE = (
    f"<style>{DOC_CSS}main details > summary{{min-height:var(--ctl);padding:.6rem 0;cursor:pointer}}</style>"
)


def _formatted_preview(r: dict[str, Any]) -> str:
    """A description or comment change that keeps formatting, drawn as it will look on
    Archidekt (bold, links with their sites, lists, card links, pictures as "[picture]")."""
    if r.get("formatting_lost"):  # the edit keeps none of it
        lost = int(r.get("dropped_embeds") or 0)
        noun = "comment" if r.get("action") == "comment_edit" else "description"
        return (
            f"<p class='notice warn'>This edit removes all the formatting from the {noun}, such as bold "
            "text, links and pictures: it is written as plain text."
            + (
                f" {lost} picture{'s' if lost != 1 else ''} or card link{'s' if lost != 1 else ''} "
                "will be removed with it."
                if lost
                else ""
            )
            + "</p>"
        )
    if not r.get("after_doc"):
        return ""
    lost = int(r.get("dropped_embeds") or 0)
    gone = (
        f"<p class='small'>{lost} picture{'s' if lost != 1 else ''} or card link{'s' if lost != 1 else ''} "
        "in text that changed will be removed with it.</p>"
        if lost
        else ""
    )
    return (
        "<p><strong>How it will look on Archidekt</strong><br><span class='small muted'>Bold text, links "
        "and pictures already there are kept where their words did not change; new words are plain "
        "text.</span></p>"
        f"<div class='qdoc'>{doc_html(r['after_doc'])}</div>{gone}"
    )


def _app_name(label: str) -> str:
    """An actor label as the cards write it: the app's name alone, no "app:" badge and no client
    id ("changed by app: ChatGPT: …" would have two colons)."""
    m = re.fullmatch(r"app: (.+) \((.+)\)", label)
    if m:
        return m.group(1)
    if label.startswith("app: "):
        return "an assistant"
    return "you, in your browser" if label == "browser" else label


def _changed_by_names(p: dict[str, Any]) -> str:
    """Every app that changed a note, in order: "ChatGPT, then Claude"."""
    apps = p.get("changed_by_apps") or [p["changed_by"]]
    return html.escape(", then ".join(_app_name(str(a)) for a in apps))


# static/proposals.js asks the same in the list's bar
REJECT_NOTE = (
    "Nothing is sent to Archidekt. A rejected change can't be brought back: your assistant would have "
    "to propose it again."
)


def reject_ask(n: int) -> str:
    return "Reject this change?" if n == 1 else f"Reject {n} changes?"


def _reject_confirm(picks: list[str], versions: dict[str, int], back: str, csrf: str) -> str:
    """The short confirm before Reject on a waiting list, for a browser without
    the list's script: the same checked changes, posted again with ``sure``."""
    hidden = "".join(
        f"<input type='hidden' name='pick' value='{html.escape(p)}'>"
        + (f"<input type='hidden' name='v_{html.escape(p)}' value='{versions[p]}'>" if p in versions else "")
        for p in picks
    )
    return (
        f"<h1>{html.escape(reject_ask(len(picks)))}</h1><p class='muted'>{REJECT_NOTE}</p>"
        "<form method='post' action='/proposals/select' class='rejectconfirm' data-draft='reject'>"
        f"<input type='hidden' name='csrf' value='{html.escape(csrf)}'>"
        f"<input type='hidden' name='back' value='{html.escape(back)}'>"
        "<input type='hidden' name='sure' value='1'>"
        f"{hidden}<label for='reject-reason'>Reason (optional)"
        "<textarea id='reject-reason' name='reason' rows='2' maxlength='500' "
        "placeholder='Your assistant sees this'></textarea></label><p class='actions'>"
        f"<a class='btn btn-plain' href='{html.escape(back)}'>Keep it</a> "
        f"<button type='submit' name='action' value='reject' class='danger'>"
        f"{'Reject' if len(picks) == 1 else f'Reject {len(picks)}'}</button></p></form>"
    )


def _list_back(value: str | None) -> str:
    """Where a waiting list's form returns to: the Proposals page or the deck page it was on."""
    v = str(value or "")
    return v if re.fullmatch(r"/decks/\d{1,12}", v) else "/proposals"


def _with_query(path: str, query: str) -> str:
    return f"{path}?{query}" + ("#waiting" if path.startswith("/decks/") else "")


def _picked_versions(data: dict[str, str], picks: list[str]) -> dict[str, int]:
    """The version of each checked change the member saw: the apply refuses one amended since."""
    out = {}
    for pid in picks:
        v = data.get(f"v_{pid}") or ""
        if is_digits(v) and 0 < int(v) < 10_000:
            out[pid] = int(v)
    return out


def _held_repeat(press_reason: str) -> bool:
    """A press reason that only says again why the change is held."""
    return bool(re.match(r"(would replace .*, which was applied|is held because)", str(press_reason)))


def _picked_shown(data: dict[str, str], picks: list[str]) -> dict[str, dict[str, Any]]:
    """The status each change on the confirm showed, and when it was set (a confirm drawn before
    these fields were added sends none: as before)."""
    out: dict[str, dict[str, Any]] = {}
    for pid in picks:
        if f"s_{pid}" not in data:
            continue
        at = data.get(f"t_{pid}") or ""
        out[pid] = {
            "status": str(data[f"s_{pid}"])[:20],
            "status_at": int(at) if is_digits(at) and len(at) < 16 else None,
        }
    return out


def _replacement(state: Any, sub: str, proposal_id: str) -> dict[str, Any] | None:
    """The proposal that replaced ``proposal_id`` (its id and board number), or None."""
    for link in state.db.proposal_links(sub, [proposal_id]):
        if link["other_id"] == proposal_id and link["kind"] == "replaces":
            new = state.db.get_proposal(link["proposal_id"], sub)
            if new is not None:
                return {"id": new["id"], "board_no": new.get("board_no")}
    return None


def _held_line(text: str) -> str:
    """The confirm's "Held: {reason}" with the Held label in place of the word."""
    rest = text[len("Held:") :].strip() if text.startswith("Held:") else text.removeprefix("Held.").strip()
    return f"<span class='held'>{ui.status_label('held')} {html.escape(rest)}</span>"


def _confirm_body(
    plan: dict[str, Any],
    csrf: str | None,
    shown: str,
    versions: dict[str, int],
    back: str,
    writes_enabled: bool,
) -> str:
    """The short confirm of FLEX flow B step 2: the order the changes will run in (oldest first
    per deck), how many rows change, what stays waiting and what will not be sent."""
    out = ["<div class='card'>"]
    if plan["count"]:
        n, rows = plan["count"], plan["rows"]
        out.append(
            f"<p><strong>{n} change{'s' if n != 1 else ''}, {rows} card line{'s' if rows != 1 else ''} in "
            "all.</strong> They run in this order, each checked against the deck just before it is "
            "sent. A snapshot of each deck is kept first, so Undo can put its cards and details back. "
            "Only deck edits, details changes and restores have Undo: account actions (likes, follows, "
            "comments and the like), binder edits, new decks and copies don't.</p>"
        )
    for deck in plan["decks"]:
        out.append(f"<h2>{html.escape(deck['deck_name'])}</h2><ol class='order'>")
        for c in deck["changes"]:
            no = f"#{c['board_no']} " if c.get("board_no") else ""
            held = _held_line(str(c["held"])) if c.get("held") else ""
            out.append(f"<li><b>{html.escape(no)}</b>{html.escape(c['summary'])}{held}</li>")
        out.append("</ol>")
        if deck.get("older_text"):
            out.append(f"<p class='muted'>{html.escape(deck['older_text'])}</p>")
    if plan["skipped"]:
        out.append("<h2>Not sent</h2><ul class='skips'>")
        for c in plan["skipped"]:
            no = f"#{c['board_no']} " if c.get("board_no") else ""
            out.append(
                f"<li><a href='/proposals/{html.escape(c['proposal_id'])}'>{html.escape(no)}"
                f"{html.escape(c['summary'])}</a>: {html.escape(c['why'])}</li>"
            )
        out.append("</ul>")
    if not plan["count"]:
        out.append(
            "<p>None of these can be applied together.</p>"
            f"<p><a class='btn btn-plain' href='{html.escape(back)}'>Back</a></p>"
        )
        return "".join(out) + "</div>"
    if not writes_enabled:
        # several waiting: the plural, as after a refused apply
        off = WRITES_OFF_KEPT_MANY if plan["count"] > 1 else ERR_MESSAGES["writes_disabled"]
        out.append(f"<p>{html.escape(off)}</p>")
        return "".join(out) + "</div>"
    picks = [c["proposal_id"] for d in plan["decks"] for c in d["changes"]]
    hidden = {"csrf": csrf or "", "shown": shown, "picks": ",".join(picks), "back": back}
    hidden.update({f"v_{p}": str(versions[p]) for p in picks if p in versions})
    # the status each line showed: a change held since is not sent (it is reported)
    for c in (c for d in plan["decks"] for c in d["changes"]):
        hidden[f"s_{c['proposal_id']}"] = str(c.get("status") or "")
        hidden[f"t_{c['proposal_id']}"] = str(c.get("status_at") or "")
    n = plan["count"]
    out.append(
        guarded_form(
            hidden=hidden,
            buttons=[("apply", f"Apply {n} change{'s' if n != 1 else ''}", "primary btn-primary")],
            action="/proposals/apply",
            extra=f"<a class='btn btn-plain' href='{html.escape(back)}'>Not now</a>",
            tab_reachable=True,
        )
    )
    return "".join(out) + "</div>"


APPLY_BOX_NOTE = "A snapshot is kept first, so Undo can put the cards back."
APPLY_BOX_GUARD_HINT = "On a phone, tap once to unlock, then tap Apply."


def _apply_box_html(
    plan: dict[str, Any],
    csrf: str | None,
    shown: str,
    versions: dict[str, int],
    back: str,
    writes_enabled: bool,
) -> str:
    """The confirm of _confirm_body as the Apply box (NEW-WORDING: "Apply this change?" / "Apply
    {n} changes?", the snapshot line, the order they run in, what is not sent; button "Apply" /
    "Apply {n}"). The form inside carries the same stamp and fields as the confirm page's, posting
    to /proposals/apply, so the too-soon guard and the version checks hold as they do there."""
    n = plan["count"]
    title = "Apply this change?" if n == 1 else f"Apply {n} changes?"
    out = []
    if n:
        out.append(f"<p>{APPLY_BOX_NOTE}</p>")
    for deck in plan["decks"]:
        out.append(f"<h3>{html.escape(deck['deck_name'])}</h3><ol class='order'>")
        for c in deck["changes"]:
            no = f"#{c['board_no']} " if c.get("board_no") else ""
            held = _held_line(str(c["held"])) if c.get("held") else ""
            out.append(f"<li><b>{html.escape(no)}</b>{html.escape(c['summary'])}{held}</li>")
        out.append("</ol>")
        if deck.get("older_text"):
            out.append(f"<p class='muted'>{html.escape(deck['older_text'])}</p>")
    if plan["skipped"]:
        out.append("<h3>Not sent</h3><ul class='skips'>")
        for c in plan["skipped"]:
            no = f"#{c['board_no']} " if c.get("board_no") else ""
            out.append(
                f"<li><a href='/proposals/{html.escape(c['proposal_id'])}'>{html.escape(no)}"
                f"{html.escape(c['summary'])}</a>: {html.escape(c['why'])}</li>"
            )
        out.append("</ul>")
    actions = [ui.box_button("Cancel", cancel=True)]
    if not n:
        out.append("<p>None of these can be applied together.</p>")
    elif not writes_enabled:
        off = WRITES_OFF_KEPT_MANY if n > 1 else ERR_MESSAGES["writes_disabled"]
        out.append(f"<p>{html.escape(off)}</p>")
    else:
        picks = [c["proposal_id"] for d in plan["decks"] for c in d["changes"]]
        hidden = {"csrf": csrf or "", "shown": shown, "picks": ",".join(picks), "back": back}
        hidden.update({f"v_{p}": str(versions[p]) for p in picks if p in versions})
        for c in (c for d in plan["decks"] for c in d["changes"]):
            hidden[f"s_{c['proposal_id']}"] = str(c.get("status") or "")
            hidden[f"t_{c['proposal_id']}"] = str(c.get("status_at") or "")
        fields = "".join(
            f"<input type='hidden' name='{html.escape(k)}' value='{html.escape(v)}'>"
            for k, v in hidden.items()
        )
        # the click guard as on the confirm page (clickguard.py, data-tab): Apply stays locked, but
        # in the Tab order, until the box has been seen and used; static/proposals.js restarts the
        # guard's clocks as the box opens and opens the page instead when the guard is missing
        out.append(
            f"<form id='apply-f' method='post' action='/proposals/apply' class='guarded' data-tab "
            f"data-dwell='{GUARD_DWELL_MS}' data-settle='{GUARD_SETTLE_MS}'>{fields}</form>"
            f"<p class='muted small guard-hint'>{APPLY_BOX_GUARD_HINT}</p>"
        )
        actions.append(
            ui.box_button(
                "Apply" if n == 1 else f"Apply {n}",
                kind="primary",
                form="apply-f",
                name="action",
                value="apply",
                icon_name="check",
                attrs="data-guard aria-disabled='true'",
            )
        )
    return ui.box("apply-box", title, "".join(out), actions=actions, close_href=back)


def _result_body(run: dict[str, Any], csrf: str | None) -> str:
    """The result panel of FLEX flow B step 4: what was applied, what was not sent and why, and
    an Undo per deck."""
    from . import batch

    live = " data-applied-live" if run["state"] == "applying" else ""
    out = [f"<div class='card' id='applied-result' aria-live='polite'{live}>"]
    if run["state"] == "applying":
        out.append(
            f"<div class='notice'>{ui.status_label('applying')} One change at a time. You can leave this "
            "page; it updates by itself.</div>"
        )
    out.append(f"<p><strong>{html.escape(batch.summary_text(run))}</strong></p>")

    def items(rows: list[dict[str, Any]], why: bool) -> str:
        lis = []
        for c in rows:
            no = f"#{c['board_no']} " if c.get("board_no") else ""
            tail = f": {html.escape(c['why'])}" if why and c.get("why") else ""
            lis.append(
                f"<li><a href='/proposals/{html.escape(c['proposal_id'])}'>{html.escape(no)}"
                f"{html.escape(c['summary'])}</a> ({html.escape(c['deck_name'])}){tail}</li>"
            )
        return "<ul class='results'>" + "".join(lis) + "</ul>"

    if run["applied"]:
        out.append(f"<h2>{ui.status_label('applied')}</h2>" + items(run["applied"], False))
    if run["failed"]:
        out.append(f"<h2>{ui.status_label('failed')}</h2>" + items(run["failed"], True))
    if run["not_sent"]:
        out.append(
            f"<h2>{ui.label('Not sent', 'grey', 'x')}</h2>"
            "<p class='muted'>These are still waiting; open one to fix or reject it.</p>"
            + items(run["not_sent"], True)
        )
    for u in run["undo"]:
        out.append(
            "<form method='post' action='/proposals/undo' class='undo' data-undo-box>"
            f"<input type='hidden' name='csrf' value='{html.escape(csrf or '')}'>"
            "<input type='hidden' name='action' value='preview'>"
            f"<input type='hidden' name='snapshot' value='{html.escape(u['snapshot_id'])}'>"
            f"<input type='hidden' name='applied' value='{html.escape(','.join(u['applied']))}'>"
            f"<input type='hidden' name='after' value='{int(u['after_at'])}'>"
            f"<button class='btn btn-plain'>Undo on {html.escape(u['deck_name'])}</button></form>"
        )
    out.append("<p><a class='btn btn-plain' href='/proposals'>Back to Proposals</a></p>")
    return "".join(out) + "</div>"


UNDO_ROWS_SHOWN = 200


def undo_rows_left(left: int) -> str:
    """The line under an Undo list cut at UNDO_ROWS_SHOWN rows: how many are not shown."""
    return "1 more row is not shown." if left == 1 else f"{left} more rows are not shown."


# Where an Undo drawn beside the member's own one-click save (undo_box_form's ``back``) returns
# to once done (independent review 2, M2): the deck page, its Deck settings, or My lists'
# Templates tab, each with its "Undone." notice. Only these exact addresses; anything else is
# ignored and the restore's own review page is shown, as before.
_UNDO_BACK = re.compile(r"/decks/(\d{1,12})(/settings)?|/lists/templates")


def undo_back(raw: str | None, deck_id: str | None = None) -> str:
    """The checked return address of an Undo form, or '' (``deck_id``: a deck address must be the
    deck the Undo is of)."""
    m = _UNDO_BACK.fullmatch(raw or "")
    if m is None or (m.group(1) and deck_id is not None and m.group(1) != str(deck_id)):
        return ""
    return m.group(0)


def undo_lines(rows: list[dict[str, Any]]) -> list[str]:
    """What an Undo puts back, one line per card in words (independent review 2, L14): a card that
    leaves one category for another is "Cultivate: Removal → Ramp", not a -1 and a +1 in tool
    notation; an add or a removal says so with its copies; a count "Sol Ring: 1 → 2 copies".
    The deck's own rows (its categories, details) keep their sentences (decks.row_line)."""

    def who(r: dict[str, Any]) -> tuple[str, str, str]:
        return (str(r.get("name", "")), str(r.get("printing") or ""), str(r.get("zone") or ""))

    def where(r: dict[str, Any]) -> str:
        return str(r.get("category") or "no category")

    plain = [r for r in rows if r.get("kind") in ("add", "remove") and not r.get("companion_card")]
    groups: dict[tuple[str, str, str], list[dict[str, Any]]] = {}
    for r in plain:
        groups.setdefault(who(r), []).append(r)
    out: list[str] = []
    said: set[tuple[str, str, str]] = set()
    for r in rows:
        kind = r.get("kind")
        if r in plain:
            key = who(r)
            if key in said:
                continue
            said.add(key)
            gone = [x for x in groups[key] if x["kind"] == "remove"]
            back = [x for x in groups[key] if x["kind"] == "add"]
            name = key[0]
            if (
                gone
                and back
                and sum(int(x.get("qty") or 0) for x in gone) == sum(int(x.get("qty") or 0) for x in back)
            ):
                was = " and ".join(dict.fromkeys(where(x) for x in gone))
                now = " and ".join(dict.fromkeys(where(x) for x in back))
                out.append(f"{name}: {was} → {now}")
                continue
            for x in gone:
                out.append(
                    f"Take out {plural(int(x.get('qty') or 0), 'copy', 'copies')} of {name} from {where(x)}"
                )
            for x in back:
                out.append(
                    f"Put back {plural(int(x.get('qty') or 0), 'copy', 'copies')} of {name} in {where(x)}"
                )
        elif kind == "change" and not r.get("fold") and not r.get("companion_card"):
            now = plural(int(r.get("after") or 0), "copy", "copies")
            out.append(f"{r.get('name', '')}: {r.get('before')} → {now}")
        else:
            out.append(row_line(r))
    return out


def undone_url(back: str) -> str:
    return back + "?ok=undone" + ("#categories" if back.endswith("/settings") else "")


def _undo_body(
    look: dict[str, Any], csrf: str | None, shown: str, applied: list[str], after_at: int, back: str = ""
) -> str:
    """Flow G step 3-4: what Undo puts back, and the one warning when that is more than the apply."""
    out = [f"<div class='card' id='undo-confirm'><h2>{html.escape(look['deck_name'])}</h2>"]
    leave = html.escape(back or "/proposals")
    if look["nothing"]:
        out.append("<p>The deck already matches how it was before that change. There is nothing to undo.</p>")
        return "".join(out) + f"<p><a class='btn btn-plain' href='{leave}'>Back</a></p></div>"
    if look["warning"]:
        out.append(f"<p class='notice warn'>{html.escape(look['warning'])}</p>")
    out.append("<p>Undo puts the deck back as it was before that change:</p><ul class='results'>")
    lines = undo_lines(look["rows"])
    for line in lines[:UNDO_ROWS_SHOWN]:
        out.append(f"<li>{html.escape(line)}</li>")
    out.append("</ul>")
    left = len(lines) - UNDO_ROWS_SHOWN
    if left > 0:
        out.append(f"<p class='muted'>{undo_rows_left(left)}</p>")
    out.append(
        guarded_form(
            hidden={
                "csrf": csrf or "",
                "shown": shown,
                "deck_seen": look["fingerprint"],
                "snapshot": look["snapshot_id"],
                "applied": ",".join(applied),
                "after": str(after_at),
                **({"back": back} if back else {}),
            },
            buttons=[("undo", "Undo: put the deck back", "primary btn-primary")],
            action="/proposals/undo",
            extra=f"<a class='btn btn-plain' href='{leave}'>Not now</a>",
            tab_reachable=True,
        )
    )
    return "".join(out) + "</div>"
