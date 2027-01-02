from __future__ import annotations

import pytest

from .test_row_menus_browser import FOLDER, browser, pick, rows
from .test_viewer_menus_printings_browser import at, grow
from .waits import redrawn, resize, settled, sized, still

pytest.importorskip("playwright")

__all__ = ["browser", "rows"]

PHONE = {"has_touch": True, "is_mobile": True}
TWICE = sized("() => { document.documentElement.style.fontSize = '200%'; }")
OPEN = ".mtgbox[role=dialog]:not([hidden])"
SAMPLE = """([body, acts]) => { const b = window.MtgBox, d = document.createElement('div');
  d.innerHTML = body;
  b.open({ title: 'Sample', body: d.children.length === 1 ? d.firstChild : d,
    actions: acts.map((w, i) => b.button(w, i === acts.length - 1 ? 'primary' : 'btn', null)) }); }"""


@pytest.fixture(autouse=True)
def without_waiting(rows) -> None:
    rows[0].app.state.gateway.archidekt.pacer.max_per_minute = 0


def _sample(page, body: str, *acts: str) -> None:
    page.evaluate(SAMPLE, [body, list(acts)])
    redrawn(page)


def _edges(page, where: str) -> list[dict]:
    return page.evaluate(
        """(s) => [...document.querySelectorAll(s)].filter((e) => e.getClientRects().length)
          .map((e) => e.getBoundingClientRect())
          .map((r) => ({ left: r.left, top: r.top, right: r.right, bottom: r.bottom, width: r.width }))""",
        where,
    )


@pytest.mark.parametrize("width", [673, 720, 800])
def test_the_new_deck_box_ends_inside_a_row_when_it_goes_on(browser, rows, width: int) -> None:
    with at(browser, rows, "/decks", width, 860, **PHONE) as page:
        page.evaluate(TWICE)
        page.locator("a[href='/decks/new']").first.click()
        page.locator(OPEN).wait_for()
        settled(page)
        redrawn(page)
        cut = page.evaluate(
            """(s) => { const b = document.querySelector(s + ' .body');
              const end = b.getBoundingClientRect().bottom;
              if (b.scrollHeight <= b.clientHeight + 1) return true;
              return [...b.querySelectorAll('label, input, select, .msel-btn, textarea, p, button')]
                .filter((e) => e.getClientRects().length).map((e) => e.getBoundingClientRect())
                .some((r) => r.height && r.top < end - 4 && r.bottom > end + 2); }""",
            OPEN,
        )
        assert cut


def test_five_lines_are_left_to_scroll_or_the_whole_box_does(browser, rows) -> None:
    with at(browser, rows, "/decks", 412, 600, **PHONE) as page:
        page.evaluate(TWICE)
        words = "<div>" + "<p>Words of a box.</p>" * 30 + "</div>"
        _sample(page, words, "One", "Two", "Three", "Four", "Five")
        seen = []
        for height in range(600, 900, 20):
            resize(page, {"width": 412, "height": height})
            redrawn(page)
            seen.append(
                page.evaluate(
                    """(s) => { const p = document.querySelector(s), b = p.querySelector('.body');
                      const line = parseFloat(getComputedStyle(b).lineHeight);
                      return p.classList.contains('flow') || b.clientHeight / line >= 4.9; }""",
                    OPEN,
                )
            )
        assert all(seen), seen


@pytest.mark.parametrize("height", [900, 915, 940])
def test_the_help_box_leaves_five_lines_in_the_app(browser, rows, height: int) -> None:
    with at(browser, rows, "/decks/42/help", 412, height, **PHONE) as page:
        grow(page)
        still(page)
        assert page.evaluate(
            """(s) => { const p = document.querySelector(s), b = p.querySelector('.body');
              const line = parseFloat(getComputedStyle(b).lineHeight);
              return p.classList.contains('flow') || b.scrollHeight <= b.clientHeight + 1 ||
                b.clientHeight / line >= 4.9; }""",
            OPEN,
        )


def test_the_ring_round_the_x_of_the_filters_sheet_stays_on_the_screen(browser, rows) -> None:
    with at(browser, rows, "/collection?view=grid", 360, 780, **PHONE) as page:
        page.locator(".fbtn.sp-open").first.focus()
        page.keyboard.press("Enter")
        redrawn(page)
        reach = page.locator(".sp-sheet-head .close").evaluate(
            """(e) => { const s = getComputedStyle(e);
              const r = e.getBoundingClientRect();
              return r.right + parseFloat(s.outlineOffset) + parseFloat(s.outlineWidth); }"""
        )
        assert reach <= 360.5, reach


@pytest.mark.parametrize("kind", ["", "stack"])
def test_a_note_keeps_its_gap_over_a_hidden_line(browser, rows, kind: str) -> None:
    with at(browser, rows, "/decks") as page:
        field = "<div class='field'><label>Why</label><textarea></textarea></div>"
        gaps = []
        for hidden in ("", "<p hidden>A custom card is reported.</p>"):
            _sample(
                page,
                f"<div class='{kind}'>{field}{hidden}<p class='note'>Your assistant can help.</p></div>",
                "Cancel",
                "Send",
            )
            (area,), (note,) = _edges(page, f"{OPEN} .field"), _edges(page, f"{OPEN} .note")
            gaps.append(note["top"] - area["bottom"])
            page.keyboard.press("Escape")
            page.locator(OPEN).wait_for(state="detached")
        assert abs(gaps[0] - gaps[1]) <= 1, gaps


