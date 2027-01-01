from __future__ import annotations

import json
import os
import re
import secrets
import threading
import time
from pathlib import Path

import httpx
import pytest
import uvicorn

from mtg_gateway.app import create_app
from mtg_gateway.archidekt import ArchidektClient, Pacer
from mtg_gateway.db import Database
from mtg_gateway.oidc import OIDCClient
from mtg_gateway.scan.bulk import as_of_line
from mtg_gateway.scan.scryfall import ScryfallClient

from .conftest import CLIENT_ID, CLIENT_SECRET, IDP, make_settings
from .edit_changes import without_rows
from .fake_archidekt import FakeArchidekt
from .fake_printings import sol_ring_printings
from .fake_scryfall import FakeScryfall
from .test_card_search_filters_browser import CONTRAST
from .test_deck_menu_browser import PNG
from .test_overflow_sweep_browser import MEASURE
from .test_scan_browser import _chromium_path, _free_port, _serve
from .waits import expect, open_page, quiet, reload_page, resize, settled, styled

pytest.importorskip("playwright")

EDIT_URL = re.compile(r"/api/v1/decks/42/edit$")
SHOTS = os.environ.get("MTG_PICKER_SHOTS", "")


class Server:
    def __init__(self, tmp_path: Path, *, writes: bool = True, fillers: int = 0, page_size: int = 175):
        self.port = _free_port()
        self.base = f"http://127.0.0.1:{self.port}"
        settings = make_settings(
            tmp_path,
            public_url=self.base,
            allowed_hosts=["127.0.0.1", f"127.0.0.1:{self.port}"],
            archidekt_base="https://ark.test/api",
            writes_enabled=writes,
        )
        self.db = Database(settings.db_path)
        oidc = OIDCClient(IDP, CLIENT_ID, CLIENT_SECRET, settings.callback_url, settings.oidc_scopes)
        self.ark = FakeArchidekt()
        self.ark.add_side_row(42, "Sol Ring")
        client = ArchidektClient(settings.archidekt_base, "test", Pacer(0.0), http=self.ark.client())
        self.app = create_app(settings, db=self.db, oidc=oidc, archidekt=client)
        self.app.state.gateway.membership = None
        self.sf = FakeScryfall()
        self.sf.extra_cards = sol_ring_printings(fillers)
        self.sf.page_size = page_size
        self.app.state.gateway.scan.scryfall = ScryfallClient(
            "https://scryfall.test", min_interval=0.0, http=self.sf.client()
        )
        self.server = uvicorn.Server(
            uvicorn.Config(self.app, host="127.0.0.1", port=self.port, log_level="warning")
        )
        self.thread = threading.Thread(target=_serve(self.server, self.port), daemon=True)

    def start(self) -> None:
        self.thread.start()
        for _ in range(100):
            try:
                if httpx.get(f"{self.base}/healthz", timeout=1).status_code == 200:
                    return
            except httpx.HTTPError:
                time.sleep(0.1)
        raise RuntimeError("gateway did not start")

    def stop(self) -> None:
        self.server.should_exit = True
        self.thread.join(timeout=10)

    def sign_in_and_link(self) -> str:
        sid = secrets.token_urlsafe(32)
        self.db.upsert_user(
            "user-1", email="alice@example.test", name="Alice", preferred_username="alice", groups=[]
        )
        self.db.create_browser_session(sid, "user-1", 3600)
        h = httpx.Client(base_url=self.base, cookies={"mtg_session": sid})
        csrf = re.search(r"name='csrf' value='([0-9a-f]+)'", h.get("/account/details").text).group(1)
        r = h.post(
            "/account",
            data={
                "csrf": csrf,
                "action": "link",
                "archidekt_login": "alice",
                "archidekt_password": "pw-alice",
                "accept_risk": "1",
            },
        )
        assert r.status_code == 303, r.text
        return sid

    def sol_ring(self) -> list[tuple[str, str, str]]:
        return [
            (c["card"]["edition"]["editioncode"], c["card"]["collectorNumber"], c.get("modifier") or "Normal")
            for c in self.ark.decks[42]["cards"]
            if c["card"]["oracleCard"]["name"] == "Sol Ring" and c["categories"] != ["Maybeboard"]
        ]


def _server(tmp_path: Path, **kw):
    s = Server(tmp_path, **kw)
    s.start()
    return s


@pytest.fixture
def server(tmp_path: Path):
    s = _server(tmp_path)
    try:
        yield s
    finally:
        s.stop()


_EXE: dict[str, str] = {}


def _chromium() -> None:
    _EXE["path"] = _chromium_path()
    if _EXE["path"] == "missing":
        pytest.skip("no Chromium available for Playwright")


WHY_CLOSED = """
window.__mselLog = [];
(() => {
  const log = (...a) => {
    window.__mselLog.push([Math.round(performance.now()), ...a]);
    if (window.__mselLog.length > 60) window.__mselLog.shift();
  };
  const name = e => e === document ? 'document' : e === window ? 'window'
    : !e || !e.tagName ? String(e)
    : e.tagName + (e.id ? '#' + e.id : '')
      + (typeof e.className === 'string' && e.className ? '.' + e.className.split(' ').join('.') : '');
  document.addEventListener('scroll', e => log('scroll', name(e.target)), true);
  window.addEventListener('resize', () => log('resize', innerWidth + 'x' + innerHeight));
  document.addEventListener('pointerdown', e => log('pointerdown', name(e.target)), true);
  document.addEventListener('focusin', e => log('focus', name(e.target)), true);
  const remove = Node.prototype.removeChild;
  Node.prototype.removeChild = function (c) {
    if (c && c.classList && c.classList.contains('msel-list'))
      log('list closed', (new Error()).stack.split(String.fromCharCode(10)).slice(2, 7).join(' < '));
    return remove.call(this, c);
  };
})();
"""


def _page(
    p,
    server: Server,
    sid: str,
    width: int,
    *,
    theme: str = "light",
    height: int = 900,
    touch: bool = False,
    tz: str = "",
):
    browser = p.chromium.launch(executable_path=_EXE["path"], args=["--no-sandbox"])
    kw = {"has_touch": True, "is_mobile": True} if touch else {}
    if tz:
        kw["timezone_id"] = tz
    ctx = browser.new_context(viewport={"width": width, "height": height}, **kw)
    ctx.add_cookies(
        [
            {"name": "mtg_session", "value": sid, "url": server.base},
            {"name": "mtg_theme", "value": theme, "url": server.base},
        ]
    )
    ctx.route(
        re.compile(r"https://cards\.scryfall\.io/.*"),
        lambda route: route.fulfill(status=200, content_type="image/png", body=PNG),
    )
    ctx.add_init_script(WHY_CLOSED)
    page = ctx.new_page()
    errors: list[str] = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    return browser, page, errors


