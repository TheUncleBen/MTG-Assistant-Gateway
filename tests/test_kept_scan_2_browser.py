from __future__ import annotations

import json
from collections.abc import Iterator
from typing import Any

import pytest

from .test_scan_browser import VENDOR, Server, _chromium_path
from .test_scan_pictures_browser import _card_camera, card
from .waits import open_page, settled, styled

pytest.importorskip("playwright")
pytestmark = pytest.mark.skipif(
    not (VENDOR / "worker.min.js").exists(), reason="run scripts/fetch_ocr_assets.py first"
)

OCR = """
window.__titles = [];
window.__titleFn = null;
window.__infoFails = false;
window.__scanOcrOverride = async (canvas, kind) => {
  if (kind === 'info') {
    if (window.__infoFails) throw new Error('info line unreadable');
    return {text: '', confidence: 0, words: []};
  }
  if (window.__titleFn) return window.__titleFn(canvas);
  const next = window.__titles.length ? window.__titles.shift() : ['Sol Ring', 95];
  return {text: next[0], confidence: next[1], words: []};
};
"""

SCAN = """async (o) => {
  const make = (w, h, fill) => {
    const c = document.createElement('canvas'); c.width = w; c.height = h;
    const x = c.getContext('2d'); x.fillStyle = fill; x.fillRect(0, 0, w, h); return c;
  };
  const flat = o.flat ? {sideways: !!o.sideways, score: 1, sampled: 1} : null;
  const corner = {x: 0, y: 0, w: 100, h: 50};
  const plain = o.plain ? {source: make(400, 400, '#444'), region: corner, info: null} : null;
  const info = o.info ? {x: 0, y: 700, w: 200, h: 40} : null;
  await window.__scan.scanRegion(make(600, 800, o.fill || '#333'), {x: 0, y: 0, w: 600, h: 40},
    info, flat, plain);
}"""

LONG = card("c21", "263", type_line="Legendary Artifact Creature", set_name="Commander Legends Forever")
OTHER = card("frc", "21")


@pytest.fixture(scope="module")
def server(tmp_path_factory: pytest.TempPathFactory) -> Iterator[Server]:
    srv = Server(tmp_path_factory.mktemp("kept-v01"))
    srv.start()
    try:
        yield srv
    finally:
        srv.stop()


@pytest.fixture(scope="module")
def browser() -> Iterator[Any]:
    from playwright.sync_api import sync_playwright

    exe = _chromium_path()
    if exe == "missing":
        pytest.skip("no Chromium available for Playwright")
    with sync_playwright() as p:
        b = p.chromium.launch(executable_path=exe, args=["--no-sandbox"])
        yield b
        b.close()


@pytest.fixture
def opened(server: Server, browser: Any) -> Iterator[Any]:
    contexts: list[Any] = []

    def go(init: str = OCR, *, width: int = 412, height: int = 915) -> Any:
        ctx = browser.new_context(viewport={"width": width, "height": height}, is_mobile=True, has_touch=True)
        contexts.append(ctx)
        ctx.add_cookies([{"name": "mtg_session", "value": server.sign_in(), "url": server.base}])
        ctx.add_init_script(_card_camera() + init)
        page = ctx.new_page()
        page.resolved = []
        page.requested = []
        ctx.on("request", lambda r: page.requested.append(r.url))

        def resolve(route: Any) -> None:
            asked = route.request.post_data_json["cards"][0]
            page.resolved.append(asked)
            row = {"card": LONG, "status": "printing", "quantity": 1, "input": {"name": asked["name"]}}
            route.fulfill(content_type="application/json", body=json.dumps({"ok": True, "cards": [row]}))

        def prints(route: Any) -> None:
            body = json.dumps({"ok": True, "cards": [LONG, OTHER]})
            route.fulfill(content_type="application/json", body=body)

        page.route("**/scan/api/resolve", resolve)
        page.route("**/scan/api/prints*", prints)
        open_page(page, f"{server.base}/scan", idle=False)
        page.wait_for_function("() => window.__scan && document.querySelector('#camera')")
        return page

    yield go
    for ctx in contexts:
        ctx.close()


def box(page: Any, selector: str) -> dict:
    return page.locator(selector).bounding_box()


def bridge(*names: str) -> str:
    methods = ", ".join(f"{n}: function () {{ window.__calls.push('{n}'); }}" for n in names)
    return "window.__calls = []; window.MtgNative = {" + methods + ", version: function () { return 't'; }};"


