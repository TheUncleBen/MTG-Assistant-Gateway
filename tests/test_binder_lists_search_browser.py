from __future__ import annotations

import re

import pytest

from mtg_gateway import cardquery as cq

from .test_look_points_browser import site, visit
from .waits import quiet, redrawn, settled

pytest.importorskip("playwright")

__all__ = ["site", "visit"]

SORTS = "() => [...document.querySelectorAll('.rbar .sortcw select option')].map((o) => o.text)"
SORT_NOW = "() => document.querySelector('.rbar .sortcw select').selectedOptions[0].text"


@pytest.mark.parametrize(
    ("path", "first"),
    [("/search", "Views ↓"), ("/decks", "Updated at ↓"), ("/cards", "Name ↑"), ("/precons", "Set release ↓")],
)
def test_every_sort_order_names_its_direction_once(visit, path: str, first: str) -> None:
    page = visit(path, 1280, touch=False)
    options = page.evaluate(SORTS)
    assert options and all(o[-2:] in (" ↑", " ↓") for o in options), options
    assert len(set(options)) == len(options)
    assert page.evaluate(SORT_NOW) == first


def test_the_other_direction_is_kept_in_the_address_and_the_usual_one_is_not(visit) -> None:
    page = visit("/cards?q=s", 1280, touch=False)

    def pick(text: str) -> None:
        page.locator(".rbar .sortcw select").evaluate(
            "(s, t) => { s.value = [...s.options].find((o) => o.text === t).value;"
            " s.dispatchEvent(new Event('change', {bubbles: true})); }",
            text,
        )

    pick("Rarity ↑")
    page.wait_for_url(re.compile(r"order=rarity&dir=asc"))
    pick("Rarity ↓")
    page.wait_for_url(re.compile(r"order=rarity$"))
    assert page.evaluate(SORT_NOW) == "Rarity ↓"


def test_an_old_address_with_the_usual_direction_written_out_shows_that_direction(visit) -> None:
    page = visit("/cards?q=s&order=usd&dir=desc", 1280, touch=False)
    assert page.evaluate(SORT_NOW) == "Price: USD ↓"


def test_one_currency_has_one_name_and_the_currencies_one_order() -> None:
    names = dict(cq.CURRENCIES)
    orders = dict(cq.ORDERS)
    prefer = dict(cq.PREFER)
    keys = [k for k, _ in cq.CURRENCIES]
    assert [k for k, _ in cq.ORDERS if k in names] == keys
    assert [k for k, _ in cq.PREFER if k[:3] in names] == [f"{k}{e}" for k in keys for e in ("low", "high")]
    for key, name in names.items():
        assert orders[key] == f"Price: {name}"
        assert prefer[f"{key}low"] == f"Lowest {name}" and prefer[f"{key}high"] == f"Highest {name}"


@pytest.mark.parametrize("path", ["/cards", "/search", "/precons"])
def test_the_way_to_another_search_looks_like_a_plain_button(visit, path: str) -> None:
    page = visit(path, 1280, touch=False)
    links = page.locator("a.xlink:visible")
    assert links.count() == 1
    assert links.first.evaluate("(a) => a.matches('.btn.btn-plain')")
    assert links.first.evaluate("(a) => getComputedStyle(a).textDecorationLine") == "none"


@pytest.mark.parametrize("text", [1, 2])
def test_the_rarity_list_says_what_it_is_when_it_opens_as_a_sheet(visit, text: float) -> None:
    page = visit("/cards", 360, text)
    page.locator(".sp-open").click()
    settled(page)
    pick = page.locator("details.pickm")
    pick.locator("summary").click()
    title = pick.locator(".pickm-pop > .head.title")
    assert title.text_content() == "Rarity" and title.count() == 1
    page.keyboard.press("Escape")
    assert title.count() == 0 and pick.locator("summary .v").inner_text() == "Any rarity"
    assert page.locator("#sp-filters.open").count() == 1


OPEN_MOVE = "(id) => window.MtgWatchlist.moveOne(document.getElementById(id), null)"
TICKED = """() => [...document.querySelectorAll('.watch-page .chk input[name=watch_id]:checked')]
  .map((i) => i.value)"""


@pytest.fixture
def listed(site):
    server, _, _ = site
    prices = server.app.state.gateway.prices
    with server.db.tx() as c:
        prices._ensure_list(c, "user-1", "Friday wants", 0)
        c.execute("UPDATE watch_cards SET list_name = 'Friday wants' WHERE sub = 'user-1' AND id = 'w0'")
    yield server
    with server.db.tx() as c:
        c.execute("UPDATE watch_cards SET list_name = '' WHERE sub = 'user-1' AND id = 'w0'")


@pytest.mark.parametrize("width", [360, 1280])
def test_moving_one_card_starts_from_its_own_list_and_puts_the_ticks_back(listed, visit, width: int) -> None:
    page = visit("/watchlist", width, touch=width < 600)
    page.locator("#wr-w1 input[name=watch_id]").check()
    name = page.locator("#wr-w0 .wcard").get_attribute("data-card")
    page.evaluate(OPEN_MOVE, "wr-w0")
    settled(page)
    box = page.locator("#w-move")
    assert box.locator("h2").inner_text() == f"Move “{name}” to a list"
    assert box.locator("select[name=list]").evaluate("(s) => s.selectedOptions[0].text") == "Friday wants"
    assert page.evaluate(TICKED) == ["w0"]
    box.locator("[data-cancel]").click()
    quiet(page)
    redrawn(page)
    assert page.evaluate(TICKED) == ["w1"]
    assert box.locator("h2").text_content() == "Move the selected cards to a list"
    assert box.locator("select[name=list]").evaluate("(s) => s.value") == ""


def test_moving_one_card_without_choosing_leaves_it_in_its_list(listed, visit) -> None:
    page = visit("/watchlist", 1280, touch=False)
    page.evaluate(OPEN_MOVE, "wr-w0")
    settled(page)
    with page.expect_navigation():
        page.locator("#w-move button[value=move]").click()
    prices = listed.app.state.gateway.prices
    rows = prices._rows("SELECT list_name FROM watch_cards WHERE id = 'w0'")
    assert rows[0]["list_name"] == "Friday wants"


ASK_TEXT = "**/cards/api/text?*"


def test_a_watched_cards_viewer_shows_its_rules_text(visit) -> None:
    page = visit("/watchlist", 1280, touch=False)
    page.route(
        ASK_TEXT, lambda r: r.fulfill(json={"ok": True, "card": {"type": "Instant", "text": "Draw a card."}})
    )
    page.locator("#wr-w0 .wcard").click()
    viewer = page.locator(".cardview.open")
    viewer.get_by_text("Draw a card.").wait_for()
    assert viewer.get_by_text("No rules text available for this card.").count() == 0
    assert viewer.get_by_text("Instant", exact=True).last.is_visible()


def test_card_search_asks_again_for_a_text_it_could_not_read(visit) -> None:
    page = visit("/cards?q=s", 1280, touch=False)
    page.route(
        ASK_TEXT,
        lambda r: r.fulfill(status=503, json={"ok": False, "error": "upstream", "message": "Not now."}),
    )
    pic = page.locator("#cs-results .pic").first
    pic.click()
    viewer = page.locator(".cardview.open")
    viewer.get_by_text("The card text could not be read: Not now.").wait_for()
    page.keyboard.press("Escape")
    quiet(page)
    page.unroute(ASK_TEXT)
    page.route(ASK_TEXT, lambda r: r.fulfill(json={"ok": True, "card": {"text": "Draw a card."}}))
    pic.click()
    viewer.get_by_text("Draw a card.").wait_for()