def _open_menu(page, card) -> None:
    card.scroll_into_view_if_needed()
    box = card.bounding_box()
    card.evaluate(
        "(c, xy) => c.dispatchEvent(new MouseEvent('contextmenu', {bubbles: true, cancelable: true,"
        " clientX: xy[0], clientY: xy[1]}))",
        [box["x"] + min(60, box["width"] / 2), box["y"] + box["height"] / 2],
    )
    page.locator(".ctxmenu[role=menu]").wait_for(timeout=3000)


def _open_picker(page, card) -> None:
    _open_menu(page, card)
    page.locator(".ctxmenu [role=menuitem]", has_text="Printings…").click()
    page.locator(".printpick.open[role=dialog]").wait_for(timeout=3000)
    page.locator(".printpick .pptile").first.wait_for(timeout=5000)


def _tiles(page) -> list[str]:
    return page.evaluate(
        "() => [...document.querySelectorAll('.printpick .pptile .ppcode')]"
        ".map(e => e.innerText.replace(/\\u00a0/g, ' '))"
    )


def _choose(page, label: str, value: str) -> None:
    btn = page.locator(f".printpick .msel-btn[aria-label='{label}']")
    if not btn.is_visible():
        page.locator(".printpick .ppfiltbtn").click()
    btn.click()
    try:
        page.locator(".msel-list [role=option]", has_text=value).first.click(timeout=10_000)
    except Exception as exc:
        log = page.evaluate("() => window.__mselLog || []")
        raise AssertionError(
            f"{label} list closed before {value!r} was clicked:\n" + "\n".join(map(str, log))
        ) from exc
    quiet(page)


COVERED = """
() => {
  const dlg = document.querySelector('.printpick.open');
  if (!dlg) return ['no picker is open'];
  const out = [], vw = document.documentElement.clientWidth, vh = window.innerHeight;
  const sel = 'button, input:not([type=hidden]):not([type=checkbox]), .msel-btn, a[href], label.switch';
  for (const el of dlg.querySelectorAll(sel)) {
    if (el.matches('select.msel-native') || el.closest('[hidden]') || el.closest('[inert]')) continue;
    const cs = getComputedStyle(el);
    if (cs.display === 'none' || cs.visibility === 'hidden') continue;
    const r = el.getBoundingClientRect();
    if (!(r.width > 0 && r.height > 0)) continue;
    let top = Math.max(r.top, 0), bottom = Math.min(r.bottom, vh);
    const sc = el.parentElement.closest('.ppscroll, .pppreview');
    if (sc) {
      const s = sc.getBoundingClientRect();
      top = Math.max(top, s.top);
      bottom = Math.min(bottom, s.bottom);
    }
    if (bottom - top < 4) continue;
    const name = (el.getAttribute('aria-label') || el.innerText || '').trim().slice(0, 30);
    const label = el.tagName.toLowerCase() + ' "' + name + '"';
    if (r.left < -1 || r.right > vw + 1) out.push(label + ' outside the window');
    const x = r.left + r.width / 2, y = (top + bottom) / 2;
    const hit = document.elementFromPoint(x, y);
    if (!hit || !(hit === el || el.contains(hit)))
      out.push(label + ' covered by ' + (hit ? hit.tagName + '.' + hit.className : 'nothing'));
  }
  return out;
}
"""

SMALL = """
() => {
  const out = [];
  const dlg = document.querySelector('.printpick.open');
  for (const el of dlg.querySelectorAll('button, input[type=search], .msel-btn, label.switch')) {
    if (el.closest('[hidden]') || el.closest('[inert]')) continue;
    const r = el.getBoundingClientRect();
    if (!(r.width > 0 && r.height > 0)) continue;
    if (r.height < 43.5 || r.width < 43.5)
      out.push((el.getAttribute('aria-label') || el.innerText).trim().slice(0, 30) + ' '
        + Math.round(r.width) + 'x' + Math.round(r.height));
  }
  return out;
}
"""

TEXT = (
    ".printpick h2, .printpick .ppstatus, .printpick .ppsetname, .printpick .ppcode, .printpick .ppprice,"
    " .printpick .ppchip, .printpick .ppmark, .printpick label.switch, .printpick .msel-btn,"
    " .printpick .ppfiltbtn, .printpick .ppmore .btn, .printpick .pppreview h3, .printpick .ppline,"
    " .printpick .ppprices dt, .printpick .ppprices dd, .printpick .ppnote, .printpick .ppacts button,"
    " .printpick .pphint"
)


def _shot(page, name: str) -> None:
    if SHOTS:
        Path(SHOTS).mkdir(parents=True, exist_ok=True)
        page.screenshot(path=str(Path(SHOTS) / f"{name}.png"))


def _shots_both_themes(page, name: str) -> None:
    if SHOTS:
        for theme in ("light", "dark"):
            page.evaluate("t => document.documentElement.setAttribute('data-theme', t)", theme)
            settled(page)
            _shot(page, f"{name}-{theme}")
        page.evaluate("() => document.documentElement.setAttribute('data-theme', 'light')")


