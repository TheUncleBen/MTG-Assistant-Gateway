from __future__ import annotations

import shutil
import subprocess
from collections.abc import Iterator
from contextlib import contextmanager

import pytest

from mtg_gateway.scan import art

from .test_scan_art import ROOT, SCAN_ART_JS
from .test_scan_browser import Server, _chromium_path
from .waits import frame, open_page, poll, reload_page

pytest.importorskip("playwright")


@pytest.fixture(scope="module")
def gateway(tmp_path_factory: pytest.TempPathFactory) -> Iterator[Server]:
    s = Server(tmp_path_factory.mktemp("kept-v00"))
    s.start()
    try:
        yield s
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
        yield b
        b.close()


@contextmanager
def scan_page(browser, gateway: Server, sub: str = "user-1", init: str = "") -> Iterator:
    ctx = browser.new_context(viewport={"width": 412, "height": 915}, is_mobile=True, has_touch=True)
    try:
        ctx.add_cookies([{"name": "mtg_session", "value": gateway.sign_in(sub), "url": gateway.base}])
        if init:
            ctx.add_init_script(init)
        page = ctx.new_page()
        errors: list[str] = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        open_page(page, f"{gateway.base}/scan", idle=False)
        yield page
        assert not errors, errors
    finally:
        ctx.close()


@pytest.fixture(scope="module")
def geometry(browser, gateway: Server) -> Iterator:
    with scan_page(browser, gateway) as page:
        page.evaluate(DRAW)
        yield page


DRAW = """() => {
  window.__sheet = (w, h, table) => {
    const c = document.createElement('canvas'); c.width = w; c.height = h;
    const x = c.getContext('2d'); x.fillStyle = table; x.fillRect(0, 0, w, h);
    return [c, x];
  };
  window.__box = (x, color, r) => { x.fillStyle = color; x.fillRect(r.x, r.y, r.w, r.h); };
}"""


def test_the_flat_card_keeps_strokes_as_fine_as_the_small_info_lines(geometry) -> None:
    stripes, kept = geometry.evaluate(
        """() => {
          const [c, x] = __sheet(1400, 1900, '#e6e6e6');
          const card = {x: 196, y: 246, w: 1008, h: 1408};
          __box(x, '#202020', card);
          const n = 60, period = 3.2, left = 60, top = 1340;
          for (let i = 0; i < n; i++)
            __box(x, '#f0f0f0', {x: card.x + left + i * period, y: card.y + top - 20, w: period / 2, h: 40});
          const out = ScanGeometry.flattenCard(c, card);
          const k = out.canvas.width / card.w;
          const row = out.canvas.getContext('2d').getImageData(
            Math.round((left - 6) * k), Math.round(top * k), Math.round((n * period + 12) * k), 1).data;
          let lit = false, seen = 0;
          for (let i = 0; i < row.length; i += 4) {
            if (!lit && row[i] > 150) { lit = true; seen++; } else if (lit && row[i] < 110) lit = false;
          }
          return [n, seen];
        }"""
    )
    assert kept >= stripes * 0.9, (stripes, kept)


def test_a_ragged_outline_is_never_taken_for_a_cards_straight_edge(geometry) -> None:
    straight, ragged = geometry.evaluate(
        """() => {
          const card = {x: 100, y: 120, w: 280, h: 391};
          const find = (jag) => {
            const [c, x] = __sheet(480, 640, '#d0d0d0');
            __box(x, '#202020', card);
            let seed = 7;
            for (let col = card.x; col < card.x + card.w; col += 5) {
              seed = (seed * 75 + 74) % 65537;
              const off = jag ? (seed % 25) - 12 : 0;
              __box(x, off < 0 ? '#202020' : '#d0d0d0',
                {x: col, y: card.y + Math.min(0, off), w: 5, h: Math.abs(off)});
            }
            return ScanGeometry.flattenCard(c, card) !== null;
          };
          return [find(false), find(true)];
        }"""
    )
    assert straight
    assert not ragged


