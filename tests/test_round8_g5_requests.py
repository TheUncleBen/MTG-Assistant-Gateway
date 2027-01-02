from __future__ import annotations

import io
from pathlib import Path
from typing import Any

import pytest
from PIL import Image

from mtg_gateway import account_lists, binder_hub, collection, lists_page, watchlist_page

from .test_round8_g5_small import chromium, lists  # noqa: F401
from .waits import frame, settled

SOURCE = Path(lists_page.__file__).parent


def test_the_words_other_parts_of_the_round_asked_for() -> None:
    kept = (SOURCE / "lists_page.py").read_text()
    assert "just before" not in kept and "as they were before" in kept and "custom card ID, as" not in kept
    assert (
        "With the deck's default, Archidekt chooses the category. The deck is read" in kept
        and "Clear categories" in kept
    )
    assert "Cards you add here go to your binder." in Path(collection.__file__).read_text()
    assert binder_hub._defaults_words({"drop": 10, "rise": 20}) == "Alerts: 10% below · 20% above"
    of = " the price when added"
    assert binder_hub._defaults_words({"drop": 10, "pct": 5}, of).startswith(f"Alerts: 10% below{of} · a day")
    table = watchlist_page.table_html([{"day": "2027-01-01", "price": 1.5}] * 2, "usd", "Opt")
    assert "Day (UTC)" in table


def test_an_animated_picture_is_refused_before_it_is_read() -> None:
    out = io.BytesIO()
    Image.new("RGB", (4, 4)).save(out, "GIF")
    with pytest.raises(Exception, match="not a picture|JPEG, PNG or WebP"):
        account_lists._redraw(out.getvalue(), None)


def _viewer(page: Any, name: str) -> Any:
    page.locator(".bn-row", has_text=name).locator(".bn-open").first.click()
    acts = page.locator(".cardview .acts")
    acts.wait_for()
    return acts


def test_one_cards_boxes_name_the_card(lists: Any) -> None:  # noqa: F811
    with lists("/binder?show=want", 1280) as page:
        acts = _viewer(page, "Opt")
        words = [t.strip() for t in acts.locator("button").all_inner_texts()]
        assert words[-1] == "Stop watching" and {"Price alert…", "Add to list…"} <= set(words)
        assert "btn-outline-danger" in acts.locator("button").last.get_attribute("class")
        acts.locator("button", has_text="Price alert…").click()
        box = page.locator("#bn-alerts")
        assert box.locator("h2").inner_text() == "Price alert"
        assert box.locator(".bn-count").inner_text() == "“Opt”"
        box.locator("[data-cancel]").first.click()
        _viewer(page, "Opt").locator("button", has_text="Add to list…").click()
        box = page.locator("#bn-list")
        assert box.locator("h2").inner_text() == "Add to list"
        assert box.locator("input[name=new_list]").get_attribute("placeholder") == "Name"
        box.locator("[data-cancel]").first.click()
        page.evaluate(
            "() => [...document.querySelectorAll('.bn-row')].forEach(r => "
            "r.setAttribute('data-list', 'My wants'))"
        )
        _viewer(page, "Opt").locator("button", has_text="Move to list…").click()
        assert box.locator("h2").inner_text() == "Move to list"
        assert box.locator("button[type=submit]").inner_text().strip() == "Move to list"


@pytest.mark.parametrize("path", ["/binder?list=My+wants&box=delete", "/watchlist?list=My+wants&box=delete"])
def test_the_box_that_deletes_a_list_asks_once(lists: Any, path: str) -> None:  # noqa: F811
    with lists(path, 412) as page:
        box = page.locator(".mtgbox:visible, .ui-box:visible").first
        assert box.locator("h2").inner_text() == "Delete “My wants”?"
        assert "Delete" not in box.locator("p").first.inner_text()


def test_the_tick_of_the_finish_stands_under_the_finish(lists: Any) -> None:  # noqa: F811
    with lists("/watchlist?box=add", 412) as page:
        at = [page.locator(q).bounding_box()["y"] for q in ("#w-fin", "input[name=remember]", "#w-list")]
        assert at == sorted(at)


@pytest.mark.parametrize(("width", "first"), [(360, "Resume"), (1280, "Stop here")])
def test_e4_tab_follows_the_order_that_is_seen_in_a_stopped_import(
    lists: Any,  # noqa: F811
    width: int,
    first: str,
) -> None:
    css = (
        "<div class='notice warn importing stopped'><span class='itext'>The import stopped.</span>"
        "<span class='iacts' data-keep-order><form class='inline'><button type='button' class='btn'>"
        "Stop here and show what went in</button></form><form class='inline'><button type='button' "
        "class='btn btn-primary'>Resume</button></form></span></div>"
    )
    source = Path(collection.__file__).read_text()
    assert "<span class='iacts' data-keep-order>" in source
    with lists("/collection", width, zoom=200) as page:
        page.evaluate("h => { document.querySelector('#col-notes').innerHTML = h; }", css)
        page.evaluate("() => MtgBox.keepOrder(document.querySelector('.iacts'))")
        settled(page)
        frame(page)
        seen = page.evaluate(
            "() => [...document.querySelectorAll('.iacts button')].map(b => { "
            "const r = b.getBoundingClientRect();"
            " return [b.textContent.trim(), Math.round(r.top), Math.round(r.left)]; })"
        )
        assert [s[1:] for s in seen] == sorted(s[1:] for s in seen), seen
        assert seen[0][0].startswith(first), seen