@pytest.mark.parametrize(
    ("methods", "with_auto"),
    [(("openCamera",), "openCamera"), (("openCamera", "openCameraAuto"), "openCameraAuto")],
    ids=["an-older-app-without-auto-still-opens-its-camera", "a-newer-app-opens-it-with-auto-on"],
)
def test_every_app_version_opens_the_phone_camera(
    opened: Any, methods: tuple[str, ...], with_auto: str
) -> None:
    page = opened(OCR + bridge(*methods))
    page.locator("#auto-switch").click()
    page.locator("#shutter").click()
    assert page.evaluate("() => window.__calls") == [with_auto, "openCamera"]


def test_text_recognition_starts_in_the_app_before_the_first_phone_photo(opened: Any) -> None:
    page = opened(bridge("openCamera"))
    page.wait_for_function("() => window.__scan.state.ocrState === 'ready'", timeout=60_000)
    assert any("/vendor/tesseract.min.js" in url for url in page.requested)


def test_text_recognition_is_served_by_the_gateway_and_nothing_is_asked_elsewhere(
    opened: Any, server: Server
) -> None:
    page = opened("")
    page.wait_for_function("() => ['ready', 'failed'].includes(window.__scan.state.ocrState)", timeout=90_000)
    assert page.evaluate("() => window.__scan.state.ocrState") == "ready"
    away = [u for u in page.requested if not u.startswith((server.base, "data:", "blob:"))]
    assert away == []
    assert any("/vendor/lang/" in u for u in page.requested)


def test_the_load_progress_counts_the_whole_load_in_equal_steps(opened: Any) -> None:
    fake = """
window.__progress = [];
document.addEventListener('scan:ocr', (e) => {
  if (e.detail.state === 'loading') window.__progress.push(e.detail.progress);
});
window.Tesseract = {createWorker: async (lang, oem, opts) => {
  for (const status of ['loading tesseract core', 'initializing tesseract',
    'loading language traineddata', 'initializing api']) {
    for (const progress of [0, 0.5, 1]) opts.logger({status, progress});
  }
  return {setParameters: async () => {}};
}};
"""
    page = opened(fake)
    page.wait_for_function("() => window.__scan.state.ocrState === 'ready'")
    seen = page.evaluate("() => window.__progress")
    assert seen == sorted(seen), seen
    ends = seen[1:2] + seen[4::3]
    assert ends[-1] == pytest.approx(1.0)
    assert [b - a for a, b in zip(ends, ends[1:], strict=False)] == pytest.approx([ends[0]] * 4), seen


def test_leaving_and_coming_back_to_the_camera_drops_the_old_document_listeners(opened: Any) -> None:
    page = opened()
    state = page.evaluate(
        """() => {
  const old = [];
  for (let i = 0; i < 3; i++) {
    old.push(document.querySelector('#auto-switch'));
    window.__scan.showTab('type'); window.__scan.showTab('camera');
  }
  document.dispatchEvent(new CustomEvent('scan:continuous', {detail: {on: true}}));
  return {old: old.map((b) => b.getAttribute('aria-pressed')),
    now: document.querySelector('#auto-switch').getAttribute('aria-pressed')};
}"""
    )
    assert state == {"old": ["false"] * 3, "now": "true"}


def test_the_hint_stays_under_the_viewfinder_at_large_text(opened: Any) -> None:
    page = opened()
    styled(page, "html{font-size:200%}")
    cam, hint, status = box(page, "#camera"), box(page, "#cam-hint"), box(page, "#cam-status")
    assert hint["y"] >= cam["y"] + cam["height"] - 1
    assert hint["y"] + hint["height"] <= status["y"] + 1


def test_a_match_to_confirm_sits_between_a_smaller_preview_and_the_controls(opened: Any) -> None:
    page = opened()
    before = box(page, "#camera")["height"]
    page.evaluate(SCAN, {})
    page.locator("#result h3").wait_for()
    cam, status = box(page, "#camera"), box(page, "#cam-status")
    result, controls = box(page, "#result"), box(page, ".scan .controls")
    assert cam["height"] < before * 0.8
    assert cam["y"] + cam["height"] <= status["y"] + 1
    assert cam["y"] + cam["height"] <= result["y"] + 1
    assert status["y"] + status["height"] <= controls["y"] + 1
    assert result["y"] < controls["y"]