def test_the_cards_edge_wins_over_a_stronger_frame_printed_inside_it(geometry) -> None:
    corners = geometry.evaluate(
        """() => {
          const [c, x] = __sheet(480, 640, '#c8c8c8');
          const card = {x: 100, y: 120, w: 280, h: 391};
          __box(x, '#8c8c8c', card);
          __box(x, '#000000', {x: card.x + 20, y: card.y + 20, w: card.w - 40, h: card.h - 40});
          return ScanGeometry.flattenCard(c, card).corners;
        }"""
    )
    want = [(100, 120), (380, 120), (380, 511), (100, 511)]
    for got, (x, y) in zip(corners, want, strict=True):
        assert abs(got["x"] - x) <= 5 and abs(got["y"] - y) <= 5, corners


def test_boxes_nearly_square_inside_an_upright_card_never_pass_as_a_card_on_its_side(geometry) -> None:
    lying, nearly_square = geometry.evaluate(
        """() => {
          const find = (h) => {
            const [c, x] = __sheet(480, 640, '#d0d0d0');
            const box = {x: 90, y: 180, w: 300, h};
            __box(x, '#202020', box);
            const out = ScanGeometry.flattenCard(c, box);
            return out && out.sideways;
          };
          return [find(215), find(267)];
        }"""
    )
    assert lying is True
    assert nearly_square is None


def test_finding_a_card_in_a_large_photo_never_copies_the_photo_whole(geometry) -> None:
    found, largest, photo = geometry.evaluate(
        """() => {
          const [c, x] = __sheet(3000, 4000, '#d0d0d0');
          const card = {x: 1000, y: 1400, w: 630, h: 880};
          __box(x, '#202020', card);
          const read = CanvasRenderingContext2D.prototype.getImageData;
          let largest = 0;
          CanvasRenderingContext2D.prototype.getImageData = function (a, b, w, h) {
            largest = Math.max(largest, w * h); return read.call(this, a, b, w, h);
          };
          try {
            const out = ScanGeometry.flattenCard(c, card);
            return [out !== null, largest, c.width * c.height];
          } finally { CanvasRenderingContext2D.prototype.getImageData = read; }
        }"""
    )
    assert found
    assert 0 < largest < photo / 8


def test_continuous_scanning_makes_no_new_working_buffers_from_frame_to_frame(geometry) -> None:
    made = geometry.evaluate(
        """() => {
          const [c, x] = __sheet(960, 1280, '#d0d0d0');
          const card = {x: 200, y: 240, w: 560, h: 782};
          __box(x, '#202020', card);
          ScanGeometry.flattenCard(c, card);
          const create = document.createElement;
          const spare = (frames) => {
            const canvases = [], returned = [];
            document.createElement = function (tag) {
              const el = create.apply(document, arguments);
              if (tag === 'canvas') canvases.push(el);
              return el;
            };
            try {
              for (let i = 0; i < frames; i++) returned.push(ScanGeometry.flattenCard(c, card).canvas);
            } finally { document.createElement = create; }
            return canvases.filter((e) => !returned.includes(e)).length;
          };
          return [spare(2), spare(12)];
        }"""
    )
    assert made[0] == made[1], made


def test_the_warp_never_samples_far_more_than_the_flat_card_can_show(geometry) -> None:
    sampled, flat = geometry.evaluate(
        """() => {
          const [c] = __sheet(4000, 6000, '#777777');
          const quad = [{x: 0, y: 0}, {x: 4000, y: 0}, {x: 4000, y: 6000}, {x: 0, y: 6000}];
          const H = ScanGeometry.homography(quad, ScanGeometry.CARD_W, ScanGeometry.CARD_H);
          const out = ScanGeometry.warp(c, 4000, 6000, H, ScanGeometry.CARD_W, ScanGeometry.CARD_H,
            {x: 0, y: 0, w: 4000, h: 6000});
          return [out.sampled, {w: out.canvas.width, h: out.canvas.height}];
        }"""
    )
    assert flat["h"] <= max(sampled.values()) <= 2 * flat["h"], (sampled, flat)


def _low_contrast():
    import random

    from PIL import Image

    rnd = random.Random(5)
    small = Image.new("L", (75, 105))
    small.putdata([rnd.randrange(8) for _ in range(75 * 105)])
    grey = small.resize((300, 420), Image.Resampling.NEAREST)
    return Image.merge("RGB", [grey] * 3)


