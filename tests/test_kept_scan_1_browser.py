from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager

import pytest

from .test_kept_scan_geometry_browser import gateway  # noqa: F401
from .test_scan_browser import Server, _chromium_path
from .waits import frame, open_page, poll, settled, sized

pytest.importorskip("playwright")

PHONE = (412, 915)
SLIDERS = """
MediaStreamTrack.prototype.getCapabilities = () => ({exposureCompensation: {min: -2, max: 2, step: 0.1}});
"""
QUIET_OCR = "window.__scanOcrOverride = async () => ({text: '', confidence: 0, words: []});"


@pytest.fixture(scope="module")
def browser() -> Iterator:
    from playwright.sync_api import sync_playwright

    exe = _chromium_path()
    if exe == "missing":
        pytest.skip("no Chromium available for Playwright")
    with sync_playwright() as p:
        b = p.chromium.launch(
            executable_path=exe,
            args=["--no-sandbox", "--use-fake-device-for-media-stream", "--use-fake-ui-for-media-stream"],
        )
        yield b
        b.close()


@contextmanager
def scan_page(
    browser,
    gateway: Server,  # noqa: F811
    size: tuple[int, int] = PHONE,
    text: int = 100,
    init: str = "",
) -> Iterator:
    phone = size[0] < 700
    ctx = browser.new_context(
        viewport={"width": size[0], "height": size[1]},
        is_mobile=phone,
        has_touch=phone,
        reduced_motion="reduce",
    )
    try:
        ctx.add_cookies([{"name": "mtg_session", "value": gateway.sign_in("user-look"), "url": gateway.base}])
        ctx.grant_permissions(["camera"])
        ctx.add_init_script(QUIET_OCR + init)
        page = ctx.new_page()
        open_page(page, f"{gateway.base}/scan", idle=False)
        page.wait_for_function("() => document.querySelector('video') && window.__scan.state.stream")
        if text != 100:
            page.evaluate(
                sized("(t) => document.documentElement.style.setProperty('font-size', t + '%', 'important')"),
                text,
            )
        settled(page)
        yield page
    finally:
        ctx.close()


def card(**extra: object) -> dict:
    return {
        "name": "Sol Ring",
        "scryfall_id": "sol-ring-look",
        "oracle_id": "o-look",
        "set": "cmr",
        "set_name": "Commander Legends",
        "collector_number": "472",
        "finishes": ["nonfoil", "foil"],
        "type_line": "Artifact",
        "prices": {"usd": "1234.00"},
        **extra,
    }


def show_result(page, **extra: object) -> None:
    page.evaluate(
        "(c) => { window.__scan.state.pending = {status: 'exact', quantity: 1, card: c};"
        " window.__scan.showTab('camera'); }",
        card(**extra),
    )
    page.locator("#result h3").wait_for()
    frame(page)


def box(page, selector: str) -> dict:
    return page.locator(selector).first.evaluate(
        "(e) => { const r = e.getBoundingClientRect();"
        " return {left: r.left, top: r.top, right: r.right, bottom: r.bottom,"
        " width: r.width, height: r.height}; }"
    )


FOREIGN_COLOURS = """() => {
  const mine = 'rgb(1, 2, 3)', bad = [];
  const clear = (c) => c === 'transparent' || /rgba\\(.*, 0\\)$/.test(c);
  const check = (e, what, c) => {
    if (c !== mine && !clear(c)) bad.push(e.tagName + '.' + e.className + ' ' + what + ' ' + c);
  };
  for (const e of document.querySelectorAll('.scan, .scan *')) {
    if (e.closest('svg') || !e.getClientRects().length) continue;
    const s = getComputedStyle(e);
    if ([...e.childNodes].some((n) => n.nodeType === 3 && n.textContent.trim())) check(e, 'text', s.color);
    check(e, 'fill', s.backgroundColor);
    for (const side of ['Top', 'Right', 'Bottom', 'Left'])
      if (parseFloat(s['border' + side + 'Width']) && s['border' + side + 'Style'] !== 'none')
        check(e, 'edge', s['border' + side + 'Color']);
  }
  return bad;
}"""

