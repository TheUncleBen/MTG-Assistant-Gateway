from __future__ import annotations

import time
from pathlib import Path

import pytest

from .test_card_search_filters_browser import CONTRAST
from .test_overflow_sweep_browser import MEASURE
from .test_printing_picker_browser import Server, _chromium, _page
from .waits import open_page, page_ready, resize

pytest.importorskip("playwright")

SIZES = [(344, "light"), (390, "dark"), (810, "light"), (1280, "dark")]


@pytest.fixture
def server(tmp_path: Path):
    s = Server(tmp_path)
    s.start()
    try:
        yield s
    finally:
        s.stop()


def _seed(server: Server, n: int) -> None:
    ark = server.ark
    for printing in ark._deck_printings():
        printing["options"] = ["Normal", "Foil", "Etched"]
    pks = (9003, 5011, 5007, 9005, 9008)
    for i in range(n):
        ark.next_coll_id += 1
        body = {
            "quantity": 1 if i else 3,
            "modifier": ("Normal", "Foil", "Etched")[i // 5 % 3],
            "condition": 1,
        }
        row = ark._collection_row(ark.next_coll_id, ark.printing(pks[i % 5]), body)
        row["createdAt"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() - i * 86400))
        ark.collections.setdefault("alice", {})[row["id"]] = row


def _box(page, sel: str) -> dict:
    b = page.locator(sel).first.bounding_box()
    assert b is not None, sel
    return b


@pytest.mark.parametrize("width,theme", SIZES)
def test_the_page_fits_and_its_controls_are_44px_at_every_width(
    server: Server, width: int, theme: str
) -> None:
    from playwright.sync_api import sync_playwright

    _chromium()
    sid = server.sign_in_and_link()
    _seed(server, 30)
    with sync_playwright() as p:
        browser, page, errors = _page(p, server, sid, width, theme=theme, touch=width < 900)
        for view in ("grid", "list"):
            open_page(page, f"{server.base}/collection?view={view}")
            assert page.evaluate(MEASURE) == [], (view, width)
            assert (
                page.evaluate(
                    CONTRAST,
                    ".rbar .cnt, .rbar .clr, .wdg .lab, .wdg .det, #cards .name, #cards .ty, #cards .s",
                )
                == []
            )
            minus = _box(page, "#cards form.qty button[value=dec]")
            assert minus["width"] >= 44 and minus["height"] >= 44, (view, minus)
            assert _box(page, "#cards .kebab")["height"] >= (44 if width < 900 else 36)
            assert page.locator(".rbar .size .sizeseg").is_visible() == (width >= 600)
            assert not page.locator(".rbar .clr").is_visible()
            assert page.locator(".spanel .sp-open").is_visible() == (width < 600)
            if width < 600:
                assert page.locator(".rbar .sortcw select").is_visible()
                assert not page.locator(".rbar .sortw select").is_visible()
                page.locator(".spanel .sp-open").click()
                page.locator("#sp-filters.open").wait_for()
                assert page.locator("#sp-filters .sheet-size .sizeseg").is_visible()
                assert not page.locator("#sp-filters .sp-sheet-foot .sp-clear").is_visible()
                page.locator("#sp-filters .sp-sheet-head .close").click()
                page.wait_for_function("() => !document.querySelector('#sp-filters.open')")
            assert page.locator("#cards > li[data-id]").count() == 24
        open_page(page, f"{server.base}/collection?q=Sol")
        assert page.locator(".rbar .clr").is_visible() == (width >= 600)
        if width < 600:
            page.locator(".spanel .sp-open").click()
            page.locator("#sp-filters.open").wait_for()
            assert page.locator("#sp-filters .sp-sheet-foot .sp-clear").is_visible()
        assert errors == []
        browser.close()


