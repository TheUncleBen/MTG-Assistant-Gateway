from __future__ import annotations

import re
from collections.abc import Iterator

import pytest

from .test_kept_scan_1_browser import QUIET_OCR, browser, scan_page  # noqa: F401
from .test_kept_scan_geometry_browser import gateway  # noqa: F401
from .test_scan_browser import Server
from .test_scan_layout_browser import ITEMS
from .waits import open_page, settled, sized

pytest.importorskip("playwright")

NO_CAMERA = {
    "refused": "navigator.mediaDevices.getUserMedia = async () => "
    "{ throw new DOMException('no', 'NotFoundError'); };",
    "missing": "Object.defineProperty(navigator, 'mediaDevices', {value: undefined});",
}


def _grow(page, text: int) -> None:
    if text != 100:
        page.evaluate(
            sized("(t) => document.documentElement.style.setProperty('font-size', t + '%', 'important')"),
            text,
        )
    settled(page)


READER = """window.Tesseract = {createWorker: async () => ({setParameters: async () => {},
  recognize: async () => ({data: {text: '', confidence: 0, words: []}}), terminate: async () => {}})};"""


def _told(route, what: str) -> None:
    resp = route.fetch()
    body = re.sub(rf'"{what}": (true|false)', f'"{what}": true', resp.text())
    route.fulfill(response=resp, body=body)


@pytest.fixture
def opened(browser, gateway: Server) -> Iterator:  # noqa: F811
    held = []

    def go(
        *,
        width: int = 412,
        height: int = 915,
        text: int = 100,
        init: str = "",
        pictures: bool = False,
        reader: bool = False,
    ):
        phone = width < 1000
        ctx = browser.new_context(
            viewport={"width": width, "height": height},
            is_mobile=phone,
            has_touch=phone,
            reduced_motion="reduce",
        )
        held.append(ctx)
        ctx.add_cookies([{"name": "mtg_session", "value": gateway.sign_in("user-look"), "url": gateway.base}])
        ctx.grant_permissions(["camera"])
        ctx.add_init_script(init if reader else QUIET_OCR + init)
        page = ctx.new_page()
        page.failed = []
        page.route(
            "**/vendor/tesseract.min.js", lambda r: r.fulfill(body=READER, content_type="text/javascript")
        )
        if pictures:
            page.route(re.compile(r"/scan$"), lambda r: _told(r, "pictures"))
        elif reader:
            page.route(re.compile(r"/scan$"), lambda r: _told(r, "ocr"))
        page.on("pageerror", lambda e: page.failed.append(str(e)))
        open_page(page, f"{gateway.base}/scan", idle=False)
        page.wait_for_function("() => window.__scan && window.__scan.showTab")
        if init not in NO_CAMERA.values():
            page.wait_for_function("() => window.__scan.state.stream")
        _grow(page, text)
        return page

    yield go
    for ctx in held:
        ctx.close()


BOXES = """(sels) => sels.map((s) => { const r = document.querySelector(s).getBoundingClientRect();
  return {l: r.left, t: r.top, r: r.right, b: r.bottom}; })"""


def _apart(a: dict, b: dict) -> bool:
    return a["r"] <= b["l"] or b["r"] <= a["l"] or a["b"] <= b["t"] or b["b"] <= a["t"]


@pytest.mark.parametrize("how", sorted(NO_CAMERA))
def test_without_a_camera_the_page_says_so_and_offers_no_scan_button(opened, how: str) -> None:
    from playwright.sync_api import expect

    page = opened(init=NO_CAMERA[how], reader=True)
    said = "Camera unavailable" if how == "refused" else "cannot open the camera"
    page.wait_for_function("() => window.__scan.state.ocrState === 'ready'")
    expect(page.locator("#cam-status")).to_contain_text(said)
    expect(page.locator("#shutter")).to_be_hidden()
    expect(page.locator("#cam-hint")).to_be_hidden()
    page.locator("#auto-switch").click()
    expect(page.locator("#cam-status")).to_contain_text(said)
    assert page.failed == []


def test_with_a_camera_the_page_says_ready(opened) -> None:
    from playwright.sync_api import expect

    page = opened(reader=True)
    expect(page.locator("#cam-status")).to_have_text("Ready. Hold the card flat and tap Scan.")
    expect(page.locator("#shutter")).to_be_visible()
    expect(page.locator("#cam-hint")).to_be_visible()


SAVED = """async () => { await window.__scan.api('/scan/api/sessions', 'POST',
  {name: 'Kept scan', items: [{quantity: 1, name: 'Sol Ring', status: 'exact'}]});
  window.__scan.showTab('sessions'); }"""