def test_change_printing_from_the_card_menu_saves_with_undo(server: Server) -> None:
    from playwright.sync_api import sync_playwright

    _chromium()
    sid = server.sign_in_and_link()
    assert server.sol_ring() == [("cmr", "472", "Normal")]
    with sync_playwright() as p:
        browser, page, errors = _page(p, server, sid, 1280)
        open_page(page, f"{server.base}/decks/42?view=text")
        url = page.url
        card = page.locator(".deckview .row[data-card='Sol Ring'][data-zone='main']")
        side = page.locator(".deckview .row[data-card='Sol Ring'][data-zone='side']")
        _open_menu(page, side)
        labels = page.locator(".ctxmenu [role=menuitem]").all_inner_texts()
        assert any("Printings…" in x for x in labels), labels
        page.keyboard.press("Escape")
        _open_menu(page, card)
        labels = page.locator(".ctxmenu [role=menuitem]").all_inner_texts()
        assert any("Printings…" in x for x in labels), labels
        page.locator(".ctxmenu [role=menuitem]", has_text="Printings…").click()
        dlg = page.locator(".printpick.open[role=dialog]")
        dlg.wait_for(timeout=3000)
        assert page.locator(".ctxmenu").count() == 0
        assert dlg.get_attribute("aria-modal") == "true"
        assert page.locator("#pp-title").inner_text() == "Printings of “Sol Ring”"
        assert page.evaluate("() => document.activeElement.getAttribute('aria-label')") == "Close"
        page.locator(".printpick .pptile").first.wait_for(timeout=5000)
        codes = _tiles(page)
        assert codes[0].startswith("FRC #21") and "CMR #472 · 2020" in codes, codes
        assert not any(c.startswith(("YMID", "FUT", "STA")) for c in codes), codes
        assert "2 digital-only or preview printings hidden." in page.locator(".ppstatus").inner_text()
        cur = page.locator(".printpick .pptile.current")
        assert cur.count() == 1 and "CMR #472" in cur.inner_text() and "Current" in cur.inner_text()
        assert (
            "Commander Legends" in cur.inner_text()
            and "Normal" in cur.inner_text()
            and "$1.46" in cur.inner_text()
        )
        sld = page.locator(".printpick .pptile", has_text="SLD #1074")
        assert "Secret Lair Drop" in sld.inner_text() and "Etched" in sld.inner_text()
        assert "$4.50" in sld.inner_text()
        page.mouse.move(640, 4)
        assert "Commander Legends" in page.locator(".pppreview h3").inner_text()
        assert page.locator(".pppreview .ppuse").is_disabled()
        status = page.locator(".ppstatus")
        own = "The card's current printing is shown too."
        page.locator("#pp-q").fill("secret")
        assert sorted(_tiles(page)[:2]) == ["SLD #1074 · 2022", "SLD #1075 · 2022"]
        assert _tiles(page)[2:] == ["CMR #472 · 2020"]
        assert status.inner_text().startswith("2 of 8 printings match. " + own)
        assert page.locator(".printpick .pptile.current", has_text="CMR #472").count() == 1
        page.locator("#pp-q").fill("LEA")
        assert _tiles(page) == ["LEA #270 · 1993", "CMR #472 · 2020"]
        assert status.inner_text().startswith("1 of 8 printings matches. " + own)
        for order in ("Oldest first", "Cheapest (USD)", "Newest first"):
            _choose(page, "Sort by", order)
            assert _tiles(page) == ["LEA #270 · 1993", "CMR #472 · 2020"], (order, _tiles(page))
        page.locator("#pp-q").fill("secret")
        for order, first in (("Oldest first", "SLD #1074 · 2022"), ("Cheapest (USD)", "SLD #1075 · 2022")):
            _choose(page, "Sort by", order)
            got = _tiles(page)
            assert got[2:] == ["CMR #472 · 2020"] and got[0] == first, (order, got)
            if order == "Oldest first":
                _shots_both_themes(page, "own-oldest-first-1280")
        _choose(page, "Sort by", "Newest first")
        page.locator("#pp-q").fill("CMR")
        assert _tiles(page) == ["CMR #472 · 2020"]
        assert own not in status.inner_text()
        page.locator("#pp-q").fill("")
        _choose(page, "Finish", "Etched")
        assert sorted(_tiles(page)[:2]) == ["SLD #1074 · 2022", "SLD #1075 · 2022"]
        assert _tiles(page)[2:] == ["CMR #472 · 2020"]
        assert status.inner_text().startswith("2 of 8 printings match. " + own)
        _choose(page, "Finish", "Any finish")
        _choose(page, "Frame", "1993 frame")
        assert _tiles(page) == ["4ED #325 · 1995", "LEA #270 · 1993", "CMR #472 · 2020"]
        _choose(page, "Border", "White border")
        assert _tiles(page) == ["4ED #325 · 1995", "CMR #472 · 2020"]
        assert status.inner_text().startswith("1 of 8 printings matches. " + own)
        _choose(page, "Border", "Borderless")
        assert _tiles(page) == ["CMR #472 · 2020"]
        assert status.inner_text().startswith(
            "0 of 8 printings match. Only the card's current printing is shown."
        )
        assert page.locator(".ppempty", has_text="No printing matches these filters.").is_visible()
        page.locator(".ppempty button", has_text="Clear filters").click()
        assert len(_tiles(page)) == 8
        _choose(page, "Sort by", "Oldest first")
        assert _tiles(page)[0] == "LEA #270 · 1993"
        assert "$3,500.00" in page.locator(".printpick .pptile", has_text="LEA #270").inner_text()
        _choose(page, "Sort by", "Cheapest (USD)")
        cheap = _tiles(page)
        assert cheap[:3] == ["4ED #325 · 1995", "FRC #21 · 2026", "CMR #472 · 2020"], cheap
        _choose(page, "Sort by", "Newest first")
        page.locator(".printpick label.switch").click()
        codes = _tiles(page)
        assert any(c.startswith("YMID") for c in codes) and any(c.startswith("FUT") for c in codes)
        assert not any(c.startswith("STA") for c in codes)
        assert "Digital only" in page.locator(".pptile", has_text="YMID #12").inner_text()
        assert "Preview" in page.locator(".pptile", has_text="FUT #99").inner_text()
        page.locator(".printpick label.switch").click()
        sld.hover()
        pv = page.locator(".pppreview")
        assert (
            "Secret Lair Drop" in pv.locator("h3").inner_text()
            and "SLD #1074" in pv.locator(".ppline").inner_text()
        )
        assert pv.locator(".ppbig img").count() == 1
        assert (
            pv.locator(".ppnote").inner_text()
            == "Not made in a normal finish: the card becomes etched with this printing."
        )
        assert (
            "Etched" in pv.locator(".ppprices").inner_text()
            and "$4.50" in pv.locator(".ppprices").inner_text()
        )
        sld.click()
        assert page.evaluate("() => document.activeElement.innerText") == "Use this printing"
        with page.expect_request(EDIT_URL) as req:
            page.locator(".pppreview .ppuse").click()
        sent = json.loads(req.value.post_data)
        assert without_rows(sent["changes"]) == [
            {
                "action": "set_printing",
                "card_name": "Sol Ring",
                "set_code": "sld",
                "collector_number": "1074",
                "finish": "etched",
            }
        ]
        assert sent["confirmed"] is False
        assert (sent["view"], sent["group"], sent["sort"]) == ("text", "category", "name")
        assert page.locator(".printpick.open").count() == 0
        assert card.get_attribute("data-set") == "SLD 1074" and card.get_attribute("data-finish") == "Etched"
        toast = page.locator(".deck-toast .msg", has_text="Saved")
        toast.wait_for(timeout=8000)
        assert toast.inner_text() == (
            "Saved. Sol Ring is now SLD #1074, Etched: that printing is not made in Normal. "
            "Snapshot kept under History."
        )
        assert server.sol_ring() == [("sld", "1074", "Etched")]
        assert card.locator(".set").first.get_attribute("title") == "SLD #1074"
        assert card.locator(".set").inner_text() == "SLD" and card.locator(".finish").inner_text() == "E"
        assert page.url == url
        with page.expect_request(EDIT_URL) as req2:
            page.locator(".deck-toast button", has_text="Undo").click()
        back = without_rows(json.loads(req2.value.post_data)["changes"])
        assert back[0].pop("was")["finish"] == "etched"
        assert back == [
            {
                "action": "set_printing",
                "card_name": "Sol Ring",
                "set_code": "cmr",
                "collector_number": "472",
                "finish": "normal",
            }
        ]
        page.locator(".deck-toast .msg", has_text="Undone").wait_for(timeout=8000)
        assert server.sol_ring() == [("cmr", "472", "Normal")]
        assert card.get_attribute("data-set") == "CMR 472" and card.get_attribute("data-finish") == "Normal"
        assert card.locator(".finish").count() == 0
        _open_picker(page, card)
        page.locator(".printpick .pptile", has_text="SLD #1075").click()
        with page.expect_request(EDIT_URL) as req3:
            page.locator(".pppreview .ppuse").click()
        assert "finish" not in json.loads(req3.value.post_data)["changes"][0]
        page.locator(".deck-toast .msg", has_text="Saved").wait_for(timeout=8000)
        assert (
            page.locator(".deck-toast .msg").inner_text()
            == "Saved. Sol Ring is now SLD #1075. Snapshot kept under History."
        )
        assert server.sol_ring() == [("sld", "1075", "Normal")]
        assert errors == []
        browser.close()


