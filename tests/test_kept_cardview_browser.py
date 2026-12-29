from __future__ import annotations

import json
import re
from collections.abc import Iterator
from urllib.parse import parse_qs, urlsplit

import pytest

from .test_scan_browser import _chromium_path
from .test_social_browser import Server
from .waits import expect, frame, open_page, poll, settled, styled

pytest.importorskip("playwright")

PICTURE = (
    "<svg xmlns='http://www.w3.org/2000/svg' width='488' height='680'><rect width='488' height='680'/></svg>"
)
SID = "0f0f0f0f-1111-4222-8333-444444444444"


@pytest.fixture(scope="module")
def site(tmp_path_factory) -> Iterator[tuple[Server, str]]:
    s = Server(tmp_path_factory.mktemp("kept_va02"))
    s.app.state.gateway.scan.names.set_names(["Sol Ring"])
    s.start()
    try:
        yield s, s.sign_in_and_link()
    finally:
        s.stop()


@pytest.fixture(scope="module")
def browser() -> Iterator:
    from playwright.sync_api import sync_playwright

    exe = _chromium_path()
    if exe == "missing":
        pytest.skip("no Chromium available for Playwright")
    with sync_playwright() as p:
        b = p.chromium.launch(executable_path=exe, args=["--no-sandbox"])
        try:
            yield b
        finally:
            b.close()


def _page(browser, site, width: int = 1280, height: int = 800):
    server, sid = site
    ctx = browser.new_context(viewport={"width": width, "height": height})
    ctx.add_cookies([{"name": "mtg_session", "value": sid, "url": server.base}])
    ctx.route(
        re.compile(r"https://cards\.scryfall\.io/.*"),
        lambda r: (
            r.fulfill(status=404)
            if "gone" in r.request.url
            else r.fulfill(status=200, content_type="image/svg+xml", body=PICTURE)
        ),
    )
    ctx.route(re.compile(r".*/cards/api/text.*"), lambda r: r.fulfill(json={"ok": True, "card": None}))
    page = ctx.new_page()
    open_page(page, f"{server.base}/decks/42")
    return ctx, page


@pytest.fixture(scope="module")
def shared(browser, site) -> Iterator:
    ctx, page = _page(browser, site)
    try:
        yield page
    finally:
        ctx.close()


def _show(page, card: dict) -> None:
    page.evaluate("(c) => { window.MtgCardView.close(); window.MtgCardView.open(c, []); }", card)
    page.wait_for_selector(".cardview.open")
    settled(page)


@pytest.mark.parametrize(
    "name,asked",
    [("Fire // Ice", "Fire"), ("Sol Ring", "Sol+Ring")],
    ids=["a-split-card-is-asked-for-by-its-front-face", "a-plain-card-by-its-name"],
)
def test_the_edhrec_link_names_the_front_face_as_scryfalls_links_do(shared, name: str, asked: str) -> None:
    _show(shared, {"name": name, "links": {}})
    href = shared.locator(".cardview a", has_text="EDHREC").get_attribute("href")
    assert href == f"https://edhrec.com/route/?cc={asked}"


def test_an_answer_taller_than_the_view_keeps_the_button_that_asked_in_sight(shared) -> None:
    rows = [{"date": "2024-01-01", "text": "A long ruling about this card. " * 8}] * 40
    pattern = re.compile(r".*/cards/api/rulings.*")
    shared.route(pattern, lambda r: r.fulfill(json={"ok": True, "rulings": rows}))
    try:
        _show(shared, {"name": "Tall Answer", "links": {}, "text": "Rules."})
        button = shared.locator(".cardview .cv-disc", has_text="Rulings")
        button.click()
        shared.locator(".cardview .rulings li").first.wait_for()
        settled(shared)
        frame(shared)
        expect(button).to_be_in_viewport(ratio=0.9)
        expect(shared.locator(".cardview .rulings li").last).not_to_be_in_viewport()
    finally:
        shared.unroute(pattern)


