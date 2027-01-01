from __future__ import annotations

import contextlib
import html
import json
import re
import sqlite3

import pytest

from mtg_gateway import prices
from mtg_gateway.archidekt import parse_deck
from mtg_gateway.saves import form_number

from .conftest import Stack
from .test_old_pages_keep_newer_values import _form, _in
from .test_one_binder import SUB, _binder, _owned, _watch_row
from .test_watchlist import _browser, _post, _watch, stack_options  # noqa: F401

FULL = "You can have at most"


def _plain(page: str) -> str:
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", page)))


def _notice(page: str) -> str:
    return " ".join(_plain(x) for x in re.findall(r"<div[^>]*class='[^']*notice[^']*'.*?</div>", page, re.S))


def _row(stack: Stack, name: str = "Sol Ring") -> dict:
    with stack.gw.db.tx() as c:
        r = c.execute("SELECT * FROM watch_cards WHERE sub = ? AND name = ?", (SUB, name)).fetchone()
    return dict(r) if r is not None else {}


def _cards(stack: Stack, *rows: tuple[str, str], **more) -> None:
    with stack.gw.db.tx() as c:
        for n, (wid, name) in enumerate(rows, 1):
            _watch_row(c, wid, f"s-{wid}", name=name, cn=str(n), **more)


async def _go(b, r) -> str:
    assert r.status_code == 303, _plain(r.text)
    return (await b.http.get(r.headers["location"])).text


async def _hub(b, keys: str, action: str, **data: str) -> str:
    return await _go(
        b, await _post(b, "/binder", {"action": action, "keys": keys, "back": "/binder", **data})
    )


async def _again(b, page: str, at: str = "/binder") -> str:
    form = _in(page, action="undo" if at == "/binder" else "rewatch")
    return await _go(b, await b.http.post(at, data=form))


async def _own(b, stack: Stack, name: str, **alerts: str) -> dict:
    await _watch(b, name=name)
    form = await _form(b, f"/watchlist?open={_row(stack, name)['id']}", action="alerts")
    await _go(b, await b.http.post("/watchlist", data={**form, **alerts}))
    return _row(stack, name)


@pytest.fixture
async def b(stack: Stack):
    x = await _browser(stack)
    try:
        yield x
    finally:
        await x.aclose()


async def test_k6_an_alert_equal_to_the_default_becomes_the_cards_own(b, stack: Stack) -> None:
    await _post(b, "/binder/settings", {"alert_pct": "15"})
    await _watch(b, name="Sol Ring")
    assert _row(stack)["uses_defaults"] == 1
    page = await _go(b, await _watch(b, name="Sol Ring", alert_pct="15"))
    assert "Price alert saved." in page
    assert _row(stack)["uses_defaults"] == 0
    await _post(b, "/binder/settings", {"alert_pct": "40"})
    assert _row(stack)["alert_pct"] == 15


async def test_k7_undo_of_a_move_keeps_an_alert_changed_since(b, stack: Stack) -> None:
    _cards(stack, ("w1", "Sol Ring"), list="A")
    stack.gw.prices.create_list(SUB, "B")
    page = await _hub(b, "w:w1", "list", list="B")
    form = await _form(b, "/watchlist?open=w1", action="alerts")
    await b.http.post("/watchlist", data={**form, "alert_drop": "33"})
    for back, name in ((True, "A"), (False, "B"), (True, "A"), (False, "B")):
        page = await _again(b, page)
        assert "Undone" in page, back
        assert (_row(stack)["list_name"], _row(stack)["alert_drop_pct"]) == (name, 33)


async def test_k7_undo_says_what_was_changed_since_and_leaves_it(b, stack: Stack) -> None:
    _cards(stack, ("w1", "Sol Ring"), ("w2", "Opt"), list="A")
    for name in "BCD":
        stack.gw.prices.create_list(SUB, name)
    page = await _hub(b, "w:w1 w:w2", "list", list="B")
    await _hub(b, "w:w1", "list", list="C")
    page = await _again(b, page)
    said = _plain(page)
    assert "Undone for 1 card. The list of “Sol Ring” was changed in another place since and stays" in said
    assert (_row(stack)["list_name"], _row(stack, "Opt")["list_name"]) == ("C", "A")
    page = await _hub(b, "w:w1 w:w2", "list", list="B")
    await _hub(b, "w:w1 w:w2", "list", list="D")
    said = _plain(await _again(b, page))
    assert "Nothing was put back. The lists of “Sol Ring” and “Opt” were changed in another place" in said
    assert (_row(stack)["list_name"], _row(stack, "Opt")["list_name"]) == ("D", "D")