def test_picker_keyboard_escape_and_the_phone_preview(server: Server) -> None:
    from playwright.sync_api import sync_playwright

    _chromium()
    sid = server.sign_in_and_link()
    with sync_playwright() as p:
        browser, page, errors = _page(p, server, sid, 1280)
        open_page(page, f"{server.base}/decks/42?view=text")
        card = page.locator(".deckview .row[data-card='Sol Ring'][data-zone='main']")
        _open_picker(page, card)
        inside = "() => !!document.activeElement.closest('.printpick')"
        for _ in range(40):
            page.keyboard.press("Tab")
            assert page.evaluate(inside)
        for _ in range(5):
            page.keyboard.press("Shift+Tab")
            assert page.evaluate(inside)
        page.locator(".printpick .pptile", has_text="LEA #270").focus()
        assert "Limited Edition Alpha" in page.locator(".pppreview h3").inner_text()
        page.keyboard.press("Enter")
        assert page.evaluate("() => document.activeElement.innerText") == "Use this printing"
        page.keyboard.press("Escape")
        assert page.locator(".printpick.open").count() == 0
        assert page.evaluate("() => document.activeElement.getAttribute('data-card')") == "Sol Ring"
        assert server.sol_ring() == [("cmr", "472", "Normal")]
        _open_picker(page, card)
        page.mouse.click(5, 5)
        assert page.locator(".printpick.open").count() == 0
        browser.close()
        browser, page, errors = _page(p, server, sid, 360, touch=True, height=780)
        open_page(page, f"{server.base}/decks/42?view=text")
        card = page.locator(".deckview .row[data-card='Sol Ring'][data-zone='main']")
        _open_picker(page, card)
        assert page.locator(".pppreview").is_hidden()
        assert page.locator(".printpick .msel-btn[aria-label='Finish']").is_hidden()
        page.locator(".printpick .ppfiltbtn").tap()
        assert page.locator(".printpick .msel-btn[aria-label='Finish']").is_visible()
        assert page.locator(".printpick .ppfiltbtn").get_attribute("aria-expanded") == "true"
        page.locator(".printpick .ppfiltbtn").tap()
        page.locator(".printpick .pptile", has_text="SLD #1075").tap()
        pv = page.locator(".pppreview")
        assert pv.is_visible() and "Secret Lair Drop" in pv.locator("h3").inner_text()
        assert page.locator(".pppreview .ppback").is_visible()
        assert page.evaluate("() => document.querySelector('.printpick .ppscroll').inert") is True
        page.locator(".pppreview .ppback").tap()
        assert pv.is_hidden()
        page.locator(".printpick .pptile", has_text="SLD #1075").tap()
        page.keyboard.press("Escape")
        assert pv.is_hidden() and page.locator(".printpick.open").count() == 1
        page.keyboard.press("Escape")
        assert page.locator(".printpick.open").count() == 0
        assert errors == []
        browser.close()


def test_load_more_pages_and_filters_go_to_scryfall(tmp_path: Path) -> None:
    from playwright.sync_api import sync_playwright

    s = _server(tmp_path, fillers=19, page_size=10)
    try:
        _chromium()
        sid = s.sign_in_and_link()
        with sync_playwright() as p:
            browser, page, errors = _page(p, s, sid, 1280)
            open_page(page, f"{s.base}/decks/42?view=text")
            _open_picker(page, page.locator(".deckview .row[data-card='Sol Ring'][data-zone='main']"))
            status = page.locator(".ppstatus")
            assert status.inner_text().startswith("Showing 10 of 30 printings."), status.inner_text()
            _shots_both_themes(page, "own-more-pages-1280")
            more = page.locator(".printpick .ppmore button")
            assert more.inner_text() == "Load more printings"
            first = len(_tiles(page))
            more.click()
            page.wait_for_function(
                "() => document.querySelector('.ppstatus').innerText.startsWith('Showing 20 of 30')"
            )
            assert len(_tiles(page)) > first
            more.click()
            page.wait_for_function(
                "() => document.querySelector('.ppstatus').innerText.startsWith('Showing 30 of 30')"
            )
            assert page.locator(".printpick .ppmore").is_hidden()
            pages = [q for q in s.sf.print_searches if " set:" not in q["q"]]
            assert [q.get("page") for q in pages] == [None, "2", "3"]
            own = [q for q in s.sf.print_searches if " set:" in q["q"]]
            assert [q["q"].split(" ", 1)[1] for q in own] in ([], ["set:cmr cn:472"])
            _choose(page, "Frame", "1993 frame")
            page.wait_for_function("() => document.querySelectorAll('.printpick .pptile').length === 3")
            assert _tiles(page) == ["4ED #325 · 1995", "LEA #270 · 1993", "CMR #472 · 2020"]
            assert "The card's current printing is shown too." in status.inner_text()
            assert [q for q in s.sf.print_searches if " set:" not in q["q"]][-1]["q"].endswith(" frame:1993")
            _choose(page, "Border", "Borderless")
            page.wait_for_function("() => document.querySelectorAll('.printpick .pptile').length === 1")
            assert page.locator(".ppempty", has_text="No printing matches these filters.").is_visible()
            assert status.inner_text() == "Only the card's current printing is shown.", status.inner_text()
            _shots_both_themes(page, "own-scryfall-none-1280")
            _choose(page, "Border", "Any border")
            _choose(page, "Frame", "Any frame")
            _choose(page, "Sort by", "Cheapest (USD)")
            page.wait_for_function(
                "() => document.querySelector('.ppstatus').innerText.startsWith('Showing 10 of 30')"
            )
            last = [q for q in s.sf.print_searches if " set:" not in q["q"]][-1]
            assert last["order"] == "usd" and last["dir"] == "asc"
            assert _tiles(page)[0] == "4ED #325 · 1995"
            _choose(page, "Sort by", "Oldest first")
            page.wait_for_function(
                "() => document.querySelector('.ppstatus').innerText.includes('printing is shown too')"
            )
            assert status.inner_text().startswith("Showing 10 of 30 printings."), status.inner_text()
            assert len(_tiles(page)) == 11 and _tiles(page)[-1] == "CMR #472 · 2020", _tiles(page)
            _shots_both_themes(page, "own-more-pages-off-page-1280")
            assert errors == []
            browser.close()
    finally:
        s.stop()