def test_the_glare_pill_shows_only_while_the_status_warns_of_glare(opened: Any) -> None:
    page = opened()
    page.evaluate("() => { window.__titleFn = () => ({text: '', confidence: 0, words: []}); }")
    pill = page.locator("#glare-hint")
    assert pill.is_hidden()
    page.evaluate(SCAN, {"flat": True, "fill": "#fff"})
    assert pill.is_visible()
    page.evaluate(SCAN, {"flat": True, "fill": "#333"})
    assert pill.is_hidden()


@pytest.mark.parametrize(
    ("read", "asked"),
    [("Sol Ring 1 G", "Sol Ring"), ("Sol Ring W U", "Sol Ring"), ("Plan a", "Plan a")],
    ids=["a-mana-digit-is-dropped", "mana-letters-are-dropped", "a-small-last-word-is-kept"],
)
def test_mana_symbols_read_after_the_name_are_not_looked_up(opened: Any, read: str, asked: str) -> None:
    page = opened()
    page.evaluate("(t) => { window.__titles = [[t, 95]]; }", read)
    page.evaluate(SCAN, {})
    assert [r["name"] for r in page.resolved] == [asked]


@pytest.mark.parametrize(
    ("flat", "reads"),
    [
        ({"flat": True}, [["Sqz", 20], ["Sol Ring", 90]]),
        ({"flat": True}, [["Qzxvbnmlkjhgfdsaqwertyui", 95], ["Sol Ring", 60]]),
        ({"flat": True}, [["", 0], ["", 0], ["Sol Ring", 90]]),
    ],
    ids=[
        "a-shaky-upright-read-is-tried-upside-down",
        "a-run-of-24-letters-is-texture-not-a-name",
        "no-name-either-way-up-is-read-again-without-the-edges",
    ],
)
def test_a_card_read_badly_at_first_is_still_named(opened: Any, flat: dict, reads: list) -> None:
    page = opened()
    page.evaluate("(r) => { window.__titles = r; }", reads)
    page.evaluate(SCAN, flat)
    assert [r["name"] for r in page.resolved] == ["Sol Ring"]


def test_a_sideways_outline_with_no_name_falls_back_to_the_plain_crop(opened: Any) -> None:
    page = opened()
    page.evaluate(
        """() => { window.__titleFn = (c) => c.width < 300
  ? {text: 'Sol Ring', confidence: 95, words: []} : {text: '', confidence: 0, words: []}; }"""
    )
    page.evaluate(SCAN, {"flat": True, "sideways": True, "plain": True})
    assert [r["name"] for r in page.resolved] == ["Sol Ring"]


def test_a_blurred_picture_that_reads_well_is_not_held_up(opened: Any) -> None:
    page = opened()
    page.evaluate(SCAN, {"flat": True, "fill": "#888"})
    assert page.locator("#result h3").inner_text() == LONG["name"]
    assert "blurred" not in page.locator("#cam-status").inner_text()


def test_a_few_sharp_letters_on_plain_paper_count_as_sharp(opened: Any) -> None:
    page = opened()
    sharp, soft = page.evaluate(
        """() => [0, 6].map((blur) => {
  const c = document.createElement('canvas'); c.width = 400; c.height = 96;
  const x = c.getContext('2d'); x.fillStyle = '#fff'; x.fillRect(0, 0, 400, 96);
  x.filter = 'blur(' + blur + 'px)'; x.fillStyle = '#000';
  for (let i = 0; i < 10; i++) x.fillRect(20 + i * 36, 0, 8, 96);
  return window.__scan.sharpnessOf(c);
})"""
    )
    assert sharp > 200
    assert soft < sharp / 4


def test_a_failed_read_of_the_info_line_leaves_the_title_read_to_decide(opened: Any) -> None:
    page = opened()
    page.evaluate("() => { window.__infoFails = true; }")
    page.evaluate(SCAN, {"info": True})
    assert page.locator("#result h3").inner_text() == LONG["name"]