@pytest.mark.parametrize(("width", "text"), [(412, 100), (673, 200), (720, 200), (800, 200), (1280, 100)])
@pytest.mark.parametrize("what", ["delete", "new"])
def test_the_question_before_a_loss_starts_on_cancel_with_the_red_button_last(
    opened, what: str, width: int, text: int
) -> None:
    from playwright.sync_api import expect

    page = opened(width=width, text=text)
    if what == "delete":
        page.evaluate(SAVED)
        opener = page.locator("ul.sessions > li .btn-outline-danger").first
        rows, word = page.locator("ul.sessions > li"), "Delete"
    else:
        page.evaluate(
            "() => { window.__scan.state.items = "
            "[{quantity: 1, name: 'Sol Ring', status: 'exact', card: null}];"
            " window.__scan.showTab('list'); }"
        )
        opener = page.get_by_role("button", name="New scan", exact=True)
        rows, word = page.locator("ul.items > li"), "Start new scan"
    rows.first.wait_for()
    before = rows.count()
    opener.click()
    acts = page.locator(".mtgbox .acts button")
    expect(acts).to_have_text(["Cancel", word])
    assert page.evaluate("() => document.activeElement.textContent.trim()") == "Cancel"
    settled(page)
    a, b, body = (
        acts.nth(0).bounding_box(),
        acts.nth(1).bounding_box(),
        page.locator(".mtgbox .body").bounding_box(),
    )
    assert abs(a["y"] - b["y"]) < 1 and b["x"] > a["x"], (a, b)
    assert abs(b["x"] + b["width"] - body["x"] - body["width"]) < 5, (b, body)
    assert acts.nth(1).evaluate("e => getComputedStyle(e).backgroundColor") == "rgb(192, 24, 43)"
    page.keyboard.press("Enter")
    expect(page.locator(".mtgbox")).to_have_count(0)
    assert rows.count() == before
    opener.click()
    page.locator(".mtgbox").get_by_role("button", name=word).click()
    expect(rows).to_have_count(before - 1)
    assert page.failed == []


@pytest.mark.parametrize("text", [100, 200])
@pytest.mark.parametrize("width", [360, 412, 600, 1280, 1920])
@pytest.mark.parametrize("pictures", [False, True], ids=["tap", "pictures"])
def test_the_scan_area_bar_never_covers_the_frame(opened, pictures: bool, width: int, text: int) -> None:
    page = opened(width=width, text=text, pictures=pictures)
    page.locator("#area-btn").click()
    page.locator("#area-bar").wait_for()
    settled(page)
    bar, guide, grip, camera = page.evaluate(
        BOXES, ["#area-bar", "#scan-guide", "#scan-guide .grip", "#camera"]
    )
    assert _apart(bar, guide) and _apart(bar, grip) and _apart(bar, camera), (bar, guide, grip, camera)
    reset, done = page.evaluate(BOXES, ["#area-bar .ends button", "#area-bar .done"])
    pad = 0.75 * page.evaluate("() => parseFloat(getComputedStyle(document.documentElement).fontSize)") + 2
    room = bar["r"] - bar["l"] - 2 * pad
    if (reset["r"] - reset["l"]) + (done["r"] - done["l"]) + 8 <= room:
        assert abs(reset["t"] - done["t"]) < 1, (reset, done)
    assert done["r"] > reset["l"] and bar["r"] - done["r"] <= pad, (bar, done)
    page.wait_for_timeout(50)
    room = page.evaluate("""() => {
      const t = document.querySelector('.tabbar'), r = t && t.getBoundingClientRect();
      const row = document.querySelector('.controls'), c = row && row.getBoundingClientRect();
      const foot = r && r.height && r.top > innerHeight / 2 ? r.top : innerHeight;
      const stuck = c && innerWidth < 600 ? c.height : 0;
      return [document.querySelector('.topbar').getBoundingClientRect().bottom, foot - stuck]; }""")
    assert guide["t"] >= room[0] - 1 and grip["b"] <= room[1] + 1, (guide, room)
    if done["b"] - guide["t"] <= room[1] - room[0]:
        assert done["b"] <= room[1] + 1, (done, room)
    page.locator("#area-bar .done").click()
    page.locator("#area-bar").wait_for(state="hidden")
    assert page.failed == []


MIDDLES = """() => {
  const mid = (r) => (r.left + r.right) / 2, box = document.querySelector('.controls');
  const seen = [...box.children].filter((e) => e.offsetParent).map((e) => e.getBoundingClientRect());
  const row = box.getBoundingClientRect(), tab = document.querySelector('.tabbar');
  const t = tab && tab.getBoundingClientRect(), text = document.createRange();
  text.selectNodeContents(box.querySelector('label.ctl span'));
  const word = text.getBoundingClientRect(), photo = box.querySelector('label.ctl').getBoundingClientRect();
  const sh = document.querySelector('#shutter');
  const left = Math.min(...seen.map((r) => r.left)), right = Math.max(...seen.map((r) => r.right));
  return {n: seen.length, off: (left + right) / 2 - mid(row),
    shut: sh && sh.offsetParent ? mid(sh.getBoundingClientRect()) - mid(row) : null,
    rem: parseFloat(getComputedStyle(document.documentElement).fontSize),
    first: Math.min(...seen.map((r) => r.top)) - row.top, side: photo.right - word.right,
    foot: t && t.height ? t.top - Math.max(...seen.map((r) => r.bottom)) : null,
    gap: t && t.height ? t.top - row.bottom : null, over: document.documentElement.scrollWidth - innerWidth};
}"""