def _colour_noise():
    import random

    from PIL import Image

    rnd = random.Random(11)
    small = Image.new("RGB", (34, 42))
    small.putdata([tuple(rnd.randrange(256) for _ in range(3)) for _ in range(34 * 42)])
    return small.resize((300, 420), Image.Resampling.NEAREST)


@pytest.mark.skipif(shutil.which("node") is None, reason="node is needed to run scan-art.js")
@pytest.mark.parametrize(
    "picture",
    [_low_contrast, _colour_noise],
    ids=["rounded-after-each-pass-like-pillow", "greys-weighted-like-pillow"],
)
def test_the_browsers_hash_differs_from_the_gateways_by_less_than_a_match_margin(picture) -> None:
    im = picture()
    out = subprocess.run(
        ["node", str(ROOT / "tests" / "scan_art_harness.js"), str(SCAN_ART_JS), "300", "420"],
        input=im.convert("RGBA").tobytes(),
        capture_output=True,
        check=True,
    )
    js = art.decode_hash(out.stdout.decode())
    assert js is not None
    assert art.hamming(js, art.art_hash(im)) < art.ArtSettings().min_margin


def _sol_ring(**extra: object) -> dict:
    return {
        "name": "Sol Ring",
        "scryfall_id": "sol-ring-kept",
        "oracle_id": "o-kept",
        "set": "cmr",
        "collector_number": "472",
        **extra,
    }


def test_one_accounts_lists_are_not_shown_to_the_next_and_are_kept_for_the_first(
    browser, gateway: Server
) -> None:
    ctx = browser.new_context()
    count = "() => document.querySelector('#list-badge').textContent"

    def signed_in(page, sub: str) -> None:
        ctx.add_cookies([{"name": "mtg_session", "value": gateway.sign_in(sub), "url": gateway.base}])
        open_page(page, f"{gateway.base}/scan", idle=False)

    try:
        first, second = ctx.new_page(), ctx.new_page()
        for page, copies in ((first, 3), (second, 2)):
            signed_in(page, "user-1")
            page.evaluate(
                "([c, n]) => window.__scan.addItem({card: c, status: 'exact'}, n)", [_sol_ring(), copies]
            )
        second.close()
        signed_in(first, "user-2")
        assert first.evaluate(count) == "0"
        assert first.locator("#other-lists").count() == 0
        assert "Sol Ring" not in first.locator("body").inner_text()
        first.evaluate("(c) => window.__scan.addItem({card: c, status: 'exact'}, 7)", _sol_ring())
        reload_page(first, idle=False)
        assert first.evaluate(count) == "7"
        signed_in(first, "user-1")
        other = first.locator("#other-lists")
        other.wait_for()
        shown = first.evaluate(count)
        assert "7 cards" not in other.inner_text()
        other.get_by_role("button", name="Open it").click()
        first.wait_for_function(
            "(was) => document.querySelector('#list-badge').textContent !== was", arg=shown
        )
        assert {shown, first.evaluate(count)} == {"2", "3"}
    finally:
        ctx.close()


def test_a_list_an_older_version_kept_survives_another_members_visit(browser, gateway: Server) -> None:
    ctx = browser.new_context()

    def signed_in(page, sub: str) -> None:
        ctx.add_cookies([{"name": "mtg_session", "value": gateway.sign_in(sub), "url": gateway.base}])
        open_page(page, f"{gateway.base}/scan", idle=False)

    try:
        page = ctx.new_page()
        signed_in(page, "user-1")
        page.evaluate("(c) => window.__scan.addItem({card: c, status: 'exact'}, 3)", _sol_ring())
        page.evaluate(
            """() => {
              const key = Object.keys(localStorage).find((k) => k.startsWith('mtg-scan-list-v1:'));
              localStorage.setItem('mtg-scan-draft-v1:' + key.split(':')[1], localStorage.getItem(key));
              for (const k of Object.keys(localStorage)) {
                if (k.startsWith('mtg-scan-list-')) localStorage.removeItem(k);
              }
              sessionStorage.clear();
            }"""
        )
        signed_in(page, "user-2")
        assert page.locator("#list-badge").text_content() == "0"
        page.evaluate("() => sessionStorage.clear()")
        signed_in(page, "user-1")
        page.wait_for_function("() => document.querySelector('#list-badge').textContent === '3'")
    finally:
        ctx.close()