ONE_THEME_COLOUR = """() => {
  const style = document.createElement('style');
  style.textContent = '*{transition:none !important}';
  document.head.append(style);
  const root = getComputedStyle(document.documentElement);
  const names = [...root].filter((p) => p.startsWith('--')
    && CSS.supports('color', root.getPropertyValue(p).trim()));
  for (const el of [document.documentElement, document.body])
    for (const n of names) el.style.setProperty(n, 'rgb(1, 2, 3)', 'important');
  return names.length;
}"""


def test_every_colour_on_the_scan_page_follows_the_site_theme(browser, gateway: Server) -> None:  # noqa: F811
    with scan_page(browser, gateway) as page:
        page.evaluate("(c) => window.__scan.addItem({card: c, status: 'exact'}, 1)", card())
        show_result(page)
        assert page.evaluate(ONE_THEME_COLOUR) > 10
        assert page.locator(".scan .muted").count()
        for tab in ("camera", "type", "list", "sessions"):
            page.evaluate("(t) => window.__scan.showTab(t)", tab)
            frame(page)
            assert page.evaluate(FOREIGN_COLOURS) == [], tab


def test_no_tab_name_spills_out_of_its_tab_at_large_text(browser, gateway: Server) -> None:  # noqa: F811
    with scan_page(browser, gateway, size=(344, 800), text=200) as page:
        spilled = page.evaluate(
            "() => [...document.querySelectorAll('.scan .tabs > button')]"
            ".filter((b) => b.scrollWidth > b.clientWidth + 1).map((b) => b.textContent)"
        )
        assert spilled == []


def _luminance(colour: str) -> float:
    parts = [float(v) / 255 for v in colour[colour.index("(") + 1 : colour.index(")")].split(",")[:3]]
    lin = [v / 12.92 if v <= 0.04045 else ((v + 0.055) / 1.055) ** 2.4 for v in parts]
    return 0.2126 * lin[0] + 0.7152 * lin[1] + 0.0722 * lin[2]


def _contrast(a: str, b: str) -> float:
    hi, lo = sorted((_luminance(a), _luminance(b)), reverse=True)
    return (hi + 0.05) / (lo + 0.05)


def test_an_empty_lists_count_still_stands_out_on_the_chosen_tab(browser, gateway: Server) -> None:  # noqa: F811
    with scan_page(browser, gateway) as page:
        page.get_by_role("tab", name="List").click()
        settled(page)
        assert page.locator("#list-badge").text_content() == "0"
        tab, fill, shadow = page.evaluate(
            "() => { const b = document.querySelector('#list-badge');"
            " return [getComputedStyle(b.parentElement).backgroundColor,"
            " getComputedStyle(b).backgroundColor, getComputedStyle(b).boxShadow]; }"
        )
        edge = [shadow[: shadow.index(")") + 1]] if shadow != "none" else []
        assert max(_contrast(c, tab) for c in [fill, *edge]) >= 2, (tab, fill, shadow)


def test_on_a_narrow_row_neither_toggle_is_left_alone_on_a_line(browser, gateway: Server) -> None:  # noqa: F811
    with scan_page(browser, gateway, text=200) as page:
        field, foil, auto = (box(page, s) for s in (".setbox", "#foil-switch", "#auto-switch"))
        assert field["bottom"] <= foil["top"]
        assert abs(foil["top"] - auto["top"]) < 2
        assert abs(foil["width"] - auto["width"]) < 2


def test_a_narrow_capture_bar_keeps_the_words_photo_and_type(browser, gateway: Server) -> None:  # noqa: F811
    with scan_page(browser, gateway, text=200) as page:
        shutter = box(page, "#shutter")
        for n in (1, 3):
            button = page.locator(f".controls > :nth-child({n})")
            word = button.locator("span")
            assert word.is_visible()
            inside = word.evaluate(
                "(w) => { const r = w.getBoundingClientRect(), b = w.parentElement.getBoundingClientRect();"
                " return r.left >= b.left - 1 && r.right <= b.right + 1; }"
            )
            assert inside, word.text_content()
            assert box(page, f".controls > :nth-child({n})")["top"] >= shutter["bottom"]