def test_the_stepper_removes_the_last_copy_with_undo_and_the_menu_reaches_the_details_box(
    server: Server,
) -> None:
    from playwright.sync_api import sync_playwright

    _chromium()
    sid = server.sign_in_and_link()
    _seed(server, 3)
    ark = server.ark
    ark.next_collection_tag_id += 1
    tag_id = ark.next_collection_tag_id
    tag = {"id": tag_id, "name": "trade", "color": "#1ebb6c"}
    ark.collection_tag_lists.setdefault("alice", {})[tag_id] = tag
    for row in ark.collections["alice"].values():
        if row["quantity"] == 1:
            row["tags"] = [tag_id]
    dialogs: list[str] = []
    with sync_playwright() as p:
        browser, page, errors = _page(p, server, sid, 1280)
        page.on("dialog", lambda d: (dialogs.append(d.message), d.dismiss()))
        open_page(page, f"{server.base}/collection?view=grid")
        first = page.locator("#cards > li[data-id]").last
        rid = first.get_attribute("data-id")
        first.locator("button[value=inc]").click()
        page.wait_for_function(
            f"() => document.querySelector(\"[data-id='{rid}'] output\").textContent === '4'"
        )
        assert server.ark.collections["alice"][int(rid)]["quantity"] == 4
        one = page.locator("#cards > li[data-id]").first
        one_id = one.get_attribute("data-id")
        was = dict(server.ark.collections["alice"][int(one_id)])
        was["purchasePrice"] = 2.5
        server.ark.collections["alice"][int(one_id)]["purchasePrice"] = 2.5
        one.locator("button[value=dec]").click()
        page.wait_for_function(f"() => !document.querySelector(\"[data-id='{one_id}']\")")
        assert page.locator(".mtgbox[role=dialog]:visible").count() == 0 and dialogs == []
        assert int(one_id) not in server.ark.collections["alice"]
        toast = page.locator(".toast.cards-toast[role=status]")
        toast.wait_for(timeout=3000)
        assert (
            toast.locator(".msg")
            .inner_text()
            .replace("\u00a0", " ")
            .strip()
            .endswith("” removed from your binder.")
        )
        assert page.locator("#col-count").inner_text() == "2 entries"
        toast.locator("button", has_text="Undo").click()
        page.locator(".toast.cards-toast .msg", has_text="is back in your binder.").wait_for(timeout=8000)
        assert page.locator("#cards > li[data-id]").count() == 3
        assert page.locator("#col-count").inner_text() == "3 entries"
        back = [r for r in server.ark.collections["alice"].values() if r["card"]["id"] == was["card"]["id"]]
        assert len(back) == 1 and back[0]["quantity"] == 1 and back[0]["modifier"] == was["modifier"]
        page.wait_for_function("() => !document.querySelector('#col-notes .notice.error')", timeout=3000)
        assert back[0].get("purchasePrice") in (2.5, "2.50", "2.5")
        assert back[0].get("tags") == [tag_id]
        assert "without its tags" not in toast.inner_text()
        new_id = str(back[0]["id"])
        assert page.locator(f"#cards > li[data-id='{new_id}']").count() == 1
        page.locator(f"#cards > li[data-id='{new_id}'] button[value=dec]").click()
        page.wait_for_function(f"() => !document.querySelector(\"[data-id='{new_id}']\")")
        toast = page.locator(".toast.cards-toast[role=status]")
        toast.wait_for(timeout=3000)
        assert page.locator("#col-count").inner_text() == "2 entries"
        toast.locator("button[aria-label=Dismiss]").click()
        assert (
            page.locator(".toast.cards-toast").count() == 0
            and page.locator("#col-notes .notice").count() == 0
        )
        first.locator(".kebab").click()
        menu = page.locator(".ctxmenu")
        menu.wait_for(timeout=3000)
        items = [t.strip() for t in menu.locator("[role=menuitem]").all_inner_texts()]
        assert "Details…" in items and items[-1] == "Remove from binder"
        assert menu.locator(".mqty .lbl").inner_text() == "Copies"
        menu.locator("[role=menuitem]", has_text="Details…").click()
        details = page.locator("#col-details")
        page.wait_for_function("() => !document.getElementById('col-details').hidden")
        assert details.locator("h2").inner_text() == f"Details: “{first.locator('.name').inner_text()}”"
        assert details.locator("input[name=id]").input_value() == rid
        details.locator("select[name=finish]").select_option("foil")
        details.locator("select[name=condition]").select_option("LP")
        details.locator("select[name=language]").select_option("JA")
        details.locator("button.primary", has_text="Save").click()
        page.wait_for_function(
            f"() => document.querySelector(\"[data-id='{rid}']\").getAttribute('data-fin') === 'foil'"
        )
        rec = server.ark.collections["alice"][int(rid)]
        assert rec["modifier"] == "Foil"
        assert first.locator(".pic .fin").inner_text() == "Foil" and first.locator(".pic .cond").count() == 0
        assert "Lightly Played" in first.locator(".ty").inner_text()
        assert "Japanese" in first.locator(".ty").inner_text()
        assert (
            page.locator("#col-notes .notice.ok")
            .inner_text()
            .strip()
            .endswith("”: Card details saved to your binder.")
        )
        page.wait_for_function("() => document.getElementById('col-details').hidden")
        assert errors == []
        browser.close()