def test_a_gateway_whose_picture_index_is_not_ready_still_reads_cards_by_their_text(
    browser, gateway: Server
) -> None:
    assert not gateway.app.state.gateway.scan.pictures_ready()
    with scan_page(browser, gateway) as page:
        assert page.locator("#shutter").count() == 1
        assert page.locator("#scan-guide .title").is_visible()


def test_a_lookup_with_no_connection_says_so_in_plain_words(browser, gateway: Server) -> None:
    with scan_page(browser, gateway) as page:
        page.route("**/scan/api/sessions", lambda route: route.abort("connectionfailed"))
        page.get_by_role("tab", name="Sessions").click()
        said = page.locator("#panel .notice.error")
        said.wait_for()
        assert "no connection to the gateway" in said.inner_text()
        assert "fetch" not in said.inner_text().lower()


def test_the_page_sends_its_second_card_lookup_only_after_the_first_is_answered(
    browser, gateway: Server
) -> None:
    with scan_page(browser, gateway) as page:
        order: list[str] = []
        held: list = []

        def lookup(route) -> None:
            order.append("sent")
            held.append(route)

        def marker(route) -> None:
            order.append("marker")
            route.fulfill(json={"ok": True})

        def answer() -> None:
            order.append("answered")
            held.pop(0).fulfill(json={"ok": True, "cards": []})

        page.route("**/scan/api/resolve", lookup)
        page.route("**/scan/api/marker", marker)
        page.evaluate(
            """() => {
              const go = () => window.__scan.api('/scan/api/resolve', 'POST', {cards: [{name: 'x'}]});
              go(); go();
              setTimeout(() => window.__scan.api('/scan/api/marker', 'GET'), 0);
            }"""
        )
        poll(page, lambda: "marker" in order)
        answer()
        poll(page, lambda: order.count("sent") == 2)
        answer()
        assert [o for o in order if o != "marker"] == ["sent", "answered", "sent", "answered"]


@pytest.mark.parametrize(
    "init",
    [
        "Storage.prototype.getItem = () => { throw new DOMException('denied', 'SecurityError'); };",
        "localStorage.setItem('mtg-scan-area', '{broken');"
        " localStorage.setItem('mtg-scan-saturation', 'much');",
    ],
    ids=["storage-refused", "storage-damaged"],
)
def test_the_page_still_opens_with_its_defaults_when_storage_cannot_be_read(
    browser, gateway: Server, init: str
) -> None:
    with scan_page(browser, gateway, init=init) as page:
        assert page.get_by_role("tab", name="Camera").is_visible()
        assert page.evaluate("() => window.__scan.state.area.w") == 0.4


def test_undo_finds_the_line_when_one_copy_had_no_word_on_foil(browser, gateway: Server) -> None:
    with scan_page(browser, gateway, sub="user-foil") as page:
        quantities = page.evaluate(
            """(card) => {
              const s = window.__scan, count = () => s.state.items.map((it) => it.quantity);
              s.addItem({card, status: 'exact'}, 1);
              s.addPicture({card, status: 'picture', foil: false}, false);
              const added = count();
              s.undoAdded();
              return [added, count()];
            }""",
            _sol_ring(),
        )
        assert quantities == [[2], [1]]


def test_only_a_tap_puts_the_cursor_in_the_name_field(browser, gateway: Server) -> None:
    with scan_page(browser, gateway) as page:
        focused = "() => document.activeElement && document.activeElement.id"
        page.evaluate("() => window.__scan.showTab('type')")
        frame(page)
        assert page.locator("#type-input").is_visible()
        assert page.evaluate(focused) != "type-input"
        page.get_by_role("tab", name="Camera").click()
        page.get_by_role("tab", name="Type").click()
        assert page.evaluate(focused) == "type-input"


def test_the_set_code_is_stored_in_lower_case_and_shown_in_upper_case(browser, gateway: Server) -> None:
    with scan_page(browser, gateway, sub="user-set") as page:
        field = page.locator("#set-lock")
        field.fill("Cmr")
        field.press("Enter")
        assert page.evaluate("() => window.__scan.getSetLock()") == "cmr"
        reload_page(page, idle=False)
        assert field.input_value() == "CMR"
