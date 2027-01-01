from __future__ import annotations

import json
import re
import secrets
import time
from pathlib import Path
from urllib.parse import parse_qs, quote, urlparse

import httpx
import pytest

from mtg_gateway.app_page import app_package
from mtg_gateway.app_signin import FRESH_SKEW, RETURN_PATH, AppSignins, challenge_of, intent_url

from .conftest import GATEWAY, FakeIdP, Harness, make_settings, running

APP_UA = {
    "User-Agent": "Mozilla/5.0 (Linux; Android 16; wv) Chrome/140 Mobile Safari/537.36 MTGAssistant/0.7.9"
}


@pytest.fixture
async def harness(tmp_path: Path, idp: FakeIdP):
    async with running(Harness(make_settings(tmp_path), idp)) as h:
        yield h


def client(h: Harness) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=h.app), base_url=GATEWAY)


def pair() -> tuple[str, str]:
    verifier = secrets.token_urlsafe(32)
    return verifier, challenge_of(verifier)


async def go_on(browser: httpx.AsyncClient, params: dict[str, str]) -> httpx.Response:
    page = await browser.get("/login", params=params)
    assert page.status_code == 200 and "<h1>Sign in to the app?</h1>" in page.text, page.text
    r = await browser.post("/login", data={"leg": leg_token(page), "action": "continue"})
    assert r.status_code == 303 and r.headers["location"].startswith("https://idp.test"), r.text
    return r


def leg_token(page: httpx.Response) -> str:
    m = re.search(r"name='leg' value='([A-Za-z0-9_-]{43})'", page.text)
    assert m, page.text
    return m.group(1)


async def browser_leg(
    h: Harness, browser: httpx.AsyncClient, challenge: str, next_path: str = "/decks"
) -> httpx.Response:
    r = await go_on(browser, {"next": next_path, "app_challenge": challenge})
    cb = urlparse(await h.idp_leg(r))
    back = await browser.get(f"{cb.path}?{cb.query}")
    if back.status_code != 303:
        return back
    to = urlparse(back.headers["location"])
    assert to.path == RETURN_PATH and not to.netloc, back.headers["location"]
    return await browser.get(f"{to.path}?{to.query}")


def code_from(page: httpx.Response) -> str:
    m = re.search(
        r"href='intent://signin\?code=([A-Za-z0-9_-]{43})#Intent;scheme=mtgassistant-signin;"
        r"package=local\.mtgassistantgateway\.app;end'",
        page.text,
    )
    assert m, page.text
    return m.group(1)


async def test_login_in_the_app_asks_for_the_browser_sign_in(harness: Harness) -> None:
    async with client(harness) as app:
        r = await app.get("/login", params={"next": "/decks"}, headers=APP_UA)
        assert r.status_code == 200
        assert r.headers["cache-control"] == "no-store"
        assert "id='app-signin'" in r.text and "data-next='/decks'" in r.text
        assert re.search(r"<script src='/static/app-signin.js\?v=[0-9a-f]{12}'></script>", r.text)
        assert "href='/login?next=/decks&amp;inapp=1'" in r.text and "data-inapp" not in r.text
        assert "script-src 'self'" in r.headers["content-security-policy"]
        old = await app.get("/login", params={"next": "/decks", "inapp": "1"}, headers=APP_UA)
        assert old.status_code == 302 and old.headers["location"].startswith("https://idp.test")
        js = await app.get("/static/app-signin.js")
        assert js.status_code == 200 and "signInWithBrowser" in js.text
    async with client(harness) as web:
        r = await web.get("/login", params={"next": "/decks"})
        assert r.status_code == 302 and "app_challenge" not in r.headers["location"]