async def test_k7_undo_of_a_list_choice_for_a_card_watched_since(b, stack: Stack) -> None:
    _binder(stack, [_owned(1, "s1", "Opt")])
    svc = stack.gw.prices
    for name in "AB":
        svc.create_list(SUB, name)
    await _hub(b, "o:s1:nonfoil", "list", list="A")
    page = await _hub(b, "o:s1:nonfoil", "list", list="B")
    await _hub(b, "o:s1:nonfoil", "watch")
    (w,) = svc.watched_cards(SUB)
    assert w["list_name"] == "B"
    assert "Undone." in _plain(await _again(b, page))
    assert svc.watched_cards(SUB)[0]["list_name"] == "A"


@pytest.mark.parametrize("at", ["/binder", "/watchlist"])
async def test_k8_undo_of_stop_watching_gives_a_card_watched_again_its_alert_back(
    b, stack: Stack, at: str
) -> None:
    was = await _own(b, stack, "Sol Ring", alert_below="2.5", new_list="Mine")
    if at == "/binder":
        page = await _hub(b, f"w:{was['id']}", "unwatch")
    else:
        form = await _form(b, at, action="bulk")
        page = await _go(b, await b.http.post(at, data={**form, "do": "remove", "watch_id": was["id"]}))
    await _watch(b, name="Sol Ring")
    assert _row(stack)["alert_below"] is None
    page = await _again(b, page, at)
    now = _row(stack)
    assert (now["alert_below"], now["list_name"], now["uses_defaults"]) == (2.5, "Mine", 0)
    page = await _again(b, page, at)
    assert _row(stack)["alert_below"] is None and _row(stack)["uses_defaults"] == 1
    await _again(b, page, at)
    assert (_row(stack)["alert_below"], _row(stack)["list_name"]) == (2.5, "Mine")


async def test_k8_undo_keeps_and_names_an_own_alert_set_after_watching_again(b, stack: Stack) -> None:
    was = await _own(b, stack, "Sol Ring", alert_below="2.5")
    page = await _hub(b, f"w:{was['id']}", "unwatch")
    await _own(b, stack, "Sol Ring", alert_below="1")
    said = _plain(await _again(b, page))
    assert _row(stack)["alert_below"] == 1
    assert (
        "Nothing was put back. The price alert of “Sol Ring” was changed in another place since and "
        "stays as it is." in said
    )


async def test_k22_alerts_the_box_did_not_show_stay(b, stack: Stack) -> None:
    was = await _own(b, stack, "Sol Ring", alert_below="2.5", alert_drop="10", alert_rise="")
    key = f"w:{was['id']}"
    page = (await b.http.get("/binder")).text
    box = page.split("id='bn-alerts'", 1)[1].split("</form>", 1)[0]
    for name in ("alert_drop", "alert_rise", "alert_pct", "alert_above", "alert_below"):
        assert f"name='{name}'" in box, name
    assert json.loads(html.unescape(re.search(r"data-alerts='([^']*)'", page).group(1)))["below"] == 2.5
    seen = json.dumps({"drop": "10", "rise": "", "pct": "", "above": "", "below": "2.5"})
    sent = {"alert_drop": "12", "alert_rise": "", "alert_pct": "", "alert_above": "", "alert_below": "2.5"}
    page = await _hub(b, key, "alerts", mode="own", seen=seen, **sent)
    assert "Price alerts set on 1 card." in page
    assert (_row(stack)["alert_drop_pct"], _row(stack)["alert_below"]) == (12, 2.5)
    form = await _form(b, f"/watchlist?open={key[2:]}", action="alerts")
    await b.http.post("/watchlist", data={**form, "alert_below": "3"})
    seen = json.dumps({"drop": "12", "rise": "", "pct": "", "above": "", "below": "2.5"})
    await _hub(b, key, "alerts", mode="own", seen=seen, **{**sent, "alert_drop": "13"})
    assert (_row(stack)["alert_drop_pct"], _row(stack)["alert_below"]) == (13, 3)
    page = await _hub(b, key, "alerts", mode="own", seen=seen, **{**sent, "alert_below": "1"})
    assert "Changed in another place after this page was opened" in page
    assert (_row(stack)["alert_drop_pct"], _row(stack)["alert_below"]) == (13, 3)


