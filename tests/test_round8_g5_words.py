from __future__ import annotations

import html
import io
import re
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from PIL import Image

from mtg_gateway import (
    account_lists,
    binder_hub,
    collection,
    lists_page,
    notify,
    prices,
    watchlist,
    watchlist_page,
)
from mtg_gateway.binder_prices import BinderStore
from mtg_gateway.decks import DeckError

from .conftest import Stack
from .test_lists_page import WHO, _member, _post, _seed
from .test_old_pages_keep_newer_values import _form, _in
from .test_one_binder import SUB, _binder, _owned
from .test_watchlist import _browser, stack_options  # noqa: F401
from .test_watchlist import _post as _post_watch


def _plain(page: str) -> str:
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", page)))


@pytest.fixture
async def member(stack: Stack):
    _seed(stack.ark)
    b = await _member(stack)
    try:
        yield b
    finally:
        await b.aclose()


@pytest.fixture
async def b(stack: Stack):
    x = await _browser(stack)
    try:
        yield x
    finally:
        await x.aclose()


@pytest.mark.parametrize("fmt", ["PNG", "JPEG", "WEBP"])
def test_r387_a_picture_that_breaks_off_is_refused_in_words(fmt: str) -> None:
    out = io.BytesIO()
    Image.effect_noise((300, 400), 60).convert("RGB").save(out, fmt)
    with pytest.raises(DeckError, match="not a picture the gateway can read"):
        account_lists.redraw_picture(out.getvalue()[: out.tell() // 2])


def test_r387_a_picture_with_too_many_pixels_is_refused_in_words(monkeypatch) -> None:
    out = io.BytesIO()
    Image.new("RGB", (300, 400)).save(out, "PNG")
    monkeypatch.setattr(Image, "MAX_IMAGE_PIXELS", 100)
    with pytest.raises(DeckError, match="too many pixels"):
        account_lists.redraw_picture(out.getvalue())


async def test_r474_a_finish_the_printing_lacks_is_named_like_everywhere() -> None:
    async def found(idents: list[dict[str, str]]) -> tuple[list[dict[str, Any]], list[Any]]:
        return [{"set": "cmr", "collector_number": "424", "finishes": ["nonfoil", "foil"]}], []

    add = {"name": "Cultivate", "set": "cmr", "collector_number": "424", "finish": "etched"}
    scan = SimpleNamespace(scryfall=SimpleNamespace(collection=found))
    said = (await collection._finish_warnings([add], scan))[0]
    assert said.startswith("Cultivate (CMR #424) is not made in Etched; Scryfall lists Normal, Foil.")


@pytest.mark.parametrize(
    ("count", "who", "words"),
    [
        (1, "", "1 proposal from an assistant to apply or reject."),
        (3, "", "3 proposals from assistants to apply or reject."),
        (3, "Claude", "3 proposals from Claude to apply or reject."),
    ],
)
def test_r315_the_notification_says_who_made_the_proposals(count: int, who: str, words: str) -> None:
    assert notify.waiting_text(count, who) == words


@pytest.mark.parametrize("number", ["2†", "1Φ", "12*", "107★", "T19"])
def test_k13_every_collector_number_can_be_watched(number: str) -> None:
    assert prices.NUMBER_RE.fullmatch(number)


@pytest.mark.parametrize(
    ("row", "line"),
    [
        ({"set": "plst", "collector_number": "1"}, "PLST #1"),
        ({"set": "plst"}, "PLST"),
        ({"collector_number": "1"}, "#1"),
        ({}, ""),
    ],
)
def test_r514_a_printing_has_one_form(row: dict[str, str], line: str) -> None:
    assert collection._set_line(row) == line


def test_r325_the_words_of_a_notification_kind_have_no_label_margin() -> None:
    code = Path(notify.__file__).read_text(encoding="utf-8")
    rule = re.search(r"\.nf-card \.nf-kind \.w label\{([^}]*)\}", code)
    assert rule and "margin:0" in rule[1]


def test_r253_the_clash_words_are_the_names_of_the_fields() -> None:
    for kind, _name, label, _unit in watchlist_page.ALERT_FIELDS:
        assert watchlist_page.ALERT_WORDS[kind] == f"“{label}”"
    assert not hasattr(watchlist, "ALERT_LABELS")


async def test_r256_the_row_read_now_wins_over_the_kept_one(b, stack: Stack) -> None:
    store = BinderStore(stack.gw.db)
    row = {"id": 7, "name": "Forest", "scryfall_id": "", "quantity": 1, "tags": [], "finish": "nonfoil"}
    store.replace(SUB, [row], complete=True)
    store.fill(SUB, [{**row, "scryfall_id": "s-7", "quantity": 4, "tags": ["Trade"]}])
    got = store._rows("SELECT quantity, row_json FROM binder_records WHERE sub = ?", (SUB,))[0]
    assert got["quantity"] == 4 and '"quantity":4' in got["row_json"] and "Trade" in got["row_json"]


async def test_r257_an_earlier_press_of_ones_own_is_not_called_another_place(member, stack: Stack) -> None:
    stack.ark.account.pins[WHO][0]["quantity"] = 2
    r = await _post(member, "pins", action="edit", pin_id="31", quantity="3", seen='{"quantity": 1}')
    said = _plain(r.text)
    assert r.status_code != 303 and "Changed in another place" not in said
    assert "Copies is 2 now: an earlier press of yours or a change in another place was saved." in said
    assert stack.ark.account.pins[WHO][0]["quantity"] == 2


async def test_r259_the_undo_of_a_rename_names_the_old_name(member, stack: Stack) -> None:
    was = stack.ark.account.templates[WHO][0]["name"]
    form = await _form(member, "/lists/templates?edit=11", action="edit")
    r = await _post(member, "templates", **{**form, "name": "Ramps"})
    assert r.status_code == 303, _plain(r.text)
    page = (await member.http.get(r.headers["location"], follow_redirects=True)).text
    for name in (was, "Ramps", was):
        r = await member.http.post("/lists/templates", data=_in(page, action="undo"))
        page = (await member.http.get(r.headers["location"], follow_redirects=True)).text
        assert f"Undone. “{name}” is as it was." in _plain(page)


async def test_r532_r538_the_binder_names_the_real_place_and_the_same_act(b) -> None:
    page = (await b.http.get("/binder")).text
    assert "Binder › Lists" not in _plain(page)
    assert "Make list" not in page and "Create list" in page
    assert "Make one under Archidekt lists, Binder tags ." in _plain(binder_hub.MAKE_TAG)


async def test_r240_the_way_back_has_the_name_of_its_page(member) -> None:
    for tab in ("templates", "defaults", "tags", "custom", "btags"):
        page = (await member.http.get(f"/lists/{tab}")).text
        back = re.search(r"<a class='ui-cap ui-back'[^>]*>(.*?)</a>", page, re.S)
        assert back and lists_page.TITLE in _plain(back[1]), tab


async def test_r535_default_categories_without_templates_promise_nothing(member) -> None:
    with_rows = (await member.http.get("/lists/defaults?new=1")).text
    assert "read back to check" in _plain(with_rows)
    page = lists_page.defaults_box("x", [], {})
    assert "You have no category templates yet" in _plain(page) and "History" not in _plain(page)


def test_r534_the_alert_words_name_every_place() -> None:
    said = watchlist_page.ALERT_HINT
    assert "under Alerts" in said and "against the day before" not in said


async def test_r537_a_binder_row_tells_the_card_viewer_its_price(b, stack: Stack) -> None:
    _binder(stack, [_owned(1, "s-1", "Sol Ring")])
    with stack.gw.db.tx() as c:
        c.execute(
            "INSERT INTO price_points (scryfall_id, day, usd) VALUES ('s-1', ?, 12.5)",
            (prices.day_of(prices.now()),),
        )
    page = (await b.http.get("/binder?show=all")).text
    assert re.search(r"<li class='bn-row'[^>]*data-price='12\.5'", page)


def test_r587_one_card_is_spoken_of_as_one() -> None:
    for count, words in ((1, "1 card Scryfall prices"), (2, "2 cards Scryfall prices")):
        view = {"deck_id": "42", "name": "Deck", "cards": count, "history": []}
        assert words in _plain(watchlist_page.deck_row(view, "", "2027-01-01", query=watchlist_page.Query()))


async def test_r474_a_watch_in_a_finish_the_card_lacks_names_it_like_everywhere(b, stack: Stack) -> None:
    for more in ({"set_code": "frc", "collector_number": "21"}, {}):
        r = await _post_watch(
            b, "/watchlist", {"action": "add_card", "name": "Sol Ring", "finish": "etched", **more}
        )
        said = _plain(r.text)
        assert "is not printed in Etched; it comes in Normal" in said and "nonfoil" not in said, said[-900:]