def test_a_broken_picture_is_replaced_by_one_tile_with_the_name_and_the_type(shared) -> None:
    _show(
        shared,
        {"name": "Lost Art", "type": "Artifact", "img": "https://cards.scryfall.io/gone.png", "links": {}},
    )
    tiles = shared.locator(".cardview .pane .img-fallback")
    expect(tiles.locator(".ty")).to_have_text("Artifact")
    expect(tiles).to_have_count(1)


def test_turning_the_card_over_gives_the_other_face_its_chance_after_a_failed_one(shared) -> None:
    _show(
        shared,
        {
            "name": "Half Lost",
            "img": "https://cards.scryfall.io/gone-front.png",
            "back_img": "https://cards.scryfall.io/back.png",
            "links": {},
        },
    )
    tile = shared.locator(".cardview .pane .img-fallback")
    expect(tile).to_have_count(1)
    shared.locator(".cardview button.flip").click()
    shared.wait_for_function("() => document.querySelector('.cardview .pane img').naturalWidth > 0")
    expect(tile).to_have_count(0)
    expect(shared.locator(".cardview .pane img")).to_be_visible()


def test_a_hyphenated_card_name_never_breaks_at_its_hyphen(shared) -> None:
    _show(shared, {"name": "Wandering-Archmage", "links": {}})
    lines = shared.evaluate(
        """() => {
          const h = document.getElementById('cardview-title');
          const tops = () => {
            const r = document.createRange();
            r.selectNodeContents(h);
            return new Set([...r.getClientRects()].filter(x => x.width > 1).map(x => Math.round(x.top))).size;
          };
          h.style.flex = 'none';
          h.style.overflowWrap = 'normal';
          const full = h.textContent;
          h.style.width = 'max-content';
          const wide = h.getBoundingClientRect().width;
          h.style.width = (wide * 0.8) + 'px';
          return [full.length, tops()];
        }"""
    )
    assert lines[1] == 1, lines


def test_printing_is_a_button_only_where_something_can_open_the_printings(shared) -> None:
    shared.evaluate(
        "() => window.MtgCardView.open({name: 'Home Brew', set: 'ABC 12', custom: true, links: {}}, [])"
    )
    box = shared.locator(".cardview.open .info")
    expect(box.locator("dt", has_text="Printing")).to_have_count(1)
    expect(box.locator("button.printrow")).to_have_count(0)
    shared.evaluate(
        "() => { window.MtgCardView.close(); window.MtgCardView.open("
        "{name: 'Real Card', set: 'ABC 12', onPrintings: () => {}, links: {}}, []); }"
    )
    expect(box.locator("button.printrow")).to_have_count(1)


def test_at_large_text_the_printing_wraps_under_its_label_and_the_chevron_stays_at_the_end(
    browser, site
) -> None:
    ctx, page = _page(browser, site, width=360, height=780)
    try:
        styled(page, "html{font-size:200% !important}")
        page.evaluate(
            "() => window.MtgCardView.open({name: 'Long Printing', set: 'ABCDEF 1234', rarity: 'mythic',"
            " finish: 'etched', price: '1234.50', onPrintings: () => {}, links: {}}, [])"
        )
        row = page.locator(".cardview.open button.printrow")
        row.wait_for()
        settled(page)
        got = row.evaluate(
            """row => {
              const at = s => row.querySelector(s).getBoundingClientRect();
              const s = getComputedStyle(row), box = row.getBoundingClientRect();
              const inner = box.right - parseFloat(s.paddingRight) - parseFloat(s.borderRightWidth);
              const chev = at('.chev'), label = at('.lbl'), value = at('.val');
              return {gap: inner - chev.right, under: value.top - label.bottom, left: value.left - label.left,
                      off: (chev.top + chev.bottom) / 2 - (box.top + box.bottom) / 2};
            }"""
        )
        assert got["under"] >= -2 and abs(got["left"]) <= 2, got
        assert abs(got["gap"]) <= 2 and abs(got["off"]) <= 6, got
    finally:
        ctx.close()