@pytest.mark.parametrize(("width", "text"), [(360, 100), (360, 200), (412, 200), (600, 100), (1280, 100)])
@pytest.mark.parametrize("camera", [False, True], ids=["no-camera", "camera"])
def test_photo_and_type_stand_in_the_middle_with_room_around_them(
    opened, camera: bool, width: int, text: int
) -> None:
    from playwright.sync_api import expect

    page = opened(width=width, text=text, init="" if camera else NO_CAMERA["refused"])
    if not camera:
        expect(page.locator("#shutter")).to_be_hidden()
        settled(page)
    page.evaluate("() => document.querySelector('#camera').scrollIntoView({block: 'start'})")
    settled(page)
    m = page.evaluate(MIDDLES)
    assert m["n"] == (3 if camera else 2), m
    assert abs(m["shut"] if camera else m["off"]) <= 2 and m["side"] >= 8 and m["over"] <= 0, m
    assert m["first"] < 0.6 * m["rem"] + 4, m
    if width < 600:
        assert m["foot"] >= 8 and m["gap"] >= -1, m


def test_the_set_fields_hint_has_the_pages_font_and_the_x_only_with_a_code(opened) -> None:
    page = opened()
    field, x = page.locator("#set-lock"), page.locator(".setbox .clear")
    font = "(e, p) => getComputedStyle(e, p).fontFamily"
    assert field.evaluate(font, "::placeholder") == page.evaluate(
        "() => getComputedStyle(document.body).fontFamily"
    )
    before = field.bounding_box()
    assert not x.is_visible()
    field.fill("cmr")
    assert x.is_visible() and field.bounding_box() == before
    x.click()
    assert field.input_value() == "" and not x.is_visible()


def test_the_card_name_label_doubles_with_the_text(opened) -> None:
    size = (
        "() => parseFloat(getComputedStyle(document.querySelector('#scan-guide .title'), '::after').fontSize)"
    )
    page = opened()
    normal = page.evaluate(size)
    _grow(page, 200)
    assert page.evaluate(size) >= 1.9 * normal


@pytest.mark.parametrize(("width", "text"), [(360, 100), (412, 100), (412, 200)])
def test_the_how_scanning_works_link_keeps_the_lines_equally_far_apart(opened, width: int, text: int) -> None:
    page = opened(width=width, text=text)
    tops = page.evaluate("""() => {
      const p = document.querySelector('.snote'), r = document.createRange(), out = [];
      const walk = document.createTreeWalker(p, NodeFilter.SHOW_TEXT);
      while (walk.nextNode()) { r.selectNodeContents(walk.currentNode);
        for (const b of r.getClientRects()) if (!out.some((y) => Math.abs(y - b.top) < 3)) out.push(b.top); }
      return out.sort((a, b) => a - b); }""")
    gaps = [b - a for a, b in zip(tops, tops[1:], strict=False)]
    assert gaps and max(gaps) - min(gaps) <= 1.5, tops
    line = page.evaluate("() => parseFloat(getComputedStyle(document.querySelector('.snote')).lineHeight)")
    assert max(gaps) <= line + 1.5, (gaps, line)


@pytest.mark.parametrize(("width", "text"), [(344, 200), (360, 200), (412, 100), (673, 200)])
def test_the_lists_buttons_menu_and_printings_fit(opened, width: int, text: int) -> None:
    page = opened(width=width, text=text)
    page.evaluate(ITEMS)
    out = """(sel) => { const box = document.querySelector(sel), b = box.getBoundingClientRect();
      return [...box.querySelectorAll('button, input')].filter((e) => e.offsetParent).map((e) => {
        const r = e.getBoundingClientRect();
        return [e.getAttribute('aria-label') || e.textContent, r.left - b.left, b.right - r.right];
      }).filter((r) => r[1] < -1 || r[2] < -1); }"""
    assert page.evaluate(out, ".list-actions") == []
    page.locator("ul.items .kebab").first.click()
    settled(page)
    assert page.evaluate(out, ".ctxmenu.scan-menu") == []
    page.keyboard.press("Escape")
    page.locator("ul.items .setbtn").first.click()
    page.locator("#pick-filter").wait_for()
    settled(page)
    assert page.evaluate(out, "#picker .sheet-tools") == []
    assert page.locator("#pick-filter").bounding_box()["width"] >= 200
    assert page.failed == []