async def test_k22_cards_with_different_alerts_keep_the_ones_left_alone(b, stack: Stack) -> None:
    await _own(b, stack, "Sol Ring", alert_below="2.5")
    await _own(b, stack, "Command Tower", alert_below="1")
    keys = " ".join(f"w:{r['id']}" for r in stack.gw.prices.watched_cards(SUB))
    blank = dict.fromkeys(("alert_rise", "alert_pct", "alert_above", "alert_below"), "")
    page = await _hub(b, keys, "alerts", mode="own", seen="{}", alert_drop="12", **blank)
    assert "Price alerts set on 2 cards." in page
    got = {r["name"]: (r["alert_drop_pct"], r["alert_below"]) for r in stack.gw.prices.watched_cards(SUB)}
    assert got == {"Sol Ring": (12, 2.5), "Command Tower": (12, 1)}


@pytest.mark.parametrize("do", ["alerts", "move"])
async def test_k24_cards_no_longer_watched_are_counted_and_refused(b, stack: Stack, do: str) -> None:
    _cards(stack, ("w1", "Sol Ring"), ("w2", "Opt"))
    stack.gw.prices.create_list(SUB, "B")
    form = await _form(b, "/watchlist", action="bulk")
    data = {**form, "do": do, "alert_drop": "12", "list": "B", "watch_id": ["w1", "w2"]}
    await _hub(b, "w:w1", "unwatch")
    page = await _go(b, await b.http.post("/watchlist", data=data))
    assert "1 card is no longer watched." in _plain(page)
    assert (_row(stack, "Opt")["alert_drop_pct"] == 12) == (do == "alerts")
    await _hub(b, "w:w2", "unwatch")
    r = await b.http.post("/watchlist", data={**data, "save_id": _in(form_number_form(), x="1")["save_id"]})
    assert r.status_code == 404 and "None of the selected cards is watched any more" in _plain(r.text)


def form_number_form() -> str:
    return f"<form><input name='x' value='1'>{form_number()}</form>"


async def test_k29_a_binder_read_that_ends_after_delete_my_data_stores_nothing(b, stack: Stack) -> None:
    db = stack.gw.db
    with db.tx() as c:
        c.execute("DELETE FROM users WHERE sub = ?", (SUB,))
    with contextlib.suppress(sqlite3.IntegrityError):
        stack.gw.prices.binder.replace(SUB, [_owned(1, "s1", "Opt")], complete=True)
    with db.tx() as c:
        assert c.execute("SELECT COUNT(*) FROM binder_records WHERE sub = ?", (SUB,)).fetchone()[0] == 0


async def test_r258_a_picked_list_that_is_gone_is_not_made_again(b, stack: Stack) -> None:
    _cards(stack, ("w1", "Sol Ring"))
    svc = stack.gw.prices
    svc.create_list(SUB, "Old")
    form = await _form(b, "/watchlist?open=w1", action="alerts")
    svc.rename_list(SUB, "Old", "New")
    r = await b.http.post("/watchlist", data={**form, "list": "Old"})
    assert "The list “Old” was renamed or deleted in another place." in _plain(r.text)
    page = await _hub(b, "w:w1", "list", list="Old")
    assert "The list “Old” was renamed or deleted in another place." in _plain(page)
    assert [x["name"] for x in svc.lists(SUB)] == ["New"]
    page = await _hub(b, "w:w1", "list", list="", new_list="Fresh")
    assert "Fresh" in [x["name"] for x in svc.lists(SUB)]