@pytest.mark.parametrize(("side", "foil"), [(16, True), (4, False)], ids=["a-heavy-star", "a-light-dot"])
def test_foil_is_judged_from_the_ink_between_set_and_language(opened: Any, side: int, foil: bool) -> None:
    page = opened()
    parsed = page.evaluate(
        """(side) => {
  const c = document.createElement('canvas'); c.width = 100; c.height = 40;
  const x = c.getContext('2d'); x.fillStyle = '#fff'; x.fillRect(0, 0, 100, 40);
  x.fillStyle = '#000'; x.fillRect(55 - side / 2, 20 - side / 2, side, side);
  const words = [{text: 'M15', bbox: {x0: 0, y0: 10, x1: 40, y1: 30}},
    {text: 'EN', bbox: {x0: 70, y0: 10, x1: 100, y1: 30}}];
  return window.__scan.parseInfoLine('123/264 C\\nM15 x EN', words, c);
}""",
        side,
    )
    assert parsed["set"] == "m15"
    assert parsed["foil"] is foil


@pytest.mark.parametrize(
    ("name", "mime", "heic"),
    [
        ("IMG_1.HEIC", "application/octet-stream", True),
        ("photo", "image/heif", True),
        ("IMG_1.jpg", "image/jpeg", False),
    ],
    ids=["heic-by-name-without-a-type", "heif-by-type", "a-broken-jpeg"],
)
def test_a_heic_photo_that_will_not_open_is_named(opened: Any, name: str, mime: str, heic: bool) -> None:
    page = opened()
    page.set_input_files("#photo-file", {"name": name, "mimeType": mime, "buffer": b"not a picture"})
    page.wait_for_function("() => /picture|photo/i.test(document.querySelector('#cam-status').textContent)")
    assert ("HEIC" in page.locator("#cam-status").inner_text()) is heic


def test_the_same_text_is_looked_up_once_though_the_art_hash_differs(opened: Any) -> None:
    page = opened()
    page.evaluate(
        """() => { let n = 0; window.ScanArt.hashCard = () => String(++n).padStart(16, '0');
  window.__scan.state.continuous = true; }"""
    )
    page.evaluate(SCAN, {"flat": True})
    page.evaluate(SCAN, {"flat": True})
    assert len(page.resolved) == 1


def seen(confidence: int = 95, *, guide: bool = False) -> dict:
    return {
        "card": LONG,
        "status": "printing",
        "quantity": 1,
        "ocr": {"text": "Sol Ring", "confidence": confidence, "guide": guide},
    }


COUNT = "() => window.__scan.state.items.reduce((n, i) => n + i.quantity, 0)"


def test_a_read_of_the_dashed_box_without_an_outline_is_never_certain(opened: Any) -> None:
    page = opened()
    tiers = page.evaluate(
        "(r) => Promise.all(r.map((x) => window.__scan.tierOf(x)))", [seen(), seen(guide=True)]
    )
    assert tiers == ["certain", "unsure"]


def test_an_unsure_frame_does_not_let_the_added_card_be_added_again(opened: Any) -> None:
    page = opened()
    page.evaluate("(r) => window.__scan.handleContinuous(r, '')", seen())
    page.evaluate("(r) => window.__scan.handleContinuous(r, '')", seen(40))
    page.evaluate("(r) => window.__scan.handleContinuous(r, '')", seen())
    assert page.evaluate(COUNT) == 1


def test_frames_without_an_outline_count_only_when_they_come_in_a_row(opened: Any) -> None:
    page = opened()
    page.evaluate("(r) => window.__scan.handleContinuous(r, '')", seen())
    for _ in range(2):
        page.evaluate("() => { window.__scan.noCardFrame(); window.__scan.noCardFrame(); }")
        page.evaluate("(r) => window.__scan.handleContinuous(r, '')", seen())
    assert page.evaluate(COUNT) == 1
    page.evaluate("() => { for (let i = 0; i < 3; i++) window.__scan.noCardFrame(); }")
    page.evaluate("(r) => window.__scan.handleContinuous(r, '')", seen())
    assert page.evaluate(COUNT) == 2


def test_continuous_scanning_rests_between_frames_so_the_preview_stays_smooth(opened: Any) -> None:
    page = opened()
    page.wait_for_function("() => (document.querySelector('#camera video') || {}).videoWidth > 0")
    page.evaluate(
        """() => { window.__frames = [];
  const flash = document.querySelector('#flash');
  new MutationObserver(() => { if (flash.classList.contains('on')) window.__frames.push(performance.now()); })
    .observe(flash, {attributes: true});
  window.__scan.startContinuous(); }"""
    )
    page.wait_for_function("() => window.__frames.length >= 3", timeout=20_000)
    frames = page.evaluate("() => { window.__scan.stopContinuous(); return window.__frames; }")
    assert min(b - a for a, b in zip(frames, frames[1:], strict=False)) >= 400


