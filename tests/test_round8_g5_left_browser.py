from __future__ import annotations

from typing import Any

import pytest

from mtg_gateway import collection

from .test_kept_binder_hub_browser import chromium  # noqa: F401
from .test_round8_g5_browser import _take_off, seed_binder, site  # noqa: F401
from .test_round8_g5_small import full  # noqa: F401
from .waits import frame


@pytest.mark.parametrize("how", ["lost", "refused"])
@pytest.mark.parametrize("by", ["key", "press"])
def test_after_a_failed_undo_the_focus_is_on_its_button(site: Any, how: str, by: str) -> None:  # noqa: F811
    s, at = site
    seed_binder(s, 3)
    busy = {"ok": False, "error": "unavailable", "message": "Archidekt can't be reached right now."}
    with at("/collection?view=list", 1280) as page:
        row = page.locator("ul.colllist > li[data-id]").first
        name, rid = row.locator(".name").inner_text(), int(row.get_attribute("data-id"))
        _take_off(page, rid)
        page.route(
            "**/collection/api/add**",
            lambda r: r.abort() if how == "lost" else r.fulfill(status=503, json=busy),
        )
        undo = page.locator(".toast button", has_text="Undo")
        note = page.locator("#col-notes .notice", has_text=name)
        again = note.locator("button:not([disabled])", has_text="Undo")
        for _turn in range(2):
            if by == "key":
                undo.focus()
                page.keyboard.press("Enter")
            else:
                undo.click()
            again.wait_for(timeout=20000)
            page.wait_for_function("() => document.activeElement.textContent === 'Undo'")
            assert again.evaluate("b => b === document.activeElement")
            undo = again
        page.unroute("**/collection/api/add**")
        page.keyboard.press("Enter")
        page.locator(".toast .msg", has_text=f"“{name}” is back").wait_for()


def test_a_field_picked_while_an_undo_waits_keeps_the_focus(site: Any) -> None:  # noqa: F811
    s, at = site
    seed_binder(s, 3)
    with at("/collection?view=list", 1280) as page:
        row = page.locator("ul.colllist > li[data-id]").first
        name, rid = row.locator(".name").inner_text(), int(row.get_attribute("data-id"))
        _take_off(page, rid)
        held: list[Any] = []
        no = {"ok": False, "error": "unavailable", "message": "No."}
        page.route(
            "**/collection/api/add**",
            lambda r: r.fulfill(status=503, json=no) if held else held.append(r),
        )
        page.locator(".toast button", has_text="Undo").click()
        field = page.locator("main input[type=search]").first
        field.focus()
        page.wait_for_timeout(100)
        held[0].fulfill(status=503, json=no)
        page.locator("#col-notes .notice button:not([disabled])", has_text="Undo").wait_for()
        assert name and field.evaluate("f => f === document.activeElement")


@pytest.mark.parametrize("width", [360, 1280])
def test_without_scripts_a_stopped_import_shows_its_buttons_in_their_own_order(
    chromium: Any,  # noqa: F811
    width: int,
) -> None:
    css = next(v for v in vars(collection).values() if isinstance(v, str) and ".iacts{display:flex" in v)
    strip = (
        f"<style>{css}</style><div class='notice importing' style='width:{width - 28}px'>"
        "<span class='iacts'><form><button class='btn'>Stop here and show what went in</button></form>"
        "<form><button class='btn'>Resume</button></form></span></div>"
    )
    ctx = chromium.new_context(viewport={"width": width, "height": 700}, java_script_enabled=False)
    page = ctx.new_page()
    try:
        page.set_content(strip)
        stop, resume = (page.locator("button", has_text=t).bounding_box() for t in ("Stop", "Resume"))
        assert (stop["y"], stop["x"]) < (resume["y"], resume["x"])
    finally:
        ctx.close()


def test_an_undo_that_may_have_landed_names_what_the_card_has_lost(site: Any) -> None:  # noqa: F811
    s, at = site
    seed_binder(s, 3)
    sent = {
        "ok": False,
        "error": "unavailable",
        "message": "It may be back already.",
        "may_have_changed": True,
    }
    for paid, said in ((3.5, " If it is back, it is without the price you paid."), (None, "")):
        for row in s.ark.collections["alice"].values():
            row["purchasePrice"], row["tags"] = paid, []
        with at("/collection?view=list", 1280) as page:
            row = page.locator("ul.colllist > li[data-id]").first
            _take_off(page, int(row.get_attribute("data-id")))
            page.route(
                "**/collection/api/add**",
                lambda r: r.fulfill(status=503, json=sent, headers={"X-MTG-Answered": "again"}),
            )
            page.locator(".toast button", has_text="Undo").click()
            note = page.locator("#col-notes .notice", has_text="It may be back already.")
            note.wait_for()
            assert note.locator(".nt").inner_text().strip().endswith("It may be back already." + said)