async def test_browser_sign_in_hands_a_code_only_the_app_can_use(harness: Harness) -> None:
    verifier, challenge = pair()
    async with client(harness) as browser, client(harness) as app:
        page = await browser_leg(harness, browser, challenge)
        assert page.status_code == 200, page.text
        assert "mtg_session=" not in page.headers.get("set-cookie", "")
        assert page.headers["cache-control"] == "no-store"
        assert page.headers["referrer-policy"] == "no-referrer"
        code = code_from(page)
        assert (await browser.get("/account/details")).status_code == 302

        done = await app.post("/login/app", data={"code": code, "verifier": verifier}, headers=APP_UA)
        assert done.status_code == 303 and done.headers["location"] == "/decks"
        assert "mtg_session=" in done.headers["set-cookie"]
        assert (await app.get("/account/details")).status_code == 200
        rows = harness.db.audit_recent(5)
        assert any(
            r["event"] == "browser_login" and (r["detail"] or {}).get("via") == "android_app" for r in rows
        )

        again = await httpx.AsyncClient(
            transport=httpx.ASGITransport(app=harness.app), base_url=GATEWAY
        ).post("/login/app", data={"code": code, "verifier": verifier}, headers=APP_UA)
        assert again.status_code == 400 and "mtg_session=" not in again.headers.get("set-cookie", "")


async def test_code_without_the_right_verifier_is_refused_and_burnt(harness: Harness) -> None:
    verifier, challenge = pair()
    async with client(harness) as browser, client(harness) as thief:
        code = code_from(await browser_leg(harness, browser, challenge))
        wrong = await thief.post(
            "/login/app", data={"code": code, "verifier": secrets.token_urlsafe(32)}, headers=APP_UA
        )
        assert wrong.status_code == 400 and "mtg_session=" not in wrong.headers.get("set-cookie", "")
        late = await thief.post("/login/app", data={"code": code, "verifier": verifier}, headers=APP_UA)
        assert late.status_code == 400
        for bad in ({}, {"code": "x", "verifier": verifier}, {"code": code, "verifier": "short"}):
            assert (await thief.post("/login/app", data=bad, headers=APP_UA)).status_code == 400


async def test_bad_challenge_and_fresh_sign_in(harness: Harness) -> None:
    async with client(harness) as browser:
        r = await browser.get("/login", params={"next": "/", "app_challenge": "not-a-challenge"})
        assert r.status_code == 400
        _v, challenge = pair()
        r = await go_on(browser, {"next": "/", "app_challenge": challenge, "fresh": "1"})
        assert parse_qs(urlparse(r.headers["location"]).query).get("prompt") == ["login"]
        await go_on(browser, {"next": "//evil.test", "app_challenge": challenge})


async def test_in_app_login_after_sign_out_passes_fresh_on(harness: Harness) -> None:
    async with client(harness) as app:
        app.cookies.set("__Host-mtg_fresh_login", "1", domain=urlparse(GATEWAY).hostname)
        r = await app.get("/login", params={"next": "/"}, headers=APP_UA)
        assert r.status_code == 200 and "data-fresh='1'" in r.text
        assert "&amp;fresh=1" in r.text


def test_codes_expire_and_are_bounded() -> None:
    now = [0.0]
    store = AppSignins(ttl=120, clock=lambda: now[0])
    verifier, challenge = pair()
    code = store.issue("sub", challenge, "/")
    now[0] = 121
    assert store.redeem(code, verifier) is None
    code = store.issue("sub", challenge, "/")
    assert store.redeem(code, verifier) is not None
    first = store.issue("sub", challenge, "/")
    for _ in range(600):
        store.issue("sub", challenge, "/")
    assert store.redeem(first, verifier) is None
    assert intent_url("abc", "a.b").endswith("scheme=mtgassistant-signin;package=a.b;end")


