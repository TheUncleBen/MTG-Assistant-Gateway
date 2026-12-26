from __future__ import annotations

import base64
import io
from collections.abc import Iterator
from typing import Any

import pytest

from .kept_browser import borrowed, one_browser  # noqa: F401
from .test_scan_browser import Server
from .test_scan_pictures_browser import SOL_C21, SOL_FRC, _chromium, _page, answer

pytest.importorskip("playwright")

ITEMS = "() => window.__scan.state.items.length"
ONE_ITEM = "() => window.__scan.state.items.length === 1"


@pytest.fixture(scope="module")
def server(tmp_path_factory: pytest.TempPathFactory) -> Iterator[Server]:
    srv = Server(tmp_path_factory.mktemp("kept-v01b"))
    srv.start()
    try:
        yield srv
    finally:
        srv.stop()


@pytest.fixture
def scanner(server: Server) -> Iterator[Any]:

    exe = _chromium()
    with borrowed() as p:
        browsers: list[Any] = []

        def go(**options: Any) -> Any:
            options.setdefault("answers", [answer(SOL_C21)])
            browser, page, _, _ = _page(p, exe, server, **options)
            browsers.append(browser)
            page.wait_for_function("() => (document.querySelector('#camera video') || {}).videoWidth > 0")
            return page

        yield go
        for browser in browsers:
            browser.close()


def box(page: Any, selector: str) -> dict:
    return page.locator(selector).bounding_box()


def test_the_added_card_bar_is_under_the_camera_so_nothing_covers_the_card(scanner: Any) -> None:
    page = scanner()
    page.wait_for_function(ONE_ITEM, timeout=15000)
    cam, bar = box(page, "#camera"), box(page, "#added-bar")
    assert bar["y"] >= cam["y"] + cam["height"] - 1
    after = page.evaluate("() => document.querySelector('#result').getBoundingClientRect().top")
    assert bar["y"] + bar["height"] <= after + 1


CAMERA_PLACE = """() => {
  const cam = document.querySelector('#camera').getBoundingClientRect();
  const tabs = document.querySelector('#scan-app .tabs');
  const sticky = getComputedStyle(tabs).position === 'sticky';
  const over = sticky ? tabs.getBoundingClientRect().bottom
    : document.querySelector('.topbar').getBoundingClientRect().bottom;
  const tabbar = document.querySelector('.tabbar').getBoundingClientRect();
  const floor = tabbar.height && tabbar.top > innerHeight / 2 ? tabbar.top : innerHeight;
  return {top: cam.top, bottom: cam.bottom, over, floor};
}"""


def test_the_camera_comes_back_into_view_when_it_was_left_above_the_top(scanner: Any) -> None:
    page = scanner(init="window.__noCard = true;")
    page.evaluate(
        """() => { document.body.style.minHeight = '3000px';
  window.scrollTo(0, window.scrollY + document.querySelector('#camera').getBoundingClientRect().top + 20);
  window.dispatchEvent(new Event('resize')); }"""
    )
    place = page.evaluate(CAMERA_PLACE)
    assert place["top"] >= place["over"] - 1, place


def test_the_page_scrolls_to_the_camera_when_what_is_above_it_leaves_it_no_room(scanner: Any) -> None:
    page = scanner(init="window.__noCard = true;")
    page.evaluate(
        """() => { window.scrollTo(0, 0);
  const tall = document.createElement('div'); tall.style.height = (innerHeight * 0.6) + 'px';
  const cam = document.querySelector('#camera'); cam.closest('.cam-panel').before(tall);
  window.dispatchEvent(new Event('resize')); }"""
    )
    place = page.evaluate(CAMERA_PLACE)
    assert place["bottom"] <= place["floor"] + 1, place
    assert place["top"] >= place["over"] - 1, place


def posted(page: Any) -> Any:
    from PIL import Image

    data = page.evaluate(
        """async () => {
  const video = document.querySelector('#camera video');
  const real = window.fetch; let body = null;
  window.fetch = (url, options) => { if (String(url).includes('identify')) body = options.body;
    return real(url, options); };
  await window.__scan.watchFrame(video, true);
  window.fetch = real;
  return await new Promise((done) => { const r = new FileReader();
    r.onload = () => done(r.result.split(',')[1]); r.readAsDataURL(body); });
}"""
    )
    return Image.open(io.BytesIO(base64.b64decode(data))).convert("RGB")