def without_the_intro(page) -> None:
    page.evaluate(
        "() => { document.querySelector('#intro').remove();"
        " document.querySelector('#scan-first')?.remove(); window.scrollTo(0, 0); }"
    )
    frame(page)


def test_on_a_tall_phone_the_camera_slider_fits_above_the_capture_bar(
    browser,
    gateway: Server,  # noqa: F811
) -> None:
    with scan_page(browser, gateway, size=(390, 844), init=SLIDERS) as page:
        page.locator("#cam-ctl input[type=range]").wait_for()
        without_the_intro(page)
        assert box(page, "#cam-ctl")["bottom"] <= box(page, ".controls")["top"]


def test_while_auto_scanning_the_undo_toast_stays_clear_of_the_capture_bar(
    browser,
    gateway: Server,  # noqa: F811
) -> None:
    with scan_page(browser, gateway, size=(390, 844)) as page:
        page.locator("#auto-switch").click()
        without_the_intro(page)
        page.evaluate(
            "() => document.dispatchEvent(new CustomEvent('scan:auto-added',"
            " {detail: {name: 'Sol Ring', total: 1}}))"
        )
        page.locator("#auto-toast .undo").wait_for()
        frame(page)
        assert box(page, "#auto-toast")["bottom"] <= box(page, ".controls")["top"]


@pytest.mark.parametrize(
    "picture", ["/scan/static/icon-192.png", "/no-such-picture.png"], ids=["loaded", "failed"]
)
def test_the_results_picture_leaves_two_thirds_of_the_card_to_the_name(
    browser,
    gateway: Server,  # noqa: F811
    picture: str,
) -> None:
    with scan_page(browser, gateway, size=(344, 800), text=200) as page:
        show_result(page, image_small=gateway.base + picture)
        shown = ".result > .img-fallback" if "no-such" in picture else ".result > img"
        page.wait_for_function(
            "(s) => { const e = document.querySelector(s); return e && (!e.complete === false"
            " || e.tagName === 'SPAN'); }",
            arg=shown,
        )
        assert box(page, shown)["width"] <= box(page, ".result")["width"] / 3
        words = page.evaluate(
            "(s) => { const r = document.createRange(); r.selectNodeContents(document.querySelector(s));"
            " return r.getBoundingClientRect().width; }",
            shown,
        )
        assert words == 0


def add_many(page) -> None:
    page.evaluate(
        "(c) => { window.__scan.addItem({card: c, status: 'exact'}, 888);"
        " window.__scan.addItem({card: {...c, scryfall_id: 'none', prices: {}}, status: 'exact'}, 88); }",
        card(),
    )
    page.locator("#scan-tally").wait_for()
    frame(page)


def test_the_running_count_ends_above_the_name_box_on_a_small_viewfinder(
    browser,
    gateway: Server,  # noqa: F811
) -> None:
    with scan_page(browser, gateway, size=(344, 700), text=200) as page:
        add_many(page)
        count, name = box(page, "#scan-tally"), box(page, "#scan-guide .title")
        assert count["bottom"] <= name["top"], (count, name)


def test_the_running_count_shows_all_its_words(browser, gateway: Server) -> None:  # noqa: F811
    with scan_page(browser, gateway, size=(344, 800), text=200) as page:
        add_many(page)
        over = page.locator("#scan-tally").evaluate(
            "(e) => [e.scrollWidth - e.clientWidth, e.scrollHeight - e.clientHeight]"
        )
        assert max(over) <= 1, over


def test_scan_area_keeps_its_word_unless_the_viewfinder_is_narrower_than_the_button(
    browser,
    gateway: Server,  # noqa: F811
) -> None:
    with scan_page(browser, gateway, size=(390, 640)) as page:
        assert box(page, "#camera")["width"] > 2 * box(page, "#area-btn")["width"]
        assert page.locator("#area-btn .lbl").is_visible()
    with scan_page(browser, gateway, size=(280, 420), text=200) as page:
        assert not page.locator("#area-btn .lbl").is_visible()
        button = box(page, "#area-btn")
        assert abs(button["width"] - button["height"]) < 1 and button["width"] >= 44, button