def test_a_tapped_printing_takes_the_foil_switchs_setting_and_its_tile_holds_it_all(opened: Any) -> None:
    page = opened()
    page.evaluate(SCAN, {})
    page.locator("#result .printings").click()
    tiles = page.locator("#picker .tile")
    tiles.nth(1).wait_for()
    settled(page)
    for i in range(2):
        outer = tiles.nth(i).bounding_box()
        for part in (".pic", ".setcode", ".setname", ".fin"):
            inner = tiles.nth(i).locator(part).bounding_box()
            assert inner["y"] >= outer["y"] and inner["y"] + inner["height"] <= outer["y"] + outer["height"]
    page.locator("#picker").get_by_role("button", name="Foil", exact=True).click()
    tiles.nth(1).click()
    assert page.evaluate("() => window.__scan.state.pending.card.set") == "frc"
    assert page.evaluate("() => window.__scan.state.pending.foil") is True


def test_the_cards_facts_never_leave_a_dot_at_a_lines_end_or_scroll_sideways(opened: Any) -> None:
    page = opened(width=344)
    styled(page, "html{font-size:200%}")
    page.evaluate(SCAN, {})
    page.locator("#result h3").wait_for()
    out = page.evaluate(
        """() => {
  const meta = document.querySelector('#result .meta');
  const facts = [...meta.children].find((e) => e.textContent.includes('Commander Legends Forever'));
  const bad = []; let dots = 0;
  for (let width = 90; width <= 600; width += 3) {
    facts.style.width = width + 'px';
    const chars = [];
    const walk = document.createTreeWalker(facts, NodeFilter.SHOW_TEXT);
    for (let node = walk.nextNode(); node; node = walk.nextNode()) {
      for (let i = 0; i < node.length; i++) {
        if (!node.data[i].trim()) continue;
        const r = document.createRange(); r.setStart(node, i); r.setEnd(node, i + 1);
        const b = r.getBoundingClientRect(); chars.push({c: node.data[i], y: Math.round(b.top), x: b.left});
      }
    }
    chars.forEach((ch) => {
      if (ch.c !== '·') return;
      const line = chars.filter((o) => Math.abs(o.y - ch.y) < 4).map((o) => o.x);
      if (ch.x >= Math.max(...line) || ch.x <= Math.min(...line)) bad.push(width);
    });
    if (facts.scrollWidth > facts.clientWidth + 1) bad.push(width);
  }
  facts.style.width = '900px';
  [...facts.querySelectorAll('*')].forEach((e) => {
    if (getComputedStyle(e, '::before').content.includes('·')) dots++;
  });
  dots += facts.textContent.split('·').length - 1;
  return {bad, dots, page: document.documentElement.scrollWidth - innerWidth};
}"""
    )
    assert out["bad"] == []
    assert out["dots"] == 1
    assert out["page"] <= 0


def capabilities(found: dict) -> str:
    return f"MediaStreamTrack.prototype.getCapabilities = () => ({json.dumps(found)});"


@pytest.mark.parametrize(("torch", "shown"), [(False, False), (True, True)], ids=["no-torch", "a-torch"])
def test_flash_is_offered_only_where_the_browser_has_a_torch(opened: Any, torch: bool, shown: bool) -> None:
    page = opened(OCR + capabilities({"torch": True} if torch else {}))
    page.wait_for_function("() => window.__scan.state.stream")
    page.wait_for_function("() => document.querySelector('#cam-ctl')")
    assert page.locator("#torch").is_visible() is shown


@pytest.mark.parametrize(
    ("found", "sliders"),
    [
        ({"exposureCompensation": {"min": -2, "max": 2, "step": 0.5}}, 1),
        ({"exposureCompensation": {"min": 0, "max": 0}}, 0),
        ({"exposureCompensation": True}, 0),
        ({}, 0),
    ],
    ids=["a-real-range", "an-empty-range", "not-a-range", "no-such-control"],
)
def test_brightness_is_offered_only_for_a_usable_range(opened: Any, found: dict, sliders: int) -> None:
    page = opened(OCR + capabilities(found))
    page.wait_for_function("() => window.__scan.state.stream")
    page.wait_for_function("() => document.querySelector('#cam-ctl')")
    assert page.get_by_role("slider", name="Brightness").count() == sliders
    ranges = page.evaluate("() => window.__scan.cameraRanges()")
    assert bool(ranges["exposureCompensation"]) is bool(sliders)