NO_OUTLINE = "window.__scanNoFlatten = true;"


def test_the_picture_sent_is_what_the_scan_area_shows_of_the_covering_video(scanner: Any) -> None:
    page = scanner(init=NO_OUTLINE)
    page.evaluate(
        """() => {
  const cam = document.querySelector('#camera'), video = cam.querySelector('video');
  if (getComputedStyle(video).objectFit !== 'cover') throw new Error('video does not cover');
  const vw = video.videoWidth, vh = video.videoHeight;
  const scale = Math.max(cam.clientWidth / vw, cam.clientHeight / vh);
  const g = cam.querySelector('.guide').getBoundingClientRect(), c = cam.getBoundingClientRect();
  const x = (g.left - c.left - (cam.clientWidth - vw * scale) / 2) / scale;
  const y = (g.top - c.top - (cam.clientHeight - vh * scale) / 2) / scale;
  const frame = document.createElement('canvas'); frame.width = vw; frame.height = vh;
  const d = frame.getContext('2d'); d.fillStyle = '#00f'; d.fillRect(0, 0, vw, vh);
  d.fillStyle = '#f00'; d.fillRect(x, y, g.width / scale, g.height / scale);
  window.__scanFrameOverride = () => frame;
}"""
    )
    sent = posted(page)
    w, h = sent.size
    for fx, fy in [(0.04, 0.04), (0.96, 0.04), (0.04, 0.96), (0.96, 0.96), (0.5, 0.5)]:
        red, _, blue = sent.getpixel((int(w * fx), int(h * fy)))
        assert red > 200 and blue < 60, (fx, fy, red, blue)


def test_saturation_changes_the_preview_and_every_picture_sent(scanner: Any) -> None:
    page = scanner(init=NO_OUTLINE)
    page.evaluate(
        """() => { const frame = document.createElement('canvas'); frame.width = 640; frame.height = 480;
  const d = frame.getContext('2d'); d.fillStyle = 'rgb(180,90,90)'; d.fillRect(0, 0, 640, 480);
  window.__scanFrameOverride = () => frame; }"""
    )

    def chroma() -> int:
        sent = posted(page)
        red, green, _ = sent.getpixel((sent.width // 2, sent.height // 2))
        return red - green

    plain = chroma()
    page.evaluate(
        """() => { const s = document.querySelector('#saturation'); s.value = '0.5';
  s.dispatchEvent(new Event('input')); }"""
    )
    assert plain > 70
    assert chroma() < plain * 0.7
    assert "saturate(0.5)" in page.evaluate("() => document.querySelector('#camera video').style.filter")


def test_a_card_whose_printing_is_not_settled_is_added_and_marked_check(scanner: Any) -> None:
    page = scanner(answers=[answer(SOL_C21, sure=True, same=[SOL_C21, SOL_FRC])])
    page.wait_for_function(ONE_ITEM, timeout=15000)
    assert page.locator("#added-bar .check").is_visible()


FORCE = "() => window.__scan.watchFrame(document.querySelector('#camera video'), true)"


def test_an_undone_card_stays_out_until_it_has_left_the_frame_for_more_than_one_look(scanner: Any) -> None:
    page = scanner()
    page.wait_for_function(ONE_ITEM, timeout=15000)
    page.locator("#undo-card").click()
    assert page.evaluate(ITEMS) == 0
    assert page.evaluate(FORCE) == "undone"
    page.evaluate("() => window.__scan.noCardFrame()")
    assert page.evaluate(FORCE) == "undone"
    assert page.evaluate(ITEMS) == 0
    page.evaluate("() => { window.__noCard = true; }")
    page.wait_for_function("() => !window.__scan.state.holdUntilGone", timeout=10000)
    page.evaluate("() => { window.__noCard = false; }")
    page.wait_for_function(ONE_ITEM, timeout=15000)