def test_writes_off_keeps_the_printing_change_as_a_proposal(tmp_path: Path) -> None:
    from playwright.sync_api import sync_playwright

    s = _server(tmp_path, writes=False)
    try:
        _chromium()
        sid = s.sign_in_and_link()
        with sync_playwright() as p:
            browser, page, errors = _page(p, s, sid, 1280)
            open_page(page, f"{s.base}/decks/42?view=text")
            _open_picker(page, page.locator(".deckview .row[data-card='Sol Ring'][data-zone='main']"))
            page.locator(".printpick .pptile", has_text="SLD #1075").click()
            page.locator(".pppreview .ppuse").click()
            page.wait_for_url(re.compile(r"/proposals/[^/]+$"), timeout=8000)
            assert "SLD 1075" in page.locator("main").inner_text().upper()
            assert s.sol_ring() == [("cmr", "472", "Normal")]
            assert errors == []
            browser.close()
    finally:
        s.stop()


def test_card_menu_near_the_bottom_keeps_move_to_usable(server: Server) -> None:
    from playwright.sync_api import sync_playwright

    _chromium()
    sid = server.sign_in_and_link()
    with sync_playwright() as p:
        browser, page, errors = _page(p, server, sid, 1366, height=900)
        open_page(page, f"{server.base}/decks/42?view=text")
        card = page.locator(".deckview .row[data-card='Cultivate']").first
        card.scroll_into_view_if_needed()
        card.evaluate(
            "c => c.dispatchEvent(new MouseEvent('contextmenu', {bubbles: true, cancelable: true,"
            " clientX: 300, clientY: 880}))"
        )
        menu = page.locator(".ctxmenu[role=menu]")
        menu.wait_for(timeout=3000)
        menu.locator(".more").click()
        sub = menu.locator(".sub")
        box = sub.bounding_box()
        assert box["height"] > 120, box
        mbox = menu.bounding_box()
        assert mbox["y"] >= 0 and mbox["y"] + mbox["height"] <= 900, mbox
        found = page.evaluate(
            """() => {
              const sub = document.querySelector('.ctxmenu .sub'), out = [];
              const s = sub.getBoundingClientRect();
              for (const b of sub.querySelectorAll('button')) {
                const r = b.getBoundingClientRect();
                if (r.bottom < s.top || r.top > s.bottom) continue;
                if (r.height < 30) out.push(b.innerText + ' is ' + r.height + 'px');
                const y = (Math.max(r.top, s.top) + Math.min(r.bottom, s.bottom)) / 2;
                const hit = document.elementFromPoint(r.left + r.width / 2, y);
                if (!hit || !(hit === b || b.contains(hit))) out.push(b.innerText + ' covered');
              }
              return out;
            }"""
        )
        assert found == [], found
        target = sub.locator("button:not([disabled])").filter(has_not_text="New category").last
        target.scroll_into_view_if_needed()
        to = target.inner_text().strip()
        with page.expect_request(EDIT_URL) as req:
            target.click()
        assert json.loads(req.value.post_data)["changes"][0]["category"] == to
        page.locator(".deck-toast .msg", has_text="Saved").wait_for(timeout=8000)
        page.wait_for_function(
            "() => { const m = document.querySelector('.deck-toast .msg');"
            " return !/Refreshing|Saving/.test(m ? m.innerText : ''); }",
            timeout=8000,
        )
        resize(page, {"width": 1366, "height": 420})
        page.wait_for_function("() => window.innerHeight === 420", timeout=3000)
        page.evaluate("() => new Promise(r => requestAnimationFrame(() => r()))")
        card.evaluate(
            "c => c.dispatchEvent(new MouseEvent('contextmenu', {bubbles: true, cancelable: true,"
            " clientX: 300, clientY: 400}))"
        )
        menu.wait_for(timeout=3000)
        menu.locator(".more").click()
        heights = page.evaluate(
            "() => [...document.querySelectorAll('.ctxmenu > [role=menuitem], .ctxmenu > .sub')]"
            ".filter(e => !e.hidden).map(e => e.getBoundingClientRect().height)"
        )
        assert min(heights) >= 30, heights
        mbox = menu.bounding_box()
        assert mbox["y"] >= 0 and mbox["y"] + mbox["height"] <= 420, mbox
        assert page.evaluate(
            "() => { const m = document.querySelector('.ctxmenu'); return m.scrollHeight > m.clientHeight; }"
        )
        assert errors == []
        browser.close()


SIZES = [(360, "light"), (360, "dark"), (673, "light"), (673, "dark"), (1280, "light"), (1280, "dark")]


@pytest.mark.parametrize(("width", "theme"), SIZES)
def test_picker_fits_reads_and_touches_at_every_size(server: Server, width: int, theme: str) -> None:
    from playwright.sync_api import sync_playwright

    _chromium()
    sid = server.sign_in_and_link()
    touch = width < 900
    with sync_playwright() as p:
        browser, page, errors = _page(
            p, server, sid, width, theme=theme, touch=touch, height=800 if touch else 900
        )
        open_page(page, f"{server.base}/decks/42?view=grid")
        card = page.locator(".deckview .c[data-card='Sol Ring'][data-zone='main']")
        _open_menu(page, card)
        _shot(page, f"menu-{width}-{theme}")
        page.locator(".ctxmenu [role=menuitem]", has_text="Printings…").click()
        page.locator(".printpick .pptile").first.wait_for(timeout=5000)
        settled(page)
        problems = page.evaluate(MEASURE) + page.evaluate(COVERED)
        assert problems == [], problems
        assert page.evaluate(CONTRAST, TEXT) == []
        if touch:
            assert page.evaluate(SMALL) == []
        _shot(page, f"picker-{width}-{theme}")
        if width < 600:
            page.locator(".printpick .ppfiltbtn").tap()
            assert page.evaluate(MEASURE) + page.evaluate(COVERED) == []
            assert page.evaluate(CONTRAST, TEXT) == []
            assert page.evaluate(SMALL) == []
            _shot(page, f"picker-filters-{width}-{theme}")
            page.locator(".printpick .ppfiltbtn").tap()
        page.locator("#pp-q").fill("secret")
        expect(page.locator(".ppstatus")).to_contain_text("The card's current printing is shown too.")
        settled(page)
        assert "The card's current printing is shown too." in page.locator(".ppstatus").inner_text()
        assert page.evaluate(MEASURE) + page.evaluate(COVERED) == []
        assert page.evaluate(CONTRAST, TEXT + ", .printpick .ppstatus") == []
        _shot(page, f"own-{width}-{theme}")
        page.locator("#pp-q").fill("zzz")
        expect(page.locator(".ppempty", has_text="No printing matches these filters.")).to_be_visible()
        settled(page)
        assert page.locator(".ppempty", has_text="No printing matches these filters.").is_visible()
        assert page.locator(".ppstatus").inner_text().count("No printing matches") == 0
        assert "Only the card's current printing is shown." in page.locator(".ppstatus").inner_text()
        assert page.evaluate(MEASURE) + page.evaluate(COVERED) == []
        assert page.evaluate(CONTRAST, TEXT + ", .printpick .ppstatus, .printpick .ppempty p") == []
        _shot(page, f"own-none-{width}-{theme}")
        page.locator("#pp-q").fill("")
        tile = page.locator(".printpick .pptile", has_text="SLD #1074")
        if touch:
            tile.tap()
        else:
            tile.click()
        page.locator(".pppreview .ppnote").wait_for(timeout=3000)
        settled(page)
        problems = page.evaluate(MEASURE) + page.evaluate(COVERED)
        assert problems == [], problems
        assert page.evaluate(CONTRAST, TEXT) == []
        if touch:
            assert page.evaluate(SMALL) == []
        _shot(page, f"preview-{width}-{theme}")
        assert errors == []
        browser.close()