@pytest.mark.parametrize(
    ("size", "text"),
    [((344, 800), 100), ((344, 800), 200), ((1280, 700), 200)],
    ids=["phone", "phone-large-text", "desktop-large-text"],
)
def test_the_card_name_boxs_label_is_never_cut_off(
    browser,
    gateway: Server,  # noqa: F811
    size: tuple[int, int],
    text: int,
) -> None:
    with scan_page(browser, gateway, size=size, text=text) as page:
        needed, room, inside = page.locator("#scan-guide .title").evaluate(
            """(t) => {
              const s = getComputedStyle(t, '::after'), probe = document.createElement('span');
              probe.textContent = s.content.slice(1, -1);
              probe.style.cssText = 'position:absolute;width:min-content';
              for (const p of ['font', 'letterSpacing', 'textTransform']) probe.style[p] = s[p];
              document.body.append(probe);
              const w = probe.getBoundingClientRect().width;
              probe.remove();
              const top = parseFloat(s.top), end = t.offsetTop + top + parseFloat(s.height);
              return [w, t.clientWidth, top >= t.clientHeight && end <= t.parentElement.clientHeight];
            }"""
        )
        assert needed <= room + 1, (needed, room)
        assert inside, "the label is under the dashed box and inside the frame"


def test_with_a_match_to_confirm_the_preview_shrinks_without_changing_shape(
    browser,
    gateway: Server,  # noqa: F811
) -> None:
    with scan_page(browser, gateway) as page:
        before = box(page, "#camera")
        show_result(page)
        after = box(page, "#camera")
        assert after["height"] < before["height"]
        assert after["width"] / after["height"] == pytest.approx(3 / 4, abs=0.01)
        assert box(page, "#scan-guide")["width"] / after["width"] == pytest.approx(0.4, abs=0.01)


TILES = (
    "() => [...document.querySelectorAll('.tiles .tile')].map((t) => { const r = t.getBoundingClientRect(),"
    " p = t.querySelector('.pic').getBoundingClientRect();"
    " return [r.left, r.top, r.right, r.bottom, p.width, p.height]; })"
)


@contextmanager
def picker(browser, gateway: Server, held: list) -> Iterator:  # noqa: F811
    prints = [
        card(
            scryfall_id=f"p{n}",
            collector_number=str(n),
            image_small=f"{gateway.base}/card-pictures/{n}.png",
            released_at="2021-01-01",
        )
        for n in range(40)
    ]
    with scan_page(browser, gateway) as page:
        page.route("**/card-pictures/**", lambda r: held.append(r))
        page.route("**/scan/api/prints*", lambda r: r.fulfill(json={"ok": True, "cards": prints}))
        page.evaluate("(c) => { window.__scan.openPicker({card: c}); }", card())
        page.locator(".tiles .tile").nth(39).wait_for()
        frame(page)
        yield page


def test_printing_tiles_never_overlap_one_another(browser, gateway: Server) -> None:  # noqa: F811
    with picker(browser, gateway, []) as page:
        pictures = page.evaluate(
            "() => [...document.querySelectorAll('.tiles .pic')].map((p) => {"
            " const r = p.getBoundingClientRect(); return [r.left, r.top, r.right, r.bottom]; })"
        )
        overlapping = [
            (i, j)
            for i, a in enumerate(pictures)
            for j, b in enumerate(pictures[:i])
            if a[0] < b[2] - 1 and b[0] < a[2] - 1 and a[1] < b[3] - 1 and b[1] < a[3] - 1
        ]
        assert len(pictures) == 40
        assert overlapping == []


def test_a_printing_tile_is_card_shaped_and_no_bigger_once_its_picture_arrives(
    browser,
    gateway: Server,  # noqa: F811
) -> None:
    from pathlib import Path

    from mtg_gateway.scan import routes

    png = (Path(routes.__file__).parent / "static" / "icon-192.png").read_bytes()
    held: list = []
    with picker(browser, gateway, held) as page:
        before = page.evaluate(TILES)[0]
        poll(page, lambda: held)
        held[0].fulfill(body=png, content_type="image/png")
        page.wait_for_function("() => document.querySelector('.tiles img').complete")
        frame(page)
        after = page.evaluate(TILES)[0]
        assert before[5] / before[4] == pytest.approx(88 / 63, abs=0.03)
        assert after == pytest.approx(before, abs=1)