@pytest.mark.parametrize("width", [600, 720, 884])
def test_a_main_button_left_alone_on_its_row_fills_it(browser, rows, width: int) -> None:
    with at(browser, rows, "/decks", width, 800, **PHONE) as page:
        _sample(page, "<div><p>Words.</p></div>", "Remove from binder and lists", "Cancel", "Save")
        edges = _edges(page, f"{OPEN} .acts button")
        save = edges[-1]
        beside = [e for e in edges[:-1] if abs(e["top"] - save["top"]) <= 1]
        room = page.locator(f"{OPEN} .acts").evaluate("(e) => e.clientWidth")
        assert beside or save["width"] >= room - 2, (edges, room)


def test_a_list_in_a_box_has_the_line_height_of_its_text(browser, rows) -> None:
    with at(browser, rows, "/decks") as page:
        _sample(page, "<div><p>Words.</p><ul><li>A row</li></ul></div>", "Close")
        high = [
            page.locator(f"{OPEN} .body {tag}").evaluate("(e) => parseFloat(getComputedStyle(e).lineHeight)")
            for tag in ("p", "li")
        ]
        assert abs(high[0] - high[1]) <= 0.5, high


@pytest.mark.parametrize("width", [600, 720, 884])
def test_the_two_tools_of_the_alerts_box_are_equally_wide(browser, rows, width: int) -> None:
    from .test_alerts_center_browser import _alerts

    _alerts(rows[0])
    with at(browser, rows, "/decks", width, 900, **PHONE) as page:
        page.locator("[data-bell]:visible").first.click()
        page.locator(".mtgbox.al-box .al-row").first.wait_for()
        grow(page)
        tools = _edges(page, ".mtgbox .al-boxacts button")
        assert len(tools) == 2 and abs(tools[0]["width"] - tools[1]["width"]) <= 1, tools


def test_the_fields_of_a_price_alert_stand_as_in_its_sister_box(browser, rows) -> None:
    with at(browser, rows, "/watchlist", 600, 900) as page:
        page.locator(".tr[id^='wr-'] .wcard").first.click(button="right")
        page.get_by_role("menuitem", name="Price alert…").click()
        page.locator("#wx-alert-box-f").wait_for()
        steps = [e["top"] for e in _edges(page, "#wx-alert-box-f .field")]
        page.keyboard.press("Escape")
        page.evaluate("() => window.MtgBox.openElement(document.getElementById('w-alerts'))")
        redrawn(page)
        sister = [e["top"] for e in _edges(page, "#w-alerts .field")]
        one = [round(b - a) for a, b in zip(steps, steps[1:], strict=False)]
        two = [round(b - a) for a, b in zip(sister, sister[1:], strict=False)]
        assert one and two and max(one) - min(two) <= 3, (one, two)


def test_the_fade_of_a_sheet_reaches_its_edge(browser, rows) -> None:
    with at(browser, rows, "/decks", 360, 640, **PHONE) as page:
        got = page.evaluate(
            """() => { const l = document.createElement('ul');
              l.className = 'msel-list sheet more-end more-start';
              l.innerHTML = '<li>Row</li>'.repeat(40); document.body.append(l);
              const s = getComputedStyle(l), a = getComputedStyle(l, '::after');
              const b = getComputedStyle(l, '::before');
              return [parseFloat(s.paddingBottom) + parseFloat(a.bottom),
                parseFloat(s.paddingTop) + parseFloat(b.top)]; }"""
        )
        assert max(abs(v) for v in got) <= 0.6, got


@pytest.mark.parametrize("width", [1068, 1280])
def test_short_filters_share_a_line_at_large_text(browser, rows, width: int) -> None:
    with at(browser, rows, "/search", width, 900) as page:
        grow(page)
        groups = _edges(page, ".spanel .fgrid:has(> :nth-child(4)) > .fg")
        lines = {round(g["top"]) for g in groups}
        assert len(groups) > 1 and len(lines) < len(groups), groups
        assert len(groups) == 4 and len(lines) == 2, groups


def test_the_steps_menu_ends_over_the_bottom_menu(browser, rows) -> None:
    with at(browser, rows, "/skill", 360, 780, **PHONE) as page:
        grow(page)
        page.locator("main details.dd summary").first.click()
        redrawn(page)
        still(page)
        (menu,), (bar,) = _edges(page, "main details.dd[open] > .menu"), _edges(page, ".tabbar")
        assert menu["bottom"] <= bar["top"] + 1, (menu, bar)


def test_the_choices_of_move_the_folder_look_as_in_every_box(browser, rows) -> None:
    with at(browser, rows, "/decks") as page:
        pick(page, FOLDER, "Move")
        page.locator(f"{OPEN} .tree label").first.wait_for()
        weight = page.locator(f"{OPEN} .tree label").first.evaluate("(e) => getComputedStyle(e).fontWeight")
        (title,) = _edges(page, f"{OPEN} h2")
        circles = _edges(page, f"{OPEN} .tree input[type=radio]")
        assert weight == "400" and abs(min(c["left"] for c in circles) - title["left"]) <= 2, (
            weight,
            circles[0],
            title,
        )


def test_a_tick_that_a_button_waits_for_comes_into_view(browser, rows) -> None:
    with at(browser, rows, "/decks", 360, 640, **PHONE) as page:
        words = "<p>" + "What is deleted. " * 70 + "</p>"
        tick = "<label class='check'><input type='checkbox' id='t8' required> I know</label>"
        _sample(page, f"<div>{words}{tick}</div>", "Keep it", "Delete")
        still(page)
        (row,), (body,) = _edges(page, "#t8"), _edges(page, f"{OPEN} .body")
        assert row["bottom"] <= body["bottom"] + 1, (row, body)