TOAST = ".deck-toast .msg, .deck-toast button"


STALE_SCROLL_THEN_OPEN = """
() => {
  const box = document.querySelector('.printpick .ppbox');
  const btn = document.querySelector(".printpick .msel-btn[aria-label='Frame']");
  box.querySelector('.ppmain').style.flex = 'none';
  window.__boxScrolled = false;
  box.addEventListener('scroll', () => { window.__boxScrolled = true; }, { once: true });
  box.scrollTop += 6;
  btn.click();
  return box.scrollTop;
}
"""


SCROLL_THE_BOX = """
() => {
  const box = document.querySelector('.printpick .ppbox');
  const spacer = document.createElement('div');
  spacer.style.cssText = 'flex:none;height:600px';
  box.appendChild(spacer);
  const before = box.scrollTop;
  window.__boxScrolled = false;
  box.addEventListener('scroll', () => { window.__boxScrolled = true; }, { once: true });
  box.scrollTop = before > 0 ? 0 : 40;
  return [before, box.scrollTop];
}
"""


def test_a_resting_pointer_never_takes_the_keyboards_place_in_the_preview(server: Server) -> None:
    from playwright.sync_api import sync_playwright

    _chromium()
    sid = server.sign_in_and_link()
    with sync_playwright() as p:
        browser, page, errors = _page(p, server, sid, 1280)
        open_page(page, f"{server.base}/decks/42?view=text")
        card = page.locator(".deckview .row[data-card='Sol Ring'][data-zone='main']")
        _open_picker(page, card)
        page.locator(".printpick .pptile", has_text="LEA #270").focus()
        page.keyboard.press("Enter")
        assert page.evaluate("() => document.activeElement.innerText") == "Use this printing"
        page.locator(".printpick .pptile", has_text="SLD #1075").hover()
        assert page.evaluate("() => document.activeElement.innerText") == "Use this printing"
        assert "Limited Edition Alpha" in page.locator(".pppreview h3").inner_text()
        assert errors == []
        browser.close()


def test_the_picker_finds_the_rows_own_printing_and_waits_out_a_busy_answer(server: Server) -> None:
    from playwright.sync_api import sync_playwright

    _chromium()
    sid = server.sign_in_and_link()
    busy = json.dumps({"ok": False, "error": "busy", "message": "other card lookups are still running"})
    down = json.dumps({"ok": False, "error": "unavailable", "message": "Scryfall did not answer"})
    prints = re.compile(r"/scan/api/prints\?")
    with sync_playwright() as p:
        browser, page, errors = _page(p, server, sid, 1280)
        asked: list[str] = []
        page.on("request", lambda r: asked.append(r.url) if "/scan/api/" in r.url else None)
        left = {"busy": 1}

        def once_busy(route) -> None:
            if left["busy"]:
                left["busy"] -= 1
                route.fulfill(status=429, content_type="application/json", body=busy)
            else:
                route.continue_()

        page.route(prints, once_busy)
        open_page(page, f"{server.base}/decks/42?view=text")
        card = page.locator(".deckview .row[data-card='Sol Ring'][data-zone='main']")
        _open_picker(page, card)
        assert any(t.startswith("CMR #472") for t in _tiles(page)), _tiles(page)
        assert page.locator(".printpick .ppstatus.error").count() == 0
        assert any("/scan/api/printing?set=cmr&number=472" in u for u in asked), asked
        assert not any("/scan/api/peek" in u for u in asked), asked
        assert sum("/scan/api/prints?" in u for u in asked) >= 2, asked
        page.keyboard.press("Escape")
        page.wait_for_function("() => !document.querySelector('.printpick.open')")
        page.unroute(prints)
        page.route(prints, lambda r: r.fulfill(status=503, content_type="application/json", body=down))
        reload_page(page)
        _open_menu(page, card)
        page.locator(".ctxmenu [role=menuitem]", has_text="Printings…").click()
        status = page.locator(".printpick .ppstatus.error")
        status.wait_for(timeout=5000)
        assert "Printings could not be loaded. Scryfall can't be reached right now." in status.inner_text()
        page.unroute(prints)
        status.get_by_role("button", name="Try again").click()
        page.locator(".printpick .pptile").first.wait_for(timeout=5000)
        assert any(t.startswith("CMR #472") for t in _tiles(page)), _tiles(page)
        assert errors == []
        browser.close()


def test_the_picker_spins_while_it_looks_and_says_plainly_when_other_lookups_hold_it(
    server: Server,
) -> None:
    from playwright.sync_api import sync_playwright

    _chromium()
    sid = server.sign_in_and_link()
    busy = json.dumps({"ok": False, "error": "busy", "message": "other card lookups are still running"})
    prints = re.compile(r"/scan/api/prints\?")
    with sync_playwright() as p:
        browser, page, errors = _page(p, server, sid, 1280)
        held = {"n": 2}

        def busy_twice(route) -> None:
            if held["n"]:
                held["n"] -= 1
                route.fulfill(status=429, content_type="application/json", body=busy)
            else:
                route.continue_()

        page.route(prints, busy_twice)
        open_page(page, f"{server.base}/decks/42?view=text")
        card = page.locator(".deckview .row[data-card='Sol Ring'][data-zone='main']")
        _open_menu(page, card)
        page.locator(".ctxmenu [role=menuitem]", has_text="Printings…").click()
        status = page.locator(".printpick .ppstatus")
        status.wait_for(timeout=5000)
        assert status.locator(".ui-spin[aria-hidden=true]").count() == 1
        assert "Looking up printings…" in status.inner_text()
        page.locator(".printpick .pptile").first.wait_for(timeout=10000)
        assert status.locator(".ui-spin").count() == 0
        page.keyboard.press("Escape")
        page.wait_for_function("() => !document.querySelector('.printpick.open')")
        page.unroute(prints)
        page.route(prints, lambda r: r.fulfill(status=429, content_type="application/json", body=busy))
        reload_page(page)
        _open_menu(page, card)
        page.locator(".ctxmenu [role=menuitem]", has_text="Printings…").click()
        error = page.locator(".printpick .ppstatus.error")
        error.wait_for(timeout=15000)
        assert error.locator(".ui-spin").count() == 0
        assert (
            "Printings could not be loaded. Your other card lookups are still running. "
            "Try again when you\u2019re ready." in error.inner_text()
        )
        assert errors == []
        browser.close()