def test_the_package_id_comes_from_the_app_the_gateway_ships(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr("mtg_gateway.app_page.IMAGE_APP_DIR", tmp_path / "nowhere")
    assert app_package() == "local.mtgassistantgateway.app"
    app_dir = tmp_path / "app-dist"
    app_dir.mkdir()
    (app_dir / "mtg-assistant-gateway.apk").write_bytes(b"PK")
    monkeypatch.setattr("mtg_gateway.app_page.IMAGE_APP_DIR", app_dir)
    meta = app_dir / "mtg-assistant-gateway.json"
    meta.write_text('{"package_name": "com.example.mtg"}')
    assert app_package() == "com.example.mtg"
    for bad in ("nodots", "com.example.mtg;end", "1com.example", "com..example", "a." * 120 + "b"):
        meta.write_text(json.dumps({"package_name": bad}))
        assert app_package() == "local.mtgassistantgateway.app", bad
    meta.write_text("{}")
    assert app_package() == "local.mtgassistantgateway.app"


async def test_only_the_app_can_finish_a_sign_in(harness: Harness) -> None:
    verifier, challenge = pair()
    async with client(harness) as attacker, client(harness) as victim:
        code = code_from(await browser_leg(harness, attacker, challenge))
        data = {"code": code, "verifier": verifier}
        lures = (
            {},
            {**APP_UA, "Sec-Fetch-Site": "cross-site", "Origin": "https://evil.example"},
            {**APP_UA, "Sec-Fetch-Site": "same-site"},
        )
        for headers in lures:
            r = await victim.post("/login/app", data=data, headers=headers)
            assert r.status_code == 403 and "mtg_session=" not in r.headers.get("set-cookie", "")
        ok = await victim.post("/login/app", data=data, headers={**APP_UA, "Sec-Fetch-Site": "none"})
        assert ok.status_code == 303 and "mtg_session=" in ok.headers["set-cookie"]


async def test_fresh_survives_backing_out_until_a_sign_in_completes(harness: Harness) -> None:
    verifier, challenge = pair()
    async with client(harness) as app, client(harness) as browser:
        app.cookies.set("__Host-mtg_fresh_login", "1", domain=urlparse(GATEWAY).hostname)
        first = await app.get("/login", params={"next": "/"}, headers=APP_UA)
        assert "mtg_fresh_login" not in first.headers.get("set-cookie", "")
        again = await app.get("/login", params={"next": "/"}, headers=APP_UA)
        assert "data-fresh='1'" in again.text
        code = code_from(await browser_leg(harness, browser, challenge))
        done = await app.post("/login/app", data={"code": code, "verifier": verifier}, headers=APP_UA)
        assert done.status_code == 303
        assert any("mtg_fresh_login=" in v and "Max-Age=0" in v for v in done.headers.get_list("set-cookie"))


async def test_return_page_opens_the_app_once_and_keeps_the_button(harness: Harness) -> None:
    _v, challenge = pair()
    async with client(harness) as browser:
        page = await browser_leg(harness, browser, challenge)
        assert "Open the MTG Assistant Gateway app" in page.text
        assert re.search(
            r"</section></div><script src='/static/app-signin.js\?v=[0-9a-f]{12}' defer></script>", page.text
        )
        assert "script-src 'self'" in page.headers["content-security-policy"]
        js = (await browser.get("/static/app-signin.js")).text
        assert 'getElementById("app-return")' in js and "sessionStorage" in js


async def test_the_callback_returns_through_the_gateways_own_address(harness: Harness) -> None:
    _v, challenge = pair()
    async with client(harness) as browser:
        r = await go_on(browser, {"next": "/decks", "app_challenge": challenge})
        assert "prompt" not in parse_qs(urlparse(r.headers["location"]).query)
        cb = urlparse(await harness.idp_leg(r))
        back = await browser.get(f"{cb.path}?{cb.query}")
        assert back.status_code == 303, back.text
        assert back.headers["cache-control"] == "no-store"
        assert back.headers["referrer-policy"] == "no-referrer"
        assert "mtg_session=" not in back.headers.get("set-cookie", "")
        loc = urlparse(back.headers["location"])
        assert loc.path == RETURN_PATH
        code = parse_qs(loc.query)["code"][0]
        page = await browser.get(f"{loc.path}?{loc.query}")
        assert page.status_code == 200
        assert page.headers["cache-control"] == "no-store"
        assert page.headers["referrer-policy"] == "no-referrer"
        assert code_from(page) == code
        assert code_from(await browser.get(f"{loc.path}?{loc.query}")) == code


async def test_the_return_address_refuses_anything_but_a_code(harness: Harness) -> None:
    async with client(harness) as browser:
        for q in ("", "?code=short", "?code=" + "a" * 43 + "%27"):
            r = await browser.get(RETURN_PATH + q)
            assert r.status_code == 400, q
            assert "intent://" not in r.text


async def test_assetlinks_vouch_for_the_bundled_app_without_a_setting(
    tmp_path: Path, idp: FakeIdP, monkeypatch: pytest.MonkeyPatch
) -> None:
    app_dir = tmp_path / "app-dist"
    app_dir.mkdir()
    (app_dir / "mtg-assistant-gateway.apk").write_bytes(b"PK\x03\x04" + b"\0" * 100)
    cert = "ab" * 32
    (app_dir / "mtg-assistant-gateway.json").write_text(
        json.dumps({"cert_sha256": cert, "package_name": "local.mtgassistantgateway.app"})
    )
    monkeypatch.setattr("mtg_gateway.app_page.IMAGE_APP_DIR", app_dir)
    async with running(Harness(make_settings(tmp_path), idp)) as h, client(h) as web:
        r = await web.get("/.well-known/assetlinks.json")
        assert r.status_code == 200
        assert r.json() == [
            {
                "relation": ["delegate_permission/common.handle_all_urls"],
                "target": {
                    "namespace": "android_app",
                    "package_name": "local.mtgassistantgateway.app",
                    "sha256_cert_fingerprints": [":".join(["AB"] * 32)],
                },
            }
        ]
    monkeypatch.setattr("mtg_gateway.app_page.IMAGE_APP_DIR", tmp_path / "nowhere")
    async with running(Harness(make_settings(tmp_path / "b"), idp)) as h, client(h) as web:
        assert (await web.get("/.well-known/assetlinks.json")).json() == []


async def scheme_leg(h: Harness, browser: httpx.AsyncClient, challenge: str, next_path: str = "/decks"):
    r = await go_on(browser, {"next": next_path, "app_challenge": challenge, "app_return": "scheme"})
    return r, await browser.get("{0.path}?{0.query}".format(urlparse(await h.idp_leg(r))))


async def test_a_sign_in_started_for_the_apps_scheme_comes_back_by_itself(harness: Harness) -> None:
    verifier, challenge = pair()
    async with client(harness) as browser, client(harness) as app:
        start, back = await scheme_leg(harness, browser, challenge)
        asked = parse_qs(urlparse(start.headers["location"]).query)
        assert asked.get("prompt") == ["login"]
        assert asked.get("max_age") == ["0"]
        assert back.status_code == 303, back.text
        assert back.headers["cache-control"] == "no-store"
        assert back.headers["referrer-policy"] == "no-referrer"
        assert "mtg_session=" not in back.headers.get("set-cookie", "")
        to = urlparse(back.headers["location"])
        assert (to.scheme, to.netloc, to.path) == ("mtgassistant-signin", "signin", "")
        (code,) = parse_qs(to.query)["code"]
        assert re.fullmatch(r"[A-Za-z0-9_-]{43}", code) and to.query == f"code={code}"
        bad = await app.post("/login/app", data={"code": code, "verifier": pair()[0]}, headers=APP_UA)
        assert bad.status_code == 400

    verifier, challenge = pair()
    async with client(harness) as browser, client(harness) as app:
        _start, back = await scheme_leg(harness, browser, challenge)
        code = parse_qs(urlparse(back.headers["location"]).query)["code"][0]
        done = await app.post("/login/app", data={"code": code, "verifier": verifier}, headers=APP_UA)
        assert done.status_code == 303 and done.headers["location"] == "/decks"
        assert "mtg_session=" in done.headers["set-cookie"]
        assert (await app.get("/account/details")).status_code == 200


async def test_only_the_apps_scheme_can_be_asked_for(harness: Harness) -> None:
    _v, challenge = pair()
    async with client(harness) as browser:
        for odd in ("https", "evil-app", "SCHEME", ""):
            r = await browser.get(
                "/login", params={"next": "/", "app_challenge": challenge, "app_return": odd}
            )
            assert r.status_code == 400, odd
        r = await browser.get("/login", params={"next": "/", "app_return": "scheme"})
        assert r.status_code == 302 and "app_return" not in r.headers["location"]


async def test_a_scheme_leg_needs_a_sign_in_made_after_it_started(harness: Harness, idp: FakeIdP) -> None:
    assert FRESH_SKEW <= 5
    idp.honours_prompt_login = False
    for auth_time in (None, int(time.time()) - 3600, int(time.time()) - 30):
        idp.auth_time = auth_time
        _v, challenge = pair()
        async with client(harness) as browser:
            _start, back = await scheme_leg(harness, browser, challenge)
            assert back.status_code == 303, back.text
            assert back.headers["location"] == "mtgassistant-signin://signin?error=sign_in_not_fresh"
            assert back.headers["cache-control"] == "no-store"
            assert "mtg_session=" not in back.headers.get("set-cookie", "")
        assert not harness.app.state.gateway.app_signins._codes, auth_time

    verifier, challenge = pair()
    idp.auth_time = int(time.time()) - FRESH_SKEW + 2
    async with client(harness) as browser, client(harness) as app:
        _start, back = await scheme_leg(harness, browser, challenge)
        (code,) = parse_qs(urlparse(back.headers["location"]).query)["code"]
        done = await app.post("/login/app", data={"code": code, "verifier": verifier}, headers=APP_UA)
        assert done.status_code == 303 and "mtg_session=" in done.headers["set-cookie"]


def _opens_by_itself(page: httpx.Response) -> bool:
    m = re.search(r"<a class='btn btn-primary' id='app-return'[^>]*>", page.text)
    assert m, page.text
    return "data-auto='1'" in m.group(0)


async def test_the_return_page_opens_the_app_by_itself_after_continue(harness: Harness, idp: FakeIdP) -> None:
    _v, challenge = pair()
    async with client(harness) as browser:
        page = await browser_leg(harness, browser, challenge)
        assert _opens_by_itself(page)
        assert "If you didn't start this sign-in from the MTG Assistant Gateway app, don't tap" in page.text

    _v, challenge = pair()
    async with client(harness) as browser:
        r = await go_on(browser, {"next": "/", "app_challenge": challenge, "fresh": "1"})
        asked = parse_qs(urlparse(r.headers["location"]).query)
        assert asked.get("prompt") == ["login"] and asked.get("max_age") == ["0"]
        cb = urlparse(await harness.idp_leg(r))
        to = urlparse((await browser.get(f"{cb.path}?{cb.query}")).headers["location"])
        page = await browser.get(f"{to.path}?{to.query}")
        assert _opens_by_itself(page)
        assert to.query == "code=" + code_from(page)

    idp.honours_prompt_login = False
    idp.auth_time = int(time.time()) - 600
    _v, challenge = pair()
    async with client(harness) as browser:
        r = await go_on(browser, {"next": "/", "app_challenge": challenge, "fresh": "1"})
        cb = urlparse(await harness.idp_leg(r))
        to = urlparse((await browser.get(f"{cb.path}?{cb.query}")).headers["location"])
        page = await browser.get(f"{to.path}?{to.query}")
        assert _opens_by_itself(page) and code_from(page)


def test_auto_return_rule() -> None:
    from mtg_gateway.app_signin import auto_return

    assert auto_return(scheme=False, continued=True, new_sign_in=False)
    assert not auto_return(scheme=False, continued=False, new_sign_in=False)
    assert auto_return(scheme=False, continued=False, new_sign_in=True)
    assert not auto_return(scheme=True, continued=True, new_sign_in=False)
    assert auto_return(scheme=True, continued=True, new_sign_in=True)


async def test_the_https_leg_needs_no_auth_time(harness: Harness, idp: FakeIdP) -> None:
    idp.honours_prompt_login = False
    idp.auth_time = int(time.time()) - 86400
    _v, challenge = pair()
    async with client(harness) as browser:
        page = await browser_leg(harness, browser, challenge)
        assert page.status_code == 200 and code_from(page)


def test_the_app_can_see_the_browsers_that_offer_auth_tabs() -> None:
    import xml.etree.ElementTree as ET

    ns = "{http://schemas.android.com/apk/res/android}"
    root = ET.parse(
        Path(__file__).resolve().parent.parent / "android/app/src/main/AndroidManifest.xml"
    ).getroot()
    queries = root.find("queries")
    assert queries is not None
    actions = {a.get(f"{ns}name") for a in queries.iter("action")}
    assert "android.support.customtabs.action.CustomTabsService" in actions
    assert "android.intent.action.VIEW" in actions
    filters = root.find("application").find("activity").findall("intent-filter")
    assert any(
        d.get(f"{ns}scheme") == "mtgassistant-signin" and d.get(f"{ns}host") == "signin"
        for f in filters
        for d in f.iter("data")
    )


async def custom_tab_leg(
    h: Harness, browser: httpx.AsyncClient, challenge: str, *, fresh: bool
) -> httpx.Response:
    params = {"next": "/decks", "app_challenge": challenge, "app_return": "intent"}
    if fresh:
        params["fresh"] = "1"
    r = await go_on(browser, params)
    cb = urlparse(await h.idp_leg(r))
    return await browser.get(f"{cb.path}?{cb.query}")


async def test_fresh_custom_tab_leg_redirects_to_intent_with_fallback(harness: Harness, idp: FakeIdP) -> None:
    verifier, challenge = pair()
    async with client(harness) as browser, client(harness) as app:
        back = await custom_tab_leg(harness, browser, challenge, fresh=True)
        assert back.status_code == 303, back.text
        assert back.headers["cache-control"] == "no-store"
        assert back.headers["referrer-policy"] == "no-referrer"
        assert "mtg_session=" not in back.headers.get("set-cookie", "")
        to = back.headers["location"]
        m = re.fullmatch(
            r"intent://signin\?code=([A-Za-z0-9_-]{43})#Intent;scheme=mtgassistant-signin;"
            r"package=local\.mtgassistantgateway\.app;S\.browser_fallback_url=([^;]+);end",
            to,
        )
        assert m, to
        code = m.group(1)
        assert m.group(2) == quote(f"{GATEWAY}{RETURN_PATH}?code={code}", safe="")
        page = await browser.get(f"{RETURN_PATH}?code={code}")
        assert _opens_by_itself(page) and code_from(page) == code
        done = await app.post("/login/app", data={"code": code, "verifier": verifier}, headers=APP_UA)
        assert done.status_code == 303 and "mtg_session=" in done.headers["set-cookie"]

    _v, challenge = pair()
    async with client(harness) as browser:
        back = await custom_tab_leg(harness, browser, challenge, fresh=False)
        assert back.status_code == 303, back.headers
        assert back.headers["location"].startswith("intent://signin?code="), back.headers

    idp.honours_prompt_login = False
    idp.auth_time = int(time.time()) - 600
    _v, challenge = pair()
    async with client(harness) as browser:
        back = await custom_tab_leg(harness, browser, challenge, fresh=True)
        assert back.status_code == 303 and back.headers["location"].startswith("intent://signin?code=")


async def test_the_auth_tab_leg_still_returns_on_the_gateways_address(harness: Harness) -> None:
    _v, challenge = pair()
    async with client(harness) as browser:
        r = await go_on(browser, {"next": "/", "app_challenge": challenge, "fresh": "1"})
        cb = urlparse(await harness.idp_leg(r))
        back = await browser.get(f"{cb.path}?{cb.query}")
        assert back.status_code == 303 and urlparse(back.headers["location"]).path == RETURN_PATH
        r = await go_on(browser, {"next": "/", "app_challenge": challenge, "app_return": "intent"})
        assert "prompt" not in parse_qs(urlparse(r.headers["location"]).query)
        r = await browser.get(
            "/login", params={"next": "/", "app_challenge": challenge, "app_return": "Intent"}
        )
        assert r.status_code == 400


def test_the_app_names_its_custom_tab_and_says_when_android_lost_the_sign_in() -> None:
    android = Path(__file__).resolve().parent.parent / "android/app/src/main"
    main = (android / "kotlin/local/mtgassistantgateway/app/MainActivity.kt").read_text()
    assert "BrowserSignIn.startUrl(origin, next, challenge, fresh, customTab = true)" in main
    branch = main.split(
        "AuthTabIntent.RESULT_VERIFICATION_FAILED, AuthTabIntent.RESULT_VERIFICATION_TIMED_OUT ->", 1
    )[1]
    branch = branch.split("else -> Unit", 1)[0]
    assert "if (started == null)" in branch and "R.string.sign_in_interrupted" in branch
    strings = (android / "res/values/strings.xml").read_text()
    m = re.search(r'<string name="sign_in_interrupted">([^<]+)</string>', strings)
    assert m and m.group(1) == (
        "Android closed the app while you were signing in, so that sign-in was lost. Sign in again."
    )


async def test_return_page_render_is_recorded(harness: Harness) -> None:
    db = harness.app.state.gateway.db

    def shown() -> list[tuple[str, str]]:
        with db._lock:
            return db._conn.execute(
                "SELECT sub, detail_json FROM audit_log WHERE event = 'app_signin_tap_page'"
            ).fetchall()

    _v, challenge = pair()
    async with client(harness) as browser:
        page = await browser_leg(harness, browser, challenge)
        code = code_from(page)
        await browser.get(f"{RETURN_PATH}?code={code}")
        rows = shown()
        assert len(rows) == 1, rows
        sub, detail = rows[0]
        assert sub and json.loads(detail) == {"reason": "no new sign-in"}
        assert (await browser.get(f"{RETURN_PATH}?code={'a' * 43}")).status_code == 200
        assert len(shown()) == 1
    from mtg_gateway.companion import event_label

    assert event_label("app_signin_tap_page") == "App sign-in showed the “Open the app” page in the browser"


async def test_the_apps_address_shows_a_page_and_goes_to_the_provider_only_on_continue(
    harness: Harness,
) -> None:
    _v, challenge = pair()
    for back in (None, "intent", "scheme"):
        params = {"next": "/decks", "app_challenge": challenge, **({"app_return": back} if back else {})}
        async with client(harness) as browser:
            page = await browser.get("/login", params=params)
            assert page.status_code == 200, back
            assert "location" not in page.headers
            assert page.headers["cache-control"] == "no-store"
            name = harness.app.state.gateway.settings.server_name
            assert f"An app asked to sign in to “{name}”." in page.text
            assert "Continue only if you just pressed <b>Sign in</b> in the MTG Assistant" in page.text
            assert "value='continue'" in page.text and "value='cancel'" in page.text
            assert "form-action 'self' https://idp.test" in page.headers["content-security-policy"]
            token = leg_token(page)
            again = await browser.get("/login", params=params)
            assert again.status_code == 200 and "location" not in again.headers
            assert logins_started(harness) == 0, back
        async with client(harness) as other:
            r = await other.post("/login", data={"leg": token, "action": "continue"})
            assert r.status_code == 400 and "location" not in r.headers
            assert "Sign-in canceled" in r.text


async def test_continue_works_once_and_cancel_ends_the_leg(harness: Harness) -> None:
    _v, challenge = pair()
    params = {"next": "/decks", "app_challenge": challenge}
    async with client(harness) as browser:
        token = leg_token(await browser.get("/login", params=params))
        r = await browser.post("/login", data={"leg": "x" * 43, "action": "continue"})
        assert r.status_code == 400 and "location" not in r.headers
        token = leg_token(await browser.get("/login", params=params))
        ok = await browser.post("/login", data={"leg": token, "action": "continue"})
        assert ok.status_code == 303 and ok.headers["location"].startswith("https://idp.test")
        assert ok.headers["cache-control"] == "no-store"
        browser.cookies.set("__Host-mtg_app_leg", token, domain=urlparse(GATEWAY).hostname)
        twice = await browser.post("/login", data={"leg": token, "action": "continue"})
        assert twice.status_code == 400 and "location" not in twice.headers

        token = leg_token(await browser.get("/login", params=params))
        no = await browser.post("/login", data={"leg": token, "action": "cancel"})
        assert no.status_code == 200 and "location" not in no.headers
        assert "<h1>Sign-in canceled</h1>" in no.text and "Nothing was signed in." in no.text
        browser.cookies.set("__Host-mtg_app_leg", token, domain=urlparse(GATEWAY).hostname)
        late = await browser.post("/login", data={"leg": token, "action": "continue"})
        assert late.status_code == 400 and "location" not in late.headers


def logins_started(h: Harness) -> int:
    db = h.app.state.gateway.db
    with db._lock:
        return db._conn.execute("SELECT COUNT(*) FROM login_sessions").fetchone()[0]


def test_legs_expire_and_are_bounded() -> None:
    now = [0.0]
    legs = AppSignins(clock=lambda: now[0], leg_ttl=600)
    token = legs.start_leg("c" * 43, "/", None, False)
    assert legs.take_leg(token, None) is None
    assert legs.take_leg(token, "y" * 43) is None
    now[0] = 601
    assert legs.take_leg(token, token) is None
    token = legs.start_leg("c" * 43, "/", "scheme", True)
    leg = legs.take_leg(token, token)
    assert leg is not None and leg.app_return == "scheme" and leg.fresh
    for _ in range(600):
        legs.start_leg("c" * 43, "/", None, False)
    assert len(legs._legs) <= 500


def test_a_flood_of_legs_from_one_network_does_not_push_out_anothers() -> None:
    from mtg_gateway import app_signin

    legs = app_signin.AppSignins()
    mine = legs.start_leg("a" * 43, "/", None, False, "198.51.100.7")
    for _ in range(app_signin.MAX_PENDING + 50):
        legs.start_leg("b" * 43, "/", None, False, "203.0.113.9")
    assert legs.take_leg(mine, mine) is not None
