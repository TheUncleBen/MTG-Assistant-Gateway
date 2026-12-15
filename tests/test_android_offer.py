"""Issue rule IR-14 (C1 of the 0.7.48 round-2 review): the Android app is offered only to an
Android browser. Inside the app no page links to its own download ("I can see the Get the Android
App button from the Android app once it's been installed, which feels clunky"), and an iPhone, an
iPad or a computer, which cannot install it, is not offered it either. Every page that offers it
(Home's assistant tile, Account, Guided setup, the Guide, the site footer, push notification
settings) asks theme.offer_android."""

from __future__ import annotations

from pathlib import Path

import httpx
import pytest

from .test_suggest_browser import Server

NAV = {"Accept": "text/html"}
UAS = {
    "app": "Mozilla/5.0 (Linux; Android 15; SM-S938U) AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/130.0 Mobile Safari/537.36 MTGAssistant/0.7.48",
    "ipad": "Mozilla/5.0 (iPad; CPU OS 18_0 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) "
    "Version/18.0 Mobile/15E148 Safari/604.1",
    "iphone": "Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X) AppleWebKit/605.1.15 "
    "(KHTML, like Gecko) Version/18.0 Mobile/15E148 Safari/604.1",
    "windows": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/130.0 Safari/537.36",
    "android": "Mozilla/5.0 (Linux; Android 15; SM-S938U) AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/130.0 Mobile Safari/537.36",
}
PAGES = ("/", "/account", "/install", "/guide", "/guide/how-app", "/account/details/notifications")


@pytest.fixture
def server(tmp_path: Path):
    s = Server(tmp_path)
    s.start()
    try:
        yield s
    finally:
        s.stop()


def _offers(server: Server, sid: str, ua: str, path: str) -> bool:
    with httpx.Client(base_url=server.base, cookies={"mtg_session": sid}, headers=NAV) as c:
        r = c.get(path, headers={"User-Agent": ua}, follow_redirects=True)
    assert r.status_code == 200, (path, r.status_code)
    return "href='/install?for=android'" in r.text


@pytest.mark.parametrize("who", ["app", "ipad", "iphone", "windows"])
def test_no_page_offers_the_android_app_to_who_cannot_install_it(server: Server, who: str) -> None:
    sid = server.sign_in()
    offered = [p for p in PAGES if _offers(server, sid, UAS[who], p)]
    assert offered == [], f"{who}: the Android app is offered on {offered}"


def test_an_android_browser_is_offered_the_app(server: Server) -> None:
    sid = server.sign_in()
    for path in ("/", "/account", "/install"):
        assert _offers(server, sid, UAS["android"], path), path


def test_the_guide_calls_the_app_this_app_inside_it(server: Server) -> None:
    sid = server.sign_in()
    with httpx.Client(base_url=server.base, cookies={"mtg_session": sid}, headers=NAV) as c:
        index = c.get("/guide", headers={"User-Agent": UAS["app"]}).text
    assert "Use this app" in index and "Use the Android app" not in index
