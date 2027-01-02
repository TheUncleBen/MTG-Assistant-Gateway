from __future__ import annotations

import itertools
import json
import re
from collections.abc import Iterator

import pytest

from .test_kept_scan_1_browser import QUIET_OCR, browser, scan_page  # noqa: F401
from .test_kept_scan_geometry_browser import gateway  # noqa: F401
from .test_scan_browser import Server
from .test_scan_layout_browser import CARD, ITEMS
from .waits import open_page, redrawn, settled, sideways, sized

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
        moving: bool = False,
        camera: bool = True,
    ):
        phone = width < 1000
        ctx = browser.new_context(
            viewport={"width": width, "height": height},
            is_mobile=phone,
            has_touch=phone,
            reduced_motion="no-preference" if moving else "reduce",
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
        if camera and init not in NO_CAMERA.values():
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
    expect(acts).to_have_count(2)
    no, yes = acts.filter(has_text="Cancel"), acts.filter(has_text=word)
    assert page.evaluate("() => document.activeElement.textContent.trim()") == "Cancel"
    settled(page)
    a, b, body = (
        no.bounding_box(),
        yes.bounding_box(),
        page.locator(".mtgbox .body").bounding_box(),
    )
    beside = abs(a["y"] - b["y"]) < 1 and b["x"] > a["x"]
    stacked = b["y"] + b["height"] <= a["y"] and abs(a["width"] - b["width"]) < 1
    assert beside or (text == 200 and stacked), (a, b)
    expect(acts).to_have_text([word, "Cancel"] if stacked else ["Cancel", word])
    assert abs(b["x"] + b["width"] - body["x"] - body["width"]) < 5, (b, body)
    assert yes.evaluate("e => getComputedStyle(e).backgroundColor") == "rgb(192, 24, 43)"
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
    settled(page)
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
def test_photo_and_the_shutter_stand_in_the_middle_with_room_around_them(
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
    assert m["n"] == (2 if camera else 1), m
    assert abs(m["shut"] if camera else m["off"]) <= 2 and m["side"] >= 8 and m["over"] <= 0, m
    assert m["first"] < 0.6 * m["rem"] + 4, m
    if width < 600:
        assert m["foot"] >= 8 and m["gap"] >= -2, m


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
    page.evaluate("async () => { await document.fonts.ready; }")
    settled(page)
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


REFUSED_FIRST = (
    "const real = navigator.mediaDevices.getUserMedia.bind(navigator.mediaDevices);"
    " window.__no = true;"
    "navigator.mediaDevices.getUserMedia = async (o) => {"
    " if (window.__no) throw new DOMException('no', 'NotAllowedError'); return real(o); };"
)

PICTURED = """(card) => { const s = window.__scan, other = Object.assign({}, card,
    {set: 'c21', collector_number: '263', scryfall_id: 'x'});
  const res = {status: 'picture', picture: {}, note: '', quantity: 1, foil: false, card,
    sameArt: [card, other], others: []};
  s.state.items = [];
  s.showTab('camera'); s.addPicture(res, false); }"""


def _changing(opened, **how):
    page = opened(pictures=True, moving=True, **how)
    page.evaluate("() => { window.__scanFrameOverride = () => null; }")
    page.evaluate(PICTURED, json.loads(CARD))
    page.locator("#change-card").click()
    page.locator(".change-sheet").wait_for()
    settled(page)
    return page


def test_save_pressed_twice_changes_the_card_once(opened) -> None:
    page = _changing(opened)
    assert page.evaluate("() => document.activeElement.className") == "bx"
    page.get_by_role("button", name="C21 263").click()
    page.locator(".change-sheet #add-card").focus()
    page.keyboard.press("Enter")
    page.keyboard.press("Enter")
    page.locator(".change-sheet").wait_for(state="detached")
    got = page.evaluate("() => window.__scan.state.items.map((i) => [i.card.set, i.quantity])")
    assert got == [["c21", 1]]
    assert page.failed == []


@pytest.mark.parametrize("width", [360, 1280])
def test_the_focus_comes_back_to_change_after_the_printings(opened, width: int) -> None:
    page = _changing(opened, width=width)
    page.get_by_role("button", name="Other printings").click()
    page.locator("#picker").wait_for()
    page.keyboard.press("Escape")
    page.locator("#picker").wait_for(state="detached")
    assert page.evaluate("() => document.activeElement.id") == "change-card"
    page.wait_for_function("() => window.__scan.state.changing === false")


@pytest.mark.parametrize("text", [100, 200])
@pytest.mark.parametrize("width", [344, 360, 412, 1280])
def test_in_auto_the_added_message_and_its_undo_can_be_reached(opened, width: int, text: int) -> None:
    page = opened(width=width, height=740, text=text)
    page.locator("#auto-switch").click()
    settled(page)
    page.evaluate(
        "() => { const b = document.querySelector('#scan-guide').getBoundingClientRect();"
        " window.scrollBy(0, (b.top + b.bottom - window.innerHeight) / 2); }"
    )
    page.evaluate(
        "() => document.dispatchEvent(new CustomEvent('scan:auto-added',"
        " {detail: {name: 'Sol Ring', card: {set: 'cmr', collector_number: '472'}, total: 1}}))"
    )
    page.locator("#auto-toast .undo").wait_for()
    settled(page)
    hit = """(s) => { const e = document.querySelector(s), r = e.getBoundingClientRect();
      return document.elementFromPoint((r.left + r.right) / 2, (r.top + r.bottom) / 2) === e; }"""
    assert page.evaluate(hit, "#auto-toast .undo")
    toast, camera = page.evaluate(BOXES, ["#auto-toast", "#camera"])
    assert _apart(toast, camera), (toast, camera)
    assert page.evaluate("""() => { const r = document.querySelector('#scan-guide').getBoundingClientRect();
      const under = (y) => document.elementFromPoint((r.left + r.right) / 2, y).closest('#camera');
      return !!under(r.top + 2) && !!under(r.bottom - 2); }""")


@pytest.mark.parametrize("width", [344, 360, 673, 720])
def test_change_and_undo_share_a_row_on_a_narrow_phone_at_large_text(opened, width: int) -> None:
    page = opened(width=width, height=740, text=200, pictures=True)
    page.evaluate("() => { window.__scanFrameOverride = () => null; }")
    page.evaluate(PICTURED, json.loads(CARD))
    settled(page)
    change, undo = page.evaluate(BOXES, ["#change-card", "#undo-card"])
    assert abs(change["t"] - undo["t"]) < 1, (change, undo)


def test_enter_on_a_suggestion_looks_up_that_name_only(opened) -> None:
    page = opened()
    asked = []
    page.route("**/scan/api/resolve", lambda r: (asked.append(r.request.post_data_json), r.abort()))
    page.route(
        re.compile(r"suggest|autocomplete"),
        lambda r: r.fulfill(json={"names": ["Sol Ring"], "cards": [{"name": "Sol Ring"}]}),
    )
    page.evaluate("() => window.__scan.showTab('type')")
    page.locator("#type-input").press_sequentially("sol")
    page.locator(".suggest-list li[role=option]").first.wait_for()
    page.keyboard.press("ArrowDown")
    page.keyboard.press("Enter")
    page.locator("#type-result", has_text="Lookup failed").wait_for()
    assert [a["cards"][0]["name"] for a in asked] == ["Sol Ring"]


TWO = """async () => { const a = window.__scan;
  for (const s of (await a.api('/scan/api/sessions')).sessions)
    await a.api('/scan/api/sessions/' + s.id, 'DELETE', {});
  for (const name of ['First', 'Second']) await a.api('/scan/api/sessions', 'POST',
    {name, items: [{quantity: 1, name: 'Sol Ring', status: 'exact'}]});
  a.showTab('sessions'); }"""


@pytest.mark.parametrize("fails", [False, True])
def test_a_late_rename_leaves_the_next_box_alone(opened, fails: bool) -> None:
    page = opened(moving=True)
    page.evaluate(TWO)
    row = page.locator("ul.sessions > li")
    held, puts = [], []

    def late(route):
        if route.request.method != "PUT":
            route.continue_()
            return
        puts.append(1)
        held.append(route)

    page.route("**/scan/api/sessions/*", late)
    for name in ("First", "Second"):
        row.filter(has_text=name).locator(".kebab").click()
        page.get_by_role("menuitem", name="Rename…").click()
        page.locator("#rename-input").wait_for()
        settled(page)
        page.locator("#rename-input").fill(name + " new")
        if name == "First":
            page.keyboard.press("Enter")
            page.keyboard.press("Enter")
            page.keyboard.press("Escape")
            page.locator(".mtgbox").wait_for(state="detached")
    assert len(puts) == 1
    page.locator("#rename-input").focus()
    if fails:
        held[0].fulfill(status=500, json={"message": "no"})
        page.locator("#panel .notice.error", has_text="Could not rename “First”").wait_for()
    else:
        held[0].continue_()
        row.filter(has_text="First new").wait_for()
    page.keyboard.type("!")
    assert page.locator("#rename-input").input_value() == "Second new!"
    page.keyboard.press("Escape")
    page.locator(".mtgbox").wait_for(state="detached")
    assert page.evaluate("() => document.activeElement.matches('.kebab')")


def test_delete_pressed_twice_is_sent_once(opened) -> None:
    page = opened(moving=True)
    page.evaluate(TWO)
    sent = []
    page.on("request", lambda r: sent.append(r.url) if r.method == "DELETE" else None)
    page.locator("ul.sessions > li .btn-outline-danger").first.click()
    held = []
    page.route("**/*", lambda r: held.append(r) if r.request.method == "DELETE" else r.fallback())
    red = page.locator(".mtgbox .acts .danger")
    red.focus()
    page.keyboard.press("Enter")
    page.keyboard.press("Enter")
    while not held:
        page.evaluate("() => new Promise((done) => requestAnimationFrame(done))")
    held.pop().fallback()
    page.locator(".mtgbox").wait_for(state="detached")
    page.wait_for_function("() => document.querySelectorAll('ul.sessions > li').length === 1")
    assert len(sent) == 1


def test_a_camera_that_comes_back_takes_the_reason_away(opened) -> None:
    from playwright.sync_api import expect

    page = opened(
        reader=True,
        init=REFUSED_FIRST,
        camera=False,
    )
    expect(page.locator("#cam-status")).to_contain_text("Camera unavailable")
    page.wait_for_function("() => window.__scan.state.ocrState === 'ready'")
    page.evaluate("() => { window.__no = false; document.dispatchEvent(new Event('visibilitychange')); }")
    expect(page.locator("#shutter")).to_be_visible()
    expect(page.locator("#cam-status")).to_have_text("Ready. Hold the card flat and tap Scan.")


@pytest.mark.parametrize(("width", "text"), [(360, 100), (360, 200), (1280, 100)])
def test_the_printings_filter_is_the_shared_search_field_and_its_hint_fits(
    opened, width: int, text: int
) -> None:
    page = opened(width=width, text=text)
    page.evaluate(ITEMS)
    page.locator("ul.items .setbtn").first.click()
    field = page.locator("#picker .ui-search > #pick-filter")
    field.wait_for()
    settled(page)
    assert page.locator("#picker .ui-search > svg.i path, #picker .ui-search > svg.i circle").count()
    assert field.get_attribute("placeholder") in ("Filter by set name or code", "Set or code")
    assert (
        field.evaluate("""(i) => { const c = document.createElement('canvas').getContext('2d');
      const s = getComputedStyle(i); c.font = s.font;
      return i.clientWidth - parseFloat(s.paddingLeft) - parseFloat(s.paddingRight)
        - c.measureText(i.placeholder).width; }""")
        >= -1
    )


def test_scan_says_copies_like_the_binder() -> None:
    from pathlib import Path

    from mtg_gateway.scan import routes

    js = (Path(routes.__file__).parent / "static" / "scan.js").read_text(encoding="utf-8")
    assert "'Quantity" not in js and "'Copies'" in js


@pytest.mark.parametrize("moving", [True, False])
@pytest.mark.parametrize("width", [344, 412])
def test_a_double_tap_on_save_leaves_the_card_in_the_list(opened, width: int, moving: bool) -> None:
    page = opened(width=width, pictures=True, moving=moving)
    page.evaluate("() => { window.__scanFrameOverride = () => null; }")
    page.evaluate(PICTURED, json.loads(CARD))
    page.locator("#change-card").click()
    page.get_by_role("button", name="C21 263").click()
    settled(page)
    save = page.locator(".change-sheet #add-card").bounding_box()
    at = (save["x"] + save["width"] / 2, save["y"] + save["height"] / 2)
    page.touchscreen.tap(*at)
    page.touchscreen.tap(*at)
    page.locator(".change-sheet").wait_for(state="detached")
    settled(page)
    assert page.evaluate("() => window.__scan.state.items.map((i) => i.card.set)") == ["c21"]
    assert page.locator(".mtgbox").count() == 0 and page.url.endswith("/scan")


def test_the_picture_scanner_starts_when_the_camera_comes_back(opened) -> None:
    from playwright.sync_api import expect

    page = opened(pictures=True, init=REFUSED_FIRST, camera=False)
    expect(page.locator("#cam-status")).to_contain_text("Camera unavailable")
    page.evaluate("() => { window.__no = false; document.dispatchEvent(new Event('visibilitychange')); }")
    page.wait_for_function("() => window.__scan.state.watching === true")
    expect(page.locator("#cam-status")).not_to_contain_text("unavailable")


@pytest.mark.parametrize("moving", [True, False])
@pytest.mark.parametrize("by", [".kebab", ".setbtn"])
def test_choosing_a_printing_in_the_list_keeps_the_focus_on_its_row(opened, by: str, moving: bool) -> None:
    page = opened(moving=moving)
    page.evaluate(ITEMS)
    page.evaluate(
        """(card) => { window.__scan.loadPrints = async () => [card, Object.assign({}, card,
      {set: 'c21', collector_number: '263', scryfall_id: 'x'})]; }""",
        json.loads(CARD),
    )
    page.locator(f"ul.items {by}").first.click()
    if by == ".kebab":
        page.get_by_role("menuitem", name="Printings…").click()
    page.locator("#picker .tile").nth(1).click()
    page.locator("#picker").wait_for(state="detached")
    page.locator("ul.items .setbtn", has_text="C21 263").wait_for()
    assert page.evaluate("() => document.activeElement.closest('ul.items > li').dataset.index") == "0"


def test_the_picture_scanner_goes_on_after_a_quick_look_at_the_list(opened) -> None:
    page = opened(pictures=True)
    page.evaluate("() => { const s = window.__scan; s.showTab('list'); s.showTab('camera'); }")
    page.wait_for_function("() => window.__scan.state.stream")
    page.evaluate(
        "() => { let n = 0; Object.defineProperty(window.__scan.state, 'miss',"
        " { get: () => { n += 1; return null; }, set: () => {} }); window.__looks = () => n; }"
    )
    page.wait_for_function("() => window.__looks() >= 5")
    assert page.evaluate(
        "() => { const s = window.__scan.state;"
        " return s.watching && s.watched === document.querySelector('video'); }"
    )


def test_only_one_camera_stays_on_after_quick_tab_changes(opened) -> None:
    page = opened(
        init="const real = navigator.mediaDevices.getUserMedia.bind(navigator.mediaDevices);"
        " window.__got = [];"
        "navigator.mediaDevices.getUserMedia = async (o) => { const s = await real(o);"
        " await new Promise((r) => setTimeout(r, 300)); window.__got.push(...s.getTracks()); return s; };",
        camera=False,
    )
    page.wait_for_function("() => window.__scan.state.stream")
    page.evaluate("() => { for (const t of ['type', 'camera', 'list', 'camera']) window.__scan.showTab(t); }")
    live = "() => window.__got.filter((t) => t.readyState === 'live').length"
    page.wait_for_function("() => window.__got.length === 3 && window.__scan.state.stream")
    assert page.evaluate(live) == 1
    page.evaluate("() => { window.__scan.showTab('camera'); window.__scan.showTab('list'); }")
    page.wait_for_function("() => window.__got.length === 4")
    page.wait_for_function("() => window.__got.every((t) => t.readyState === 'ended')")


def test_choosing_a_printing_for_the_card_just_read_keeps_the_focus(opened) -> None:
    page = opened(moving=True)
    page.evaluate(
        """(card) => { const s = window.__scan; s.loadPrints = async () => [card, Object.assign({}, card,
      {set: 'c21', collector_number: '263', scryfall_id: 'x'})];
      s.state.pending = {status: 'exact', quantity: 1, card}; s.showTab('camera'); }""",
        json.loads(CARD),
    )
    page.locator("#result .printings").click()
    page.locator("#picker .tile").nth(1).click()
    page.locator("#picker").wait_for(state="detached")
    assert page.evaluate("() => document.activeElement.matches('#result .printings')")


@pytest.mark.parametrize("width", [360, 1280])
def test_the_list_and_the_sessions_use_the_shared_rows(opened, width: int) -> None:
    page = opened(width=width)
    page.evaluate(ITEMS)
    lines = """(s) => [...document.querySelectorAll(s)].map((e) => { const c = getComputedStyle(e);
      return [c.borderTopWidth, c.borderBottomWidth, e.parentElement.classList.contains('ui-lines')]; })"""
    assert page.evaluate(lines, "ul.items > li")[:2] == [["0px", "0px", True], ["1px", "0px", True]]
    page.evaluate(TWO)
    page.locator("ul.sessions > li").nth(1).wait_for()
    assert page.evaluate(lines, "ul.sessions > li") == [["0px", "0px", True], ["1px", "0px", True]]
    assert page.evaluate(
        "() => [...document.querySelectorAll('ul.sessions small')].every((e) =>"
        " / [A-Z][a-z]{2} \\d{1,2}, \\d{1,2}:\\d{2}\\s[AP]M$/.test(e.textContent))"
    )


@pytest.mark.parametrize("pictures", [False, True])
def test_the_camera_tab_tapped_again_keeps_the_picture(opened, pictures: bool) -> None:
    page = opened(pictures=pictures)
    alive = (
        "() => { const v = document.querySelector('#camera video'), s = window.__scan.state.stream;"
        " return !!s && v.srcObject === s && s.getVideoTracks()[0].readyState === 'live'"
        " && v.videoWidth > 0; }"
    )
    page.wait_for_function(alive)
    camera = page.get_by_role("tab", name="Camera")
    if not pictures:
        page.locator("#auto-switch").click()
    camera.click()
    assert page.evaluate(alive)
    assert page.evaluate("() => !!window.__scan.state.continuous") is not pictures
    page.evaluate("() => window.__scan.state.stream.getTracks().forEach((t) => t.stop())")
    camera.click()
    page.wait_for_function(alive)
    page.evaluate("() => { const s = window.__scan; s.showTab('camera'); s.showTab('camera'); }")
    page.wait_for_function(alive)
    page.get_by_role("tab", name="List").click()
    camera.dblclick()
    page.wait_for_function(alive)
    if pictures:
        page.wait_for_function("() => window.__scan.state.watching")


def test_auto_turned_off_and_on_quickly_scans_once_at_a_time(opened) -> None:
    page = opened()
    page.evaluate(
        "() => { const s = window.__scan;"
        " for (let i = 0; i < 4; i++) { s.startContinuous(); s.stopContinuous(); }"
        " s.startContinuous(); const at = []; Object.defineProperty(s.state, 'scanning',"
        " { get: () => { at.push(performance.now()); return true; } }); window.__looks = at; }"
    )
    page.wait_for_function("() => window.__looks.length >= 8")
    at = page.evaluate("() => window.__looks.slice(0, 8)")
    assert all(b - a > 100 for a, b in itertools.pairwise(at)), at


def test_after_a_delete_the_focus_is_on_the_next_scan(opened) -> None:
    page = opened(moving=True)
    page.evaluate(TWO)
    page.locator("ul.sessions > li .btn-outline-danger").first.click()
    page.locator(".mtgbox .acts .danger").click()
    page.wait_for_function("() => document.querySelectorAll('ul.sessions > li').length === 1")
    page.locator(".mtgbox").wait_for(state="detached")
    assert page.evaluate("() => document.activeElement.matches('ul.sessions .kebab')")


@pytest.mark.parametrize("width", [344, 412, 673])
def test_a_very_long_card_name_in_the_added_line_never_widens_the_page(opened, width: int) -> None:
    page = opened(width=width, text=200, pictures=True)
    page.evaluate("() => { window.__scanFrameOverride = () => null; }")
    card = json.loads(CARD) | {"name": "Asmoranomardicadaistinaculdacar"}
    page.evaluate(PICTURED, card)
    page.locator("#added-bar .name").wait_for()
    settled(page)
    assert sideways(page) == 0


FOUND = """({card, name}) => { const s = window.__scan, c = Object.assign({}, card, {name,
    type_line: 'Legendary Creature — Human Soldier', image_small: 'https://cards.scryfall.io/small/plain.svg'});
  s.state.pending = {status: 'picture_unsure', picture: {}, note: '', quantity: 1, foil: false, card: c,
    sameArt: [c], others: []};
  s.state.lastAdded = {res: s.state.pending, key: 'k', quantity: 1}; s.showTab('camera'); }"""
SVG = (
    "<svg xmlns='http://www.w3.org/2000/svg' width='146' height='204'><rect width='146' height='204'/></svg>"
)


@pytest.mark.parametrize("text", [100, 200])
@pytest.mark.parametrize("width", [344, 412, 673])
@pytest.mark.parametrize(
    "name", ["Asmoranomardicadaistinaculdacar", "Okiri, Belligerent Bannerkeeper", "Opt"]
)
def test_a_found_cards_name_stays_clear_of_the_x_and_the_page_stays_as_wide_as_the_screen(
    opened, width: int, text: int, name: str
) -> None:
    page = opened(width=width, text=text)
    page.route("**/small/plain.svg", lambda r: r.fulfill(body=SVG, content_type="image/svg+xml"))
    page.evaluate(FOUND, {"card": json.loads(CARD), "name": name})
    page.locator("#found img").wait_for(timeout=5000)
    settled(page)
    assert sideways(page) == 0
    hit = page.evaluate(
        """() => { const x = document.querySelector('#found > .close').getBoundingClientRect();
      return ['#found h3', '#found h3 + .muted', '#found img'].filter((s) => {
        const r = document.createRange(); const e = document.querySelector(s);
        if (e.tagName === 'IMG') r.selectNode(e); else r.selectNodeContents(e);
        return [...r.getClientRects()].some((b) => b.left < x.right - 1 && b.right > x.left + 1
          && b.top < x.bottom - 1 && b.bottom > x.top + 1); }); }"""
    )
    assert hit == []


@pytest.mark.parametrize("camera", [False, True], ids=["no-camera", "camera"])
@pytest.mark.parametrize("text", [100, 200])
@pytest.mark.parametrize(("width", "height"), [(344, 740), (344, 882), (360, 640), (360, 740), (412, 915)])
def test_photo_and_the_shutter_stand_whole_above_the_menu_before_any_scrolling(
    opened, width: int, height: int, text: int, camera: bool
) -> None:
    page = opened(width=width, height=height, text=text, init="" if camera else NO_CAMERA["missing"])
    settled(page)
    whole = """() => { const foot = document.querySelector('.tabbar').getBoundingClientRect().top;
      const row = [...document.querySelectorAll('.controls .ctl, #shutter')].filter((e) => e.offsetHeight);
      return row.map((e) => {
        const r = e.getBoundingClientRect(), x = (r.left + r.right) / 2;
        return r.bottom <= foot - 8 && [r.top + 4, r.bottom - 4].every((y) =>
          e.contains(document.elementFromPoint(x, y))); }); }"""
    assert page.evaluate("() => window.scrollY") == 0
    assert page.evaluate(whole) == [True] * (2 if camera else 1)
    page.evaluate("() => window.scrollTo(0, document.documentElement.scrollHeight)")
    settled(page)
    row, camera_box = page.evaluate(BOXES, [".controls", "#camera"])
    assert _apart(row, camera_box)


@pytest.mark.parametrize("camera", [False, True], ids=["no-camera", "camera"])
@pytest.mark.parametrize(
    ("width", "height", "text"), [(360, 640, 150), (360, 640, 200), (344, 740, 200), (412, 915, 200)]
)
def test_the_tab_key_never_leaves_the_focus_behind_the_row_of_buttons(
    opened, width: int, height: int, text: int, camera: bool
) -> None:
    page = opened(width=width, height=height, text=text, init="" if camera else NO_CAMERA["missing"])
    settled(page)
    seen = []
    for _ in range(40):
        page.keyboard.press("Tab")
        redrawn(page)
        got = page.evaluate("""() => { const e = document.activeElement;
          const row = document.querySelector('.controls');
          if (!e.closest('.scan')) return null;
          if (row.contains(e)) return ['row', false];
          const r = e.getBoundingClientRect(), b = row.getBoundingClientRect();
          return [e.id || e.textContent.trim(), r.bottom > b.top && r.top < b.bottom]; }""")
        if got:
            seen.append(got)
        elif seen:
            break
    assert {"how-it-works", "set-lock", "foil-switch"} <= {name for name, _ in seen}, seen
    assert [name for name, hidden in seen if hidden] == []


def test_a_tap_never_moves_the_page_and_done_by_key_shows_the_frame_again(opened) -> None:
    page = opened(width=360, height=640, text=150)
    page.evaluate("""() => { const f = document.querySelector('#set-lock').getBoundingClientRect(),
      b = document.querySelector('.controls').getBoundingClientRect();
      window.scrollBy(0, f.bottom - b.top + 4); }""")
    settled(page)
    at = page.evaluate("() => window.scrollY")
    page.locator("#set-lock").tap()
    settled(page)
    assert page.evaluate("() => window.scrollY") == at
    page.locator("#area-btn").focus()
    page.keyboard.press("Enter")
    page.keyboard.press("Tab")
    page.keyboard.press("Tab")
    assert page.evaluate("() => document.activeElement.className") == "done"
    page.keyboard.press("Enter")
    settled(page)
    whole = """() => { const r = document.querySelector('#scan-guide').getBoundingClientRect();
      return r.top >= document.querySelector('.topbar').getBoundingClientRect().bottom - 1
        && r.bottom <= document.querySelector('.controls').getBoundingClientRect().top; }"""
    assert page.evaluate(whole)


@pytest.mark.parametrize("moving", [True, False])
def test_a_renamed_scan_far_down_the_list_is_in_view_with_the_focus(opened, moving: bool) -> None:
    page = opened(moving=moving)
    page.evaluate(
        """async () => { const a = window.__scan;
      for (const s of (await a.api('/scan/api/sessions')).sessions)
        await a.api('/scan/api/sessions/' + s.id, 'DELETE', {});
      for (let i = 0; i < 25; i++) await a.api('/scan/api/sessions', 'POST',
        {name: 'Scan ' + i, items: [{quantity: 1, name: 'Sol Ring', status: 'exact'}]});
      a.showTab('sessions'); }"""
    )
    page.locator("ul.sessions .kebab").last.click()
    page.get_by_role("menuitem", name="Rename…").click()
    page.locator("#rename-input").fill("Another name")
    page.keyboard.press("Enter")
    page.locator(".mtgbox").wait_for(state="detached")
    page.locator("ul.sessions > li", has_text="Another name").wait_for()
    settled(page)
    assert page.evaluate("""() => { const e = document.activeElement, r = e.getBoundingClientRect();
      return e.matches('.kebab') && e.closest('li').textContent.includes('Another name')
        && r.top >= 0 && r.bottom <= innerHeight; }""")


@pytest.mark.parametrize("text", [100, 200])
def test_the_focus_after_a_delete_or_rename_is_clear_of_the_top_bar(opened, text: int) -> None:
    page = opened(width=360, height=640, text=text)
    page.evaluate(
        """async () => { const a = window.__scan;
      for (const s of (await a.api('/scan/api/sessions')).sessions)
        await a.api('/scan/api/sessions/' + s.id, 'DELETE', {});
      for (let i = 0; i < 12; i++) await a.api('/scan/api/sessions', 'POST',
        {name: 'Scan ' + i, items: [{quantity: 1, name: 'Sol Ring', status: 'exact'}]});
      a.showTab('sessions'); }"""
    )
    clear = """() => { const e = document.activeElement, r = e.getBoundingClientRect(),
      over = document.elementFromPoint((r.left + r.right) / 2, r.top + 3);
      return e.matches('.kebab') && e.contains(over); }"""
    page.locator("ul.sessions .kebab").first.wait_for()
    page.evaluate("""() => { const r = document.querySelector('ul.sessions .kebab').getBoundingClientRect();
      window.scrollBy(0, r.top + 8); }""")
    settled(page)
    page.locator("ul.sessions .kebab").nth(1).evaluate("e => e.click()")
    page.get_by_role("menuitem", name="Rename…").click()
    page.locator("#rename-input").fill("Another name")
    page.keyboard.press("Enter")
    page.locator("ul.sessions > li", has_text="Another name").wait_for()
    settled(page)
    assert page.evaluate(clear)
    page.locator("ul.sessions .btn-outline-danger").last.click()
    page.locator(".mtgbox .acts .danger").click()
    page.wait_for_function("() => document.querySelectorAll('ul.sessions > li').length === 11")
    settled(page)
    assert page.evaluate(clear)


IN_THE_CLEAR = """(name) => { const e = document.activeElement, r = e.getBoundingClientRect();
  const x = (r.left + r.right) / 2;
  return e.matches('.kebab') && (!name || e.closest('li').textContent.includes(name))
    && [r.top + 3, r.bottom - 3].every((y) => e.contains(document.elementFromPoint(x, y))); }"""


@pytest.mark.parametrize("moving", [True, False])
@pytest.mark.parametrize("how", ["delete", "remove", "merge"])
def test_the_focus_is_in_the_clear_after_a_row_goes_away(opened, how: str, moving: bool) -> None:
    page = opened(width=360, height=640, text=200, moving=moving)
    card = json.loads(CARD)
    if how == "delete":
        page.evaluate(
            """async () => { const a = window.__scan;
          for (const s of (await a.api('/scan/api/sessions')).sessions)
            await a.api('/scan/api/sessions/' + s.id, 'DELETE', {});
          for (let i = 0; i < 8; i++) await a.api('/scan/api/sessions', 'POST',
            {name: 'Scan ' + i, items: [{quantity: 1, name: 'Sol Ring', status: 'exact'}]});
          a.showTab('sessions'); }"""
        )
    else:
        page.evaluate(
            """(card) => { const s = window.__scan;
          s.loadPrints = async () => [card, Object.assign({}, card, {set: 'c21', scryfall_id: 'x0'})];
          s.state.items = [...Array(12).keys()].map((i) => ({quantity: 1, name: 'Card ' + i, status: 'exact',
            foil: false, card: Object.assign({}, card, {set: 's' + i, scryfall_id: 'x' + i})}));
          s.showTab('list'); }""",
            card,
        )
    dots = page.locator("#panel li .kebab")
    dots.last.wait_for()
    last = dots.last
    under = dots.nth(6) if how == "delete" else last
    under.evaluate("(e) => window.scrollBy(0, e.getBoundingClientRect().top - 10)")
    settled(page)
    if how == "delete":
        page.locator("#panel li .btn-outline-danger").last.click()
        page.locator(".mtgbox .acts .danger").click()
    else:
        last.evaluate("(e) => e.click()")
        page.get_by_role("menuitem", name="Remove" if how == "remove" else "Printings…").click()
    if how == "merge":
        page.locator("#picker .tile").nth(1).click()
    left = 7 if how == "delete" else 11
    page.wait_for_function("(n) => document.querySelectorAll('#panel li .kebab').length === n", arg=left)
    page.locator(".mtgbox").wait_for(state="detached")
    page.wait_for_function(IN_THE_CLEAR, arg="Card 0" if how == "merge" else "", timeout=3000)
    settled(page)
    assert page.evaluate(IN_THE_CLEAR, "")


MANY_SCANS = """async () => { const a = window.__scan;
      for (const s of (await a.api('/scan/api/sessions')).sessions)
        await a.api('/scan/api/sessions/' + s.id, 'DELETE', {});
      for (let i = 0; i < 25; i++) await a.api('/scan/api/sessions', 'POST',
        {name: 'Scan ' + i, items: [{quantity: 1, name: 'Sol Ring', status: 'exact'}]});
      a.showTab('sessions'); }"""


@pytest.mark.parametrize("moving", [True, False])
def test_a_slow_reload_after_a_delete_never_moves_the_page_nor_holds_back_a_scroll(
    opened, moving: bool
) -> None:
    page = opened(moving=moving)
    page.evaluate(MANY_SCANS)
    rows = page.locator("ul.sessions > li")
    rows.nth(24).wait_for()
    held = []

    def late(route):
        if route.request.method == "GET":
            held.append(route)
        else:
            route.continue_()

    page.route("**/scan/api/sessions", late)
    rows.nth(12).evaluate("(e) => e.scrollIntoView({block: 'center'})")
    settled(page)
    at = page.evaluate("() => window.scrollY")
    rows.nth(12).locator(".btn-outline-danger").click()
    with page.expect_request("**/scan/api/sessions"):
        page.locator(".mtgbox .acts .danger").click()
    page.locator(".mtgbox").wait_for(state="detached")
    settled(page)
    held[0].continue_()
    rows.nth(23).wait_for()
    settled(page)
    assert abs(page.evaluate("() => window.scrollY") - at) <= 1
    assert page.evaluate("() => document.querySelector('#panel').style.minHeight") == ""
    assert page.evaluate(IN_THE_CLEAR, "")
    with page.expect_request("**/scan/api/sessions"):
        page.evaluate(
            """() => { const e = document.activeElement; e.blur(); window.scrollTo(0, 0);
          document.querySelector('#panel').addEventListener('focusin', () => requestAnimationFrame(() => {
            document.dispatchEvent(new WheelEvent('wheel')); window.scrollTo(0, 40);
            window.scrolledBack = true; }));
          window.__scan.state.backTo = e.closest('li').dataset.id; window.__scan.showTab('sessions'); }"""
        )
    page.wait_for_function("() => !document.querySelector('ul.sessions')")
    held[1].continue_()
    page.wait_for_function("() => window.scrolledBack")
    page.evaluate("() => new Promise((done) => setTimeout(done, 400))")
    assert page.evaluate("() => window.scrollY") == 40


@pytest.mark.parametrize("down,row", [(500, 7), (-500, 15)])
def test_a_scroll_while_the_list_reloads_after_a_delete_stays(opened, down: int, row: int) -> None:
    page = opened(moving=True)
    page.evaluate(MANY_SCANS)
    rows = page.locator("ul.sessions > li")
    rows.nth(24).wait_for()
    held = []

    def late(route):
        if route.request.method == "GET":
            held.append(route)
        else:
            route.continue_()

    page.route("**/scan/api/sessions", late)
    rows.nth(row).evaluate("(e) => e.scrollIntoView({block: 'center'})")
    settled(page)
    at = page.evaluate("() => window.scrollY")
    rows.nth(row).locator(".btn-outline-danger").click()
    with page.expect_request("**/scan/api/sessions"):
        page.locator(".mtgbox .acts .danger").click()
    page.locator(".mtgbox").wait_for(state="detached")
    page.mouse.move(200, 400)
    page.mouse.wheel(0, down)
    page.wait_for_function("([y, by]) => Math.abs(window.scrollY - y - by) <= 1", arg=[at, down])
    settled(page)
    chosen = page.evaluate("() => window.scrollY")
    held[0].continue_()
    page.wait_for_function("() => document.activeElement.matches('.kebab')")
    page.evaluate("() => new Promise((done) => setTimeout(done, 400))")
    assert page.evaluate("() => window.scrollY") == chosen


@pytest.mark.parametrize("pictures", [False, True])
def test_the_same_photo_can_be_picked_twice(opened, pictures: bool) -> None:
    page = opened(pictures=pictures)
    page.evaluate(
        """() => { window.read = 0; const make = URL.createObjectURL;
      URL.createObjectURL = (b) => { if (b instanceof File) window.read += 1;
        return make.call(URL, b); }; }"""
    )
    photo = {"name": "card.txt", "mimeType": "image/png", "buffer": b"no picture"}
    for times in (1, 2):
        page.set_input_files("#photo-file", photo)
        page.wait_for_function("(n) => window.read === n", arg=times)
        assert page.evaluate("() => document.querySelector('#photo-file').files.length") == 0


@pytest.mark.parametrize("pictures", [False, True])
@pytest.mark.parametrize("width", [412, 673, 1280])
def test_photo_shows_a_ring_when_the_keyboard_is_on_it(opened, width: int, pictures: bool) -> None:
    page = opened(width=width, pictures=pictures)
    ring = """() => { const c = getComputedStyle(document.querySelector('label[for=photo-file]'));
      return c.outlineStyle === 'solid' && parseFloat(c.outlineWidth) >= 2; }"""
    if pictures:
        page.locator("#settings-btn").click()
        settled(page)
    assert not page.evaluate(ring)
    for _ in range(40):
        page.keyboard.press("Tab")
        if page.evaluate("() => document.activeElement.id === 'photo-file'"):
            break
    assert page.evaluate("() => document.activeElement.id") == "photo-file"
    assert page.evaluate(ring)


@pytest.mark.parametrize("text", [100, 200])
def test_the_tab_key_leaves_nothing_under_the_top_bar_on_a_low_screen(opened, text: int) -> None:
    page = opened(width=640, height=360, text=text)
    under = """() => { const at = document.activeElement;
      if (!at.closest('.scan')) return null;
      const e = at.id === 'photo-file' ? document.querySelector('label[for=photo-file]') : at;
      const r = e.getBoundingClientRect(), bar = document.querySelector('.topbar').getBoundingClientRect();
      return [e.id || e.textContent.trim(), Math.round(bar.bottom - r.top), r.height]; }"""
    for key in ("Tab", "Shift+Tab"):
        seen = []
        for _ in range(50):
            page.keyboard.press(key)
            redrawn(page)
            got = page.evaluate(under)
            if got:
                seen.append(got)
            elif seen:
                break
        assert len(seen) >= 5, seen
        assert [s for s in seen if s[1] > 0 and s[2] < 200] == []


def _many_scans(page):
    page.evaluate(MANY_SCANS)
    rows = page.locator("ul.sessions > li")
    rows.nth(24).wait_for()
    rows.nth(12).evaluate("(e) => e.scrollIntoView({block: 'center'})")
    settled(page)
    return rows


def _held(page, method: str, path: str) -> list:
    held = []

    def late(route):
        if route.request.method == method:
            held.append(route)
        else:
            route.continue_()

    page.route(path, late)
    return held


def _wheel(page, by: int) -> int:
    at = page.evaluate("() => window.scrollY")
    page.mouse.move(200, 200)
    page.mouse.wheel(0, by)
    page.wait_for_function("([y, by]) => Math.abs(window.scrollY - y - by) <= 1", arg=[at, by])
    settled(page)
    return page.evaluate("() => window.scrollY")


@pytest.mark.parametrize("key", ["Tab", "Shift+Tab"])
@pytest.mark.parametrize(("width", "height", "text"), [(412, 915, 100), (412, 915, 200), (360, 640, 100)])
def test_a_tab_focused_by_key_while_the_tabs_are_pinned_is_not_under_the_top_bar(
    opened, width: int, height: int, text: int, key: str
) -> None:
    page = opened(width=width, height=height, text=text)
    _many_scans(page)
    page.evaluate("() => document.querySelectorAll('.tabs button')[1].focus({preventScroll: true})")
    _wheel(page, 300)
    page.keyboard.press(key)
    settled(page)
    assert page.evaluate("""() => { const e = document.activeElement, r = e.getBoundingClientRect();
      const bar = document.querySelector('.topbar').getBoundingClientRect();
      return !!e.closest('.tabs') && r.top >= bar.bottom - 1; }""")


@pytest.mark.parametrize("leaves", [False, True])
def test_a_late_delete_keeps_a_scroll_and_never_changes_the_tab(opened, leaves: bool) -> None:
    page = opened(moving=True)
    rows = _many_scans(page)
    held = _held(page, "DELETE", "**/scan/api/sessions/*")
    rows.nth(12).locator(".btn-outline-danger").click()
    page.locator(".mtgbox .acts .danger").click()
    page.locator(".mtgbox").wait_for(state="detached")
    chosen = _wheel(page, 400)
    if leaves:
        page.get_by_role("tab", name="Type").click()
    with page.expect_response(lambda r: r.request.method == "DELETE"):
        held[0].continue_()
    if leaves:
        page.evaluate("() => new Promise((done) => setTimeout(done, 400))")
        assert page.evaluate("() => window.__scan.state.tab") == "type"
        return
    page.wait_for_function("() => document.activeElement.matches('.kebab')")
    page.evaluate("() => new Promise((done) => setTimeout(done, 400))")
    assert page.evaluate("() => window.scrollY") == chosen


@pytest.mark.parametrize("key", ["", "Control"])
@pytest.mark.parametrize("row", [0, 12, 24])
def test_a_slow_delete_shows_the_next_button_on_a_low_screen(opened, row: int, key: str) -> None:
    page = opened(width=640, height=360, text=200, moving=True)
    rows = _many_scans(page)
    held = _held(page, "DELETE", "**/scan/api/sessions/*")
    rows.nth(row).evaluate("(e) => e.scrollIntoView({block: 'center'})")
    settled(page)
    rows.nth(row).locator(".btn-outline-danger").click()
    page.locator(".mtgbox .acts .danger").click()
    page.locator(".mtgbox").wait_for(state="detached")
    settled(page)
    if key:
        page.keyboard.press(key)
    held[0].continue_()
    page.wait_for_function("() => document.activeElement.matches('.kebab')")
    settled(page)
    page.wait_for_function(IN_THE_CLEAR, arg="")


def test_a_late_rename_shows_the_row_on_a_low_screen(opened) -> None:
    page = opened(width=640, height=360, text=200, moving=True)
    rows = _many_scans(page)
    held = _held(page, "PUT", "**/scan/api/sessions/*")
    rows.nth(12).locator(".kebab").click()
    page.get_by_role("menuitem", name="Rename…").click()
    page.locator("#rename-input").fill("Another name")
    page.keyboard.press("Enter")
    page.wait_for_function(
        "() => document.querySelector('.mtgbox [aria-busy=true], .mtgbox .primary:disabled')"
    )
    page.keyboard.press("Escape")
    page.locator(".mtgbox").wait_for(state="detached")
    settled(page)
    held[0].continue_()
    rows.filter(has_text="Another name").wait_for()
    page.wait_for_function("() => document.activeElement.matches('.kebab')")
    settled(page)
    page.wait_for_function(IN_THE_CLEAR, arg="Another name")


def test_a_scroll_after_leaving_a_late_rename_stays(opened) -> None:
    page = opened()
    rows = _many_scans(page)
    held = _held(page, "PUT", "**/scan/api/sessions/*")
    rows.nth(12).locator(".kebab").click()
    page.get_by_role("menuitem", name="Rename…").click()
    page.locator("#rename-input").fill("Another name")
    page.keyboard.press("Enter")
    page.wait_for_function(
        "() => document.querySelector('.mtgbox [aria-busy=true], .mtgbox .primary:disabled')"
    )
    page.keyboard.press("Escape")
    page.locator(".mtgbox").wait_for(state="detached")
    chosen = _wheel(page, 300)
    held[0].continue_()
    rows.filter(has_text="Another name").wait_for()
    page.evaluate("() => new Promise((done) => setTimeout(done, 400))")
    assert page.evaluate("() => window.scrollY") == chosen


def test_a_failed_reload_after_a_delete_leaves_nothing_for_a_later_visit(opened) -> None:
    page = opened()
    rows = _many_scans(page)
    held = _held(page, "GET", "**/scan/api/sessions")
    rows.nth(12).locator(".btn-outline-danger").click()
    with page.expect_request("**/scan/api/sessions"):
        page.locator(".mtgbox .acts .danger").click()
    page.locator(".mtgbox").wait_for(state="detached")
    held[0].abort()
    page.locator("#panel .notice.error").wait_for()
    page.unroute("**/scan/api/sessions")
    page.evaluate("() => { document.activeElement.blur(); window.__scan.showTab('sessions'); }")
    rows.nth(23).wait_for()
    page.evaluate("() => new Promise((done) => setTimeout(done, 400))")
    assert page.evaluate("() => document.activeElement.matches('.kebab')") is False


@pytest.mark.parametrize("wait", [0, 60, 150, 300])
@pytest.mark.parametrize(("width", "height", "text"), [(412, 915, 200), (1280, 800, 100)])
def test_a_double_click_on_delete_leaves_the_focus_on_the_next_row(
    opened, width: int, height: int, text: int, wait: int
) -> None:
    page = opened(width=width, height=height, text=text, moving=True)
    rows = _many_scans(page)
    rows.nth(12).locator(".btn-outline-danger").click()
    page.locator(".mtgbox .acts .danger").dblclick(delay=wait // 3)
    page.locator(".mtgbox").wait_for(state="detached")
    page.wait_for_function("() => document.activeElement.matches('.kebab')")
    settled(page)
    page.evaluate("() => new Promise((done) => setTimeout(done, 400))")
    assert page.evaluate(IN_THE_CLEAR, "")
    assert rows.count() == 24