def test_the_printings_sheet_opens_only_after_the_viewers_history_step_has_gone(browser, site) -> None:
    ctx, page = _page(browser, site, width=390)
    try:
        page.evaluate(
            "() => { window.__opened = null; window.MtgCardView.open("
            "{name: 'Sheet Card', set: 'ABC 12', links: {}, onPrintings: () => {"
            " window.__opened = {pending: window.MtgLayers.backPending(),"
            " layer: !!(history.state && history.state.mtglayer)}; }}, []); }"
        )
        assert page.evaluate("() => history.state.mtglayer") == 1
        page.locator(".cardview.open button.printrow").click()
        page.wait_for_function("() => window.__opened !== null")
        assert page.evaluate("() => window.__opened") == {"pending": False, "layer": False}
    finally:
        ctx.close()


FACES = [{"name": "Day", "text": "a"}, {"name": "Night", "text": "b"}]


@pytest.mark.parametrize(
    "card,reads",
    [
        ({"name": "Passed Links", "links": {}, "text": "a"}, 0),
        ({"name": "Passed Both // Faces", "links": {}, "faces": FACES, "back_img": "/b.png"}, 0),
        ({"name": "No Links"}, 1),
        ({"name": "No Back // Face", "links": {}, "faces": FACES}, 1),
    ],
    ids=["links-passed", "links-and-back-passed", "links-missing", "back-face-missing"],
)
def test_the_viewer_reads_the_card_only_for_what_the_page_did_not_pass(
    shared, card: dict, reads: int
) -> None:
    seen: list[str] = []

    def note(request) -> None:
        if "/cards/api/text" in request.url:
            seen.append(request.url)

    shared.on("request", note)
    try:
        _show(shared, card)
        shared.evaluate("() => fetch('/healthz').then(r => r.text())")
        assert len(seen) == reads, seen
    finally:
        shared.remove_listener("request", note)


@pytest.mark.parametrize(
    "passed,finish,asked",
    [
        ({"img": f"https://cards.scryfall.io/normal/front/0/f/{SID}.jpg"}, "", "nonfoil"),
        ({"sid": SID}, "Foil", "foil"),
    ],
    ids=["the-id-is-read-from-the-picture-address", "the-printing-on-show-and-its-finish"],
)
def test_price_history_asks_for_the_printing_on_show(shared, passed: dict, finish: str, asked: str) -> None:
    pattern = re.compile(r".*/watchlist/api/card\?.*")
    urls: list[str] = []

    def answer(route) -> None:
        urls.append(route.request.url)
        route.fulfill(json={"ok": True, "watches": [], "owned": None})

    shared.route(pattern, answer)
    try:
        _show(shared, {"name": "Priced Card", "links": {}, "finish": finish, **passed})
        shared.locator(".cardview .cv-disc", has_text="Price history").click()
        expect(shared.locator(".cardview .prices")).to_contain_text("watchlist")
        query = parse_qs(urlsplit(urls[0]).query)
        assert query["sid"] == [SID] and query["finish"] == [asked], query
    finally:
        shared.unroute(pattern)


def test_a_card_with_no_marks_shows_no_marks_block(shared) -> None:
    block = shared.locator(".cardview.open [aria-label='Marks on this card']")
    _show(shared, {"name": "Marked", "owned": True, "links": {}})
    expect(block).to_have_count(1)
    _show(shared, {"name": "Unmarked", "links": {}})
    expect(shared.locator(".cardview.open .info")).to_have_count(1)
    expect(block).to_have_count(0)


def test_watching_after_a_sign_out_offers_to_sign_in_again(shared) -> None:
    card = re.compile(r".*/watchlist/api/card\?.*")
    watch = re.compile(r".*/watchlist/api/watch$")
    shared.route(card, lambda r: r.fulfill(json={"ok": True, "watches": []}))
    shared.route(
        watch,
        lambda r: r.fulfill(status=401, content_type="application/json", body=json.dumps({"ok": False})),
    )
    try:
        _show(shared, {"name": "Watch Me", "links": {}})
        shared.locator(".cardview .cv-disc", has_text="Price history").click()
        shared.locator(".cardview .prices button", has_text="Watch this card").click()
        notice = shared.locator(".cardview .prices .notice.error")
        notice.wait_for()
        poll(shared, lambda: notice.locator("a, button").count() == 1)
        assert "sign" in notice.locator("a, button").inner_text().lower()
    finally:
        shared.unroute(card)
        shared.unroute(watch)