def test_saving_details_updates_the_columns_of_the_list(server: Server) -> None:
    from playwright.sync_api import sync_playwright

    _chromium()
    sid = server.sign_in_and_link()
    _seed(server, 3)
    with sync_playwright() as p:
        browser, page, errors = _page(p, server, sid, 1280)
        open_page(page, f"{server.base}/collection?view=list")
        first = page.locator("#cards > li[data-id]").first
        first.locator(".kebab").click()
        page.locator(".ctxmenu [role=menuitem]", has_text="Details…").click()
        page.wait_for_function("() => !document.getElementById('col-details').hidden")
        details = page.locator("#col-details")
        details.locator("select[name=finish]").select_option("foil")
        details.locator("select[name=condition]").select_option("LP")
        details.locator("select[name=language]").select_option("JA")
        details.locator("button.primary", has_text="Save").click()
        page.wait_for_function("() => document.getElementById('col-details').hidden")
        cells = first.locator(":scope > .cel")
        assert [cells.nth(i).inner_text().strip() for i in (1, 2, 3)] == [
            "Foil",
            "Lightly Played",
            "Japanese",
        ]
        assert cells.nth(1).locator(".cl").text_content() == "Finish"
        assert errors == []
        browser.close()


def test_the_add_box_tabs_the_filter_and_load_more(server: Server) -> None:
    from playwright.sync_api import sync_playwright

    _chromium()
    sid = server.sign_in_and_link()
    _seed(server, 30)
    with sync_playwright() as p:
        browser, page, errors = _page(p, server, sid, 810, touch=True)
        open_page(page, f"{server.base}/collection?view=grid")
        page.locator("a.btn-primary[data-box-open=col-add]").click()
        box = page.locator("#col-add")
        page.wait_for_function("() => !document.getElementById('col-add').hidden")
        assert box.locator("[data-coltab=add]").get_attribute("aria-selected") == "true"
        assert box.locator("#col-addform").is_visible() and not box.locator("#col-importform").is_visible()
        assert box.locator("button.primary:visible").inner_text().strip() == "Add"
        box.locator("[data-coltab=import]").click()
        assert box.locator("#col-importform").is_visible() and not box.locator("#col-addform").is_visible()
        assert box.locator("button.primary:visible").inner_text().strip() == "Import"
        page.keyboard.press("Escape")
        page.wait_for_function("() => document.getElementById('col-add').hidden")
        page.locator(".ui-widgets a[data-box-open=col-add]").click()
        page.wait_for_function("() => !document.getElementById('col-add').hidden")
        assert box.locator("[data-coltab=import]").get_attribute("aria-selected") == "true"
        page.keyboard.press("Escape")
        page.wait_for_function("() => document.getElementById('col-add').hidden")
        page.locator("#col-q").fill("cultiv")
        shown = page.locator("#cards > li[data-id]:visible")
        assert shown.count() >= 1 and all(
            "cultivate" in n
            for n in page.locator("#cards > li[data-id]:visible").evaluate_all(
                "els => els.map(e => e.dataset.name)"
            )
        )
        page.locator("#col-q").fill("zzzz")
        page.locator(".col-nomatch").wait_for(state="visible", timeout=3000)
        page.locator("#col-q").fill("")
        page.wait_for_function(
            "() => document.querySelectorAll('#cards > li[data-id]:not([hidden])').length === 24"
        )
        more = page.locator(".loadmore [data-load-more]")
        assert more.inner_text().strip() == "Load more cards"
        assert page.locator(".loadmore p").inner_text() == "24 of 30"
        more.click()
        page.wait_for_function("() => document.querySelectorAll('#cards > li[data-id]').length === 30")
        assert page.url.endswith("/collection?view=grid")
        assert page.locator(".loadmore [data-load-more]").count() == 0
        assert page.locator(".loadmore p").inner_text() == "All 30 entries shown."
        assert errors == []
        browser.close()