async def test_r76_the_binder_asks_for_a_list_and_takes_cards_out_on_purpose(b, stack: Stack) -> None:
    _cards(stack, ("w1", "Sol Ring"), list="A")
    page = await _hub(b, "w:w1", "list", list="")
    assert "Choose a list first." in page and _row(stack)["list_name"] == "A"
    page = await _hub(b, "w:w1", "list", list="-")
    assert "Took 1 card out of its list." in page and _row(stack)["list_name"] == ""
    await _again(b, page)
    assert _row(stack)["list_name"] == "A"


async def test_r259_one_card_is_spoken_of_as_one(b, stack: Stack) -> None:
    _cards(stack, ("w1", "Sol Ring"), ("w2", "Opt"))
    page = await _hub(b, "w:w1", "alerts", mode="defaults")
    assert "1 card now uses your defaults." in page
    page = await _hub(b, "w:w1 w:w2", "alerts", mode="defaults")
    assert "2 cards now use your defaults." in page


async def test_r250_a_watched_decks_value_leaves_out_what_the_deck_page_leaves_out(b, stack: Stack) -> None:
    deck = parse_deck(
        {
            "id": 1,
            "name": "d",
            "categories": [
                {"id": 1, "name": "Ramp", "includedInDeck": True, "includedInPrice": True},
                {"id": 2, "name": "Proxies", "includedInDeck": True, "includedInPrice": False},
            ],
            "cards": [
                {
                    "id": i,
                    "quantity": 1,
                    "categories": [cat],
                    "card": {"id": i, "uid": f"u{i}", "oracleCard": {"name": name}},
                }
                for i, name, cat in ((1, "Sol Ring", "Ramp"), (2, "Opt", "Proxies"))
            ],
        }
    )
    day = "2026-10-12"
    with stack.gw.db.tx() as c:
        for uid in ("u1", "u2"):
            c.execute("INSERT INTO price_points (scryfall_id, day, usd) VALUES (?, ?, 10)", (uid, day))
        c.execute(
            "INSERT INTO watch_decks (sub, deck_id, cards_json, created_at) VALUES (?, '1', ?, 0)",
            (SUB, json.dumps(prices._deck_rows(deck))),
        )
    stack.gw.prices._store_deck_values(day)
    with stack.gw.db.tx() as c:
        (v,) = c.execute("SELECT usd, cards, priced FROM deck_values WHERE sub = ?", (SUB,)).fetchall()
    assert tuple(v) == (10.0, 2, 2)


async def test_r251_a_drop_of_100_percent_is_refused(b, stack: Stack) -> None:
    r = await _post(b, "/watchlist", {"action": "defaults", "alert_drop": "100"})
    assert r.status_code == 400 and "at most 99" in r.text
    page = await _go(b, await _post(b, "/binder/settings", {"alert_drop": "100"}))
    assert "at most 99" in page


async def test_r533_both_default_forms_have_the_same_fields_and_keep_all(b, stack: Stack) -> None:
    def labels(form: str) -> list[str]:
        return re.findall(r"name='(alert_\w+)'", form)

    hub = (await b.http.get("/binder/settings")).text.split(f"action='{'/binder/settings'}'", 1)[1]
    page = (await b.http.get("/watchlist")).text
    other = page.split("name='action' value='defaults'", 1)[1].split("</form>", 1)[0]
    assert sorted(set(labels(hub.split("</form>", 1)[0]))) == sorted(set(labels(other)))
    assert len(set(labels(other))) == 6
    form = _in((await b.http.get("/binder/settings")).text, alert_drop="10")
    await b.http.post("/binder/settings", data={**form, "alert_above": "9"})
    assert stack.gw.prices.defaults_of(SUB)["above"] == 9


async def test_a_saved_form_sent_again_changes_nothing_more(b, stack: Stack) -> None:
    _cards(stack, ("w1", "Sol Ring"), list="A")
    for name in "BC":
        stack.gw.prices.create_list(SUB, name)
    form = _in((await b.http.get("/binder")).text, action="list")
    data = {**form, "keys": "w:w1", "list": "B"}
    await b.http.post("/binder", data=data)
    await _hub(b, "w:w1", "list", list="C")
    page = await _go(b, await b.http.post("/binder", data=data))
    assert "Put 1 card in" in page or "“B”" in page
    assert _row(stack)["list_name"] == "C"