@pytest.mark.parametrize("width", [375, 1280])
def test_the_filter_box_says_it_filters_by_set_and_offers_a_card_search(server: Server, width: int) -> None:
    from playwright.sync_api import sync_playwright

    _chromium()
    sid = server.sign_in_and_link()
    with sync_playwright() as p:
        for theme in ("light", "dark"):
            browser, page, errors = _page(p, server, sid, width, theme=theme, touch=width == 375)
            open_page(page, f"{server.base}/decks/42?view=text")
            _open_picker(page, page.locator(".deckview .row[data-card='Sol Ring'][data-zone='main']"))
            box = page.locator("#pp-q")
            assert box.get_attribute("placeholder") == "Filter by set name or code"
            assert box.get_attribute("aria-label") == "Filter these printings by set name or code"
            assert page.locator(".printpick .ppsearch svg.i:not(.chev)").count() == 1
            go = page.locator(".printpick .ppempty a.btn")
            box.fill("zzz")
            expect(page.locator(".ppempty", has_text="No printing matches these filters.")).to_be_visible()
            assert page.locator(".ppempty", has_text="No printing matches these filters.").is_visible()
            assert go.count() == 0
            box.fill("Lightning Bolt")
            expect(go).to_have_text("Search all cards for \u201cLightning Bolt\u201d")
            settled(page)
            assert go.inner_text() == "Search all cards for \u201cLightning Bolt\u201d"
            assert go.get_attribute("href") == "/cards?q=Lightning%20Bolt"
            assert page.evaluate(MEASURE) + page.evaluate(COVERED) == []
            assert page.evaluate(CONTRAST, TEXT + ", .printpick .ppempty p, .printpick .ppempty .btn") == []
            clear = page.locator(".printpick .ppempty button", has_text="Clear filters").bounding_box()
            assert go.bounding_box()["height"] == clear["height"]
            if width == 375:
                assert page.evaluate(SMALL) == []
            go.click()
            page.wait_for_url(re.compile(r"/cards\?q=Lightning"), timeout=5000)
            assert errors == []
            browser.close()


def test_the_card_menu_sets_the_finish_with_undo(server: Server) -> None:
    from playwright.sync_api import sync_playwright

    _chromium()
    sid = server.sign_in_and_link()
    with sync_playwright() as p:
        browser, page, errors = _page(p, server, sid, 1280)
        open_page(page, f"{server.base}/decks/42?view=text")
        card = page.locator(".deckview .row[data-card='Sol Ring'][data-zone='main']")
        side = page.locator(".deckview .row[data-card='Sol Ring'][data-zone='side']")
        _open_menu(page, side)
        assert page.locator(".ctxmenu [role=menuitem]", has_text="Finish").count() == 0
        page.keyboard.press("Escape")
        _open_menu(page, card)
        fin = page.locator(".ctxmenu [role=menuitem]", has_text="Finish")
        assert fin.get_attribute("aria-haspopup") == "true"
        fin.click()
        sub = page.locator(".ctxmenu .finsub[aria-label='Finishes']")
        assert sub.locator("[role=menuitem]").all_inner_texts() == ["Normal", "Foil", "Etched"]
        assert sub.locator("[role=menuitem]", has_text="Normal").is_disabled()
        with page.expect_request(EDIT_URL) as req:
            sub.locator("[role=menuitem]", has_text="Foil").click()
        assert without_rows(json.loads(req.value.post_data)["changes"]) == [
            {"action": "set_finish", "card_name": "Sol Ring", "finish": "foil"}
        ]
        assert page.locator(".ctxmenu").count() == 0
        assert card.get_attribute("data-finish") == "Foil" and card.locator(".finish").inner_text() == "F"
        toast = page.locator(".deck-toast .msg", has_text="Saved")
        toast.wait_for(timeout=8000)
        assert toast.inner_text() == "Saved. Sol Ring is foil now. Snapshot kept under History."
        assert server.sol_ring() == [("cmr", "472", "Foil")]
        with page.expect_request(EDIT_URL) as req2:
            page.locator(".deck-toast button", has_text="Undo").click()
        back = without_rows(json.loads(req2.value.post_data)["changes"])
        assert back[0].pop("was")["finish"] == "foil"
        assert back == [{"action": "set_finish", "card_name": "Sol Ring", "finish": "normal"}]
        page.locator(".deck-toast .msg", has_text="Undone").wait_for(timeout=8000)
        assert card.get_attribute("data-finish") == "Normal" and card.locator(".finish").count() == 0
        assert server.sol_ring() == [("cmr", "472", "Normal")]
        assert not errors, errors
        browser.close()