@pytest.mark.parametrize(
    ("width", "zoom", "size"), [(412, 200, "s"), (412, 250, "s"), (834, 150, "s"), (834, 250, "m")]
)
def test_a_count_of_four_digits_stays_inside_its_tile(full: Any, width: int, zoom: int, size: str) -> None:  # noqa: F811
    with full("/collection?view=grid", width, zoom=zoom) as page:
        if width == 412:
            page.set_viewport_size({"width": 430, "height": 900})
        page.evaluate(
            "s => { document.documentElement.dataset.cardSize = s;"
            " document.querySelectorAll('ul.collgrid output').forEach((o, i) => {"
            " o.textContent = ['1', '999', '1234', '88'][i % 4]; "
            " o.dataset.digits = o.textContent.length; }); }",
            size,
        )
        frame(page)
        for t in page.evaluate(
            "() => [...document.querySelectorAll('ul.collgrid > li')].map(li => { const L = li"
            ".getBoundingClientRect(), o = li.querySelector('output'), g = document.createRange();"
            " g.selectNodeContents(o); const n = g.getBoundingClientRect(), [a, b] = [...li"
            ".querySelectorAll('.ui-step button')].map(x => x.getBoundingClientRect());"
            " return {out: b.right - L.right, over: Math.max(a.right - n.left, n.right - b.left),"
            " least: Math.min(a.width, b.width), px: parseFloat(getComputedStyle(o).fontSize)}; })"
        ):
            assert t["out"] <= 1 and t["over"] <= 0.5 and t["least"] >= 44 and t["px"] >= 18, t


def test_a_changed_count_tells_its_number_of_digits(site: Any) -> None:  # noqa: F811
    s, at = site
    seed_binder(s, 3)
    for row in s.ark.collections["alice"].values():
        row["quantity"] = 999
    with at("/collection?view=grid", 1280) as page:
        out = page.locator("ul.collgrid output").first
        assert out.get_attribute("data-digits") == "3"
        page.locator("ul.collgrid button[value=inc]").first.click()
        page.locator("ul.collgrid output", has_text="1000").wait_for()
        assert out.get_attribute("data-digits") == "4"


def test_the_line_of_a_small_tile_stays_inside_it_while_cards_are_picked(full: Any) -> None:  # noqa: F811
    with full("/collection?view=grid", 412, zoom=250) as page:
        page.set_viewport_size({"width": 430, "height": 900})
        page.locator(".collection .col-select").first.evaluate("b => b.click()")
        page.locator(".collection.selecting").wait_for()
        page.evaluate(
            "() => { document.documentElement.dataset.cardSize = 's'; document.querySelectorAll("
            "'ul.collgrid .ty').forEach(t => { t.textContent = 'SLD #1074 · Moderately Played'; }); }"
        )
        frame(page)
        out = page.evaluate(
            "() => [...document.querySelectorAll('ul.collgrid > li')].map(li => { const g = document"
            ".createRange(); g.selectNodeContents(li.querySelector('.ty')); return Math.max(...[...g"
            ".getClientRects()].map(r => r.right)) - li.getBoundingClientRect().right; })"
        )
        assert max(out) <= 1, out


@pytest.mark.parametrize("by", ["key", "press"])
def test_a_failed_undo_far_down_the_page_points_to_its_message(site: Any, by: str) -> None:  # noqa: F811
    s, at = site
    seed_binder(s, 3)
    busy = {"ok": False, "error": "unavailable", "message": "Archidekt can't be reached right now."}
    with at("/collection?view=list", 1280) as page:
        page.evaluate("() => { document.querySelector('#cards').style.paddingTop = '2500px'; }")
        row = page.locator("ul.colllist > li[data-id]").first
        name, rid = row.locator(".name").inner_text(), int(row.get_attribute("data-id"))
        _take_off(page, rid)
        page.evaluate("() => scrollTo(0, 1500)")
        held: list[Any] = []
        page.route("**/collection/api/add**", held.append)
        undo = page.locator(".toast button", has_text="Undo")
        if by == "key":
            undo.focus()
            page.keyboard.press("Enter")
        else:
            undo.click()
        page.wait_for_timeout(100)
        page.evaluate("() => scrollTo(0, 1700)")
        held[0].fulfill(status=503, json=busy, headers={"X-MTG-Answered": "again"})
        show = page.locator(".toast", has_text=f"There is a message about “{name}” at the top").locator(
            "button", has_text="Show"
        )
        show.wait_for()
        assert page.evaluate("() => scrollY") >= 1700
        show.click()
        again = page.locator("#col-notes .notice button", has_text="Undo")
        assert again.evaluate("b => b === document.activeElement && b.getBoundingClientRect().top > 60")
        assert page.locator(".toast").count() == 0


def test_the_corner_message_goes_with_the_note_it_points_to(site: Any) -> None:  # noqa: F811
    s, at = site
    seed_binder(s, 3)
    busy = {"ok": False, "error": "unavailable", "message": "Archidekt can't be reached right now."}
    with at("/collection?view=list", 1280) as page:
        page.evaluate("() => { document.querySelector('#cards').style.paddingTop = '2500px'; }")
        more = page.locator("ul.colllist > li[data-id] button[value=inc]").first
        page.route(
            "**/collection/api/rows/**",
            lambda r: r.fulfill(status=503, json=busy, headers={"X-MTG-Answered": "again"}),
        )
        more.click()
        told = page.locator(".toast", has_text="There is a message about")
        told.wait_for()
        page.unroute("**/collection/api/rows/**")
        more.click()
        told.wait_for(state="detached", timeout=4000)