@pytest.mark.parametrize("width,height,theme", [(412, 860, "light"), (360, 740, "dark")])
def test_the_first_card_is_on_the_first_phone_screen_and_every_control_still_reaches(
    server: Server, width: int, height: int, theme: str
) -> None:
    from playwright.sync_api import sync_playwright

    _chromium()
    sid = server.sign_in_and_link()
    _seed(server, 30)
    ark = server.ark
    ark.next_collection_tag_id += 1
    tag_id = ark.next_collection_tag_id
    tag = {"id": tag_id, "name": "trade", "color": "#1ebb6c"}
    ark.collection_tag_lists.setdefault("alice", {})[tag_id] = tag
    tagged = 0
    for row in ark.collections["alice"].values():
        if row["quantity"] == 1 and tagged < 4:
            row["tags"] = [tag_id]
            tagged += 1
    with sync_playwright() as p:
        browser, page, errors = _page(p, server, sid, width, theme=theme, touch=True)
        resize(page, {"width": width, "height": height})
        open_page(page, f"{server.base}/collection?view=list&sort=edition&dir=desc")
        assert page.evaluate(MEASURE) == []
        first = _box(page, "#cards > li[data-id]")
        assert first["y"] <= 600, first
        assert first["y"] + first["height"] + 44 <= height or height < 800, first
        acts = page.locator(".ui-head .acts > *")
        tops = [b["y"] for b in (acts.nth(i).bounding_box() for i in range(acts.count())) if b]
        assert len(tops) == 2 and max(tops) - min(tops) < 2, tops
        assert page.locator(".ui-head .acts .btn-primary").inner_text().strip() == "Add cards"
        assert _box(page, ".col-vis")["height"] <= 60
        assert page.locator(".col-vis a[data-box-open]").is_visible()
        assert page.locator(".glance-lbl").is_visible() and not page.locator(".ui-widgets").is_visible()
        sort = _box(page, ".rbar .sortcw .msel-btn")
        assert sort["height"] <= 46, sort
        icon = page.locator(".rbar .g.sort").evaluate("g => getComputedStyle(g, '::before').display")
        assert icon == "block", icon
        assert page.locator(".rbar .sortcw .msel-txt").evaluate(
            "t => t.scrollWidth <= t.clientWidth + 1 && t.scrollHeight <= t.clientHeight + 1"
        )
        assert "Set release ↓" in page.locator(".rbar .sortcw .msel-btn").inner_text()
        page.locator(".ui-head .acts details.colmore > summary").click()
        menu = page.locator(".ui-head .acts details.colmore .menu")
        assert menu.is_visible() and "Export CSV" in menu.inner_text() and "Clear binder" in menu.inner_text()
        page.keyboard.press("Escape")
        page.locator(".spanel .sp-open").click()
        page.locator("#sp-filters.open").wait_for()
        assert page.locator("#sp-filters .sheet-size .sizeseg").is_visible()
        assert not page.locator("#sp-filters .sp-sheet-foot .sp-clear").is_visible()
        tagf = page.locator("#sp-filters #col-tag")
        assert tagf.is_visible()
        tagf.select_option("trade")
        page.wait_for_url(lambda u: "tag=trade" in u)
        page_ready(page, idle=True)
        page.locator(".spanel .sp-open").click()
        page.locator("#sp-filters.open").wait_for()
        assert page.locator("#sp-filters .sp-sheet-foot .sp-clear").is_visible()
        page.locator("#sp-filters .sp-sheet-head .close").click()
        page.wait_for_function("() => !document.querySelector('#sp-filters.open')")
        assert page.locator("#cards > li[data-id]").count() == 4
        assert "4 entries" in page.locator("#col-count").inner_text()
        assert page.locator(".spanel .sp-open .n").inner_text() == "1"
        assert page.evaluate(MEASURE) == []
        assert errors == []
        browser.close()