def test_the_printing_detail_offers_the_finishes_it_is_made_in(server: Server) -> None:
    from playwright.sync_api import sync_playwright

    _chromium()
    sid = server.sign_in_and_link()
    with sync_playwright() as p:
        browser, page, errors = _page(p, server, sid, 1280)
        open_page(page, f"{server.base}/decks/42?view=text")
        card = page.locator(".deckview .row[data-card='Sol Ring'][data-zone='main']")
        _open_picker(page, card)
        page.mouse.move(640, 4)
        pv = page.locator(".pppreview")
        assert pv.locator(".ppfinish").count() == 0 and pv.locator(".ppuse").is_disabled()
        sld = page.locator(".printpick .pptile", has_text="SLD #1075")
        sld.click()
        assert "SLD #1075" in pv.locator(".ppline").inner_text()
        choice = pv.locator(".ppfinish")
        assert choice.locator("label").all_inner_texts() == ["Normal", "Foil", "Etched"]
        assert choice.locator("input:checked").get_attribute("value") == "nonfoil"
        choice.locator("label", has_text="Foil").click()
        with page.expect_request(EDIT_URL) as req:
            pv.locator(".ppuse").click()
        assert without_rows(json.loads(req.value.post_data)["changes"]) == [
            {
                "action": "set_printing",
                "card_name": "Sol Ring",
                "set_code": "sld",
                "collector_number": "1075",
                "finish": "foil",
            }
        ]
        toast = page.locator(".deck-toast .msg", has_text="Saved")
        toast.wait_for(timeout=8000)
        assert toast.inner_text() == "Saved. Sol Ring is now SLD #1075, Foil. Snapshot kept under History."
        assert server.sol_ring() == [("sld", "1075", "Foil")]
        assert card.get_attribute("data-finish") == "Foil"
        page.locator(".deck-toast .close").click()
        _open_picker(page, card)
        page.mouse.move(640, 4)
        page.locator(".printpick .pptile.current", has_text="SLD #1075").click()
        choice = pv.locator(".ppfinish")
        assert choice.locator("input:checked").get_attribute("value") == "foil"
        assert pv.locator(".ppuse").is_disabled()
        choice.locator("label", has_text="Etched").click()
        assert pv.locator(".ppuse").is_enabled()
        with page.expect_request(EDIT_URL) as req2:
            pv.locator(".ppuse").click()
        assert without_rows(json.loads(req2.value.post_data)["changes"]) == [
            {"action": "set_finish", "card_name": "Sol Ring", "finish": "etched"}
        ]
        page.locator(".deck-toast .msg", has_text="Sol Ring is etched now").wait_for(timeout=8000)
        assert server.sol_ring() == [("sld", "1075", "Etched")]
        assert not errors, errors
        browser.close()


AS_OF = "2026-11-03T22:00:00+00:00"
FAR_EAST = "Pacific/Kiritimati"
AS_OF_NOTE = as_of_line(AS_OF)


@pytest.mark.parametrize(("width", "theme"), [(360, "light"), (360, "dark"), (720, "dark"), (1280, "light")])
def test_an_answer_from_the_local_copy_says_how_old_it_is_above_the_list(
    server: Server, width: int, theme: str
) -> None:
    from playwright.sync_api import sync_playwright

    _chromium()
    sid = server.sign_in_and_link()
    prints = re.compile(r"/scan/api/prints\?")

    as_of = {"as_of": AS_OF}

    def from_copy(route) -> None:
        answer = route.fetch()
        data = answer.json()
        data.update({"from_local_copy": True, "as_of_note": AS_OF_NOTE, **as_of})
        route.fulfill(status=answer.status, content_type="application/json", body=json.dumps(data))

    touch = width < 900
    with sync_playwright() as p:
        browser, page, errors = _page(
            p, server, sid, width, theme=theme, touch=touch, height=800 if touch else 900, tz=FAR_EAST
        )
        page.route(prints, from_copy)
        open_page(page, f"{server.base}/decks/42?view=text")
        card = page.locator(".deckview .row[data-card='Sol Ring'][data-zone='main']")
        _open_picker(page, card)
        note = page.locator(".printpick .ppasof")
        note.wait_for(state="visible", timeout=3000)
        day = page.evaluate(
            "iso => window.MtgText.day(new Date(iso).toISOString().slice(0, 10)).replace(/\\u00a0/g, ' ')",
            AS_OF,
        )
        local = page.evaluate(
            "iso => new Intl.DateTimeFormat('en-US', {month: 'short', day: 'numeric'}).format(new Date(iso))",
            AS_OF,
        )
        assert local != day and local not in note.inner_text(), (local, day, note.inner_text())
        assert day in note.inner_text().replace("\xa0", " ") and "3 Nov" not in note.inner_text(), (
            day,
            note.inner_text(),
        )
        assert AS_OF_NOTE == "As of 3 Nov 2026 \u00b7 Scryfall can't be reached right now"
        said = f"As of {day} \u00b7 Scryfall can't be reached right now"
        assert note.inner_text().strip().replace("\xa0", " ") == said.replace("\xa0", " ")
        assert note.get_attribute("role") == "status" and "notice" in (note.get_attribute("class") or "")
        lines = note.evaluate(
            "e => { const r = document.createRange(); r.selectNodeContents(e);"
            " return r.getClientRects().length; }"
        )
        assert 1 <= lines <= 2, (width, lines, note.inner_text())
        box, grid, n = (
            page.locator(".printpick .ppbox").bounding_box(),
            page.locator(".printpick .ppgrid").bounding_box(),
            note.bounding_box(),
        )
        assert n["y"] + n["height"] <= grid["y"] + 1, (n, grid)
        assert n["x"] >= box["x"] - 1 and n["x"] + n["width"] <= box["x"] + box["width"] + 1, (n, box)
        assert note.evaluate("e => e.scrollWidth <= e.clientWidth + 1")
        assert page.evaluate(CONTRAST, ".printpick .ppasof") == []
        assert page.evaluate(MEASURE) == []
        assert any(t.startswith("CMR #472") for t in _tiles(page)), _tiles(page)
        page.keyboard.press("Escape")
        page.wait_for_function("() => !document.querySelector('.printpick.open')")
        as_of["as_of"] = "soon"
        reload_page(page)
        _open_picker(page, card)
        note.wait_for(state="visible", timeout=3000)
        assert note.inner_text().strip().replace("\xa0", " ") == AS_OF_NOTE
        page.keyboard.press("Escape")
        page.wait_for_function("() => !document.querySelector('.printpick.open')")
        page.unroute(prints)
        reload_page(page)
        _open_picker(page, card)
        assert page.locator(".printpick .ppasof:visible").count() == 0
        assert not errors, errors
        browser.close()


@pytest.mark.parametrize(("width", "zoom"), [(360, 100), (360, 200), (1280, 100)])
def test_no_button_of_printings_stands_alone_beside_an_empty_half(
    server: Server, width: int, zoom: int
) -> None:
    from playwright.sync_api import sync_playwright

    _chromium()
    sid = server.sign_in_and_link()
    with sync_playwright() as p:
        browser, page, _errors = _page(p, server, sid, width, touch=width == 360)
        open_page(page, f"{server.base}/decks/42?view=text")
        if zoom != 100:
            styled(page, f"html{{font-size:{zoom}%}}")
        _open_picker(page, page.locator(".deckview .row[data-card='Sol Ring'][data-zone='main']"))
        quiet(page)
        box, status, switch, filters = page.evaluate(
            """() => ['.ppbox', '.ppstatus', '.sizeseg', '.ppfiltbtn'].map(q => {
              const r = document.querySelector('.printpick ' + q).getBoundingClientRect();
              return {left: r.left, right: r.right, mid: (r.top + r.bottom) / 2}; })"""
        )
        if zoom == 100:
            assert abs(status["mid"] - switch["mid"]) <= 2 and switch["left"] > status["left"], (
                status,
                switch,
            )
        else:
            left, right = switch["left"] - box["left"], box["right"] - switch["right"]
            assert abs(left - right) <= 2, (left, right)
        if width < 600:
            assert box["right"] - filters["right"] <= 26, (box, filters)
        browser.close()
