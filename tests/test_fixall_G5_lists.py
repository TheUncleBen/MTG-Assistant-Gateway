from __future__ import annotations

import html
import re

import pytest

from mtg_gateway import collection, prices, watch_undo
from mtg_gateway.collection import send_again_html
from mtg_gateway.watch_undo import Receipt

from .conftest import Stack, stack_with
from .test_approval_modes import SHIPPED
from .test_lists_page import WHO, _member, _post, _seed
from .test_old_pages_keep_newer_values import _form, _in
from .test_undo_list_edits import _undo_token

stack_options = stack_with(SHIPPED)
SUB = "user-1"
WANTS = "/collection/wants"


@pytest.fixture
async def member(stack: Stack):
    _seed(stack.ark)
    b = await _member(stack)
    try:
        yield b
    finally:
        await b.aclose()


def _text(page: str) -> str:
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", page)))


async def test_an_undo_archidekt_refuses_once_can_be_pressed_again(member, stack: Stack, monkeypatch) -> None:
    from mtg_gateway import account_lists
    from mtg_gateway.decks import DeckError

    r = await _post(member, "templates", action="delete", was_name="Commander", confirmed="1")
    token = _undo_token(r.headers["location"])
    real = account_lists.propose

    async def refused(*a, **kw):
        raise DeckError("unavailable", "Archidekt refused that.")

    monkeypatch.setattr(account_lists, "propose", refused)
    r = await _post(member, "templates", action="undo", token=token)
    assert r.status_code == 400 and "Archidekt refused that." in r.text
    again = re.search(r"role='alert'>(.*?)</div>", r.text, re.S).group(1)
    assert f"name='token' value='{token}'" in again and ">Undo</button>" in again
    monkeypatch.setattr(account_lists, "propose", real)
    r = await member.http.post("/lists/templates", data=_in(r.text, action="undo", token=token))
    assert r.status_code == 303, r.text
    assert "Commander" in [t["name"] for t in stack.ark.account.templates[WHO]]


async def test_putting_a_tag_back_stops_in_time_and_gives_an_undo_for_the_rest(
    stack: Stack, monkeypatch
) -> None:
    service, clock, done = stack.gw.collection, {"t": 1000.0}, []

    async def slow(sub, rid, fields, **kw):
        clock["t"] += 9.0
        done.append(rid)

    monkeypatch.setattr(service, "update", slow)
    monkeypatch.setattr(collection.time, "monotonic", lambda: clock["t"])
    entries = [(n, f"Card {n}") for n in range(1, 9)]
    left = await service.put_tag_back(SUB, "trade", entries)
    assert done == [1, 2, 3] and left == entries[3:]
    clock["t"] += 100
    while left:
        before = len(left)
        left = await service.put_tag_back(SUB, "trade", left)
        assert len(left) < before
    assert done == [n for n, _name in entries]


async def test_every_archidekt_list_has_the_places_title(member) -> None:
    for path, count in (
        ("/lists/templates", "2 templates"),
        ("/lists/defaults", "1 card"),
        ("/lists/tags", "1 tag"),
        (WANTS, "1 / 150 pinned"),
        ("/lists/custom", "1 card"),
    ):
        page = (await member.http.get(path)).text
        (h1,) = re.findall(r"<h1[^>]*>(.*?)</h1>", page)
        assert _text(h1).strip() == f"Archidekt lists {count}", path


async def test_the_words_about_notes_need_a_note_box(member, stack: Stack) -> None:
    said = "Notes save when you leave the box."
    assert said in (await member.http.get(WANTS)).text
    r = await _post(member, "pins", action="unpin", pin_id="31", confirmed="1")
    assert r.status_code == 303, r.text
    page = (await member.http.get(WANTS)).text
    assert "No pinned cards yet" in page and said not in page


async def test_a_pins_answer_about_another_tab_is_short(member, stack: Stack) -> None:
    pin = stack.ark.account.pins[WHO][0]
    csrf = await member.csrf(WANTS)

    async def send(seen: str, **data):
        body = {"csrf": csrf, "action": "edit", "pin_id": "31", "seen": seen, **data}
        r = await member.http.post("/lists/pins", data=body, headers={"Accept": "application/json"})
        return r.json()

    pin.update(quantity=5, notes="written elsewhere " * 10)
    for got in (
        await send('{"quantity": 1}', quantity="2"),
        await send('{"notes": "for Meren"}', notes="mine"),
    ):
        assert not got["ok"] and len(got["message"]) <= 125, got
        assert got["now"]["quantity"] == 5


async def test_plus_and_minus_from_two_tabs_do_not_undo_each_other(member, stack: Stack) -> None:
    pin = stack.ark.account.pins[WHO][0]
    pin["quantity"] = 3
    csrf = await member.csrf(WANTS)

    async def press(shown: int, to: int):
        body = {"csrf": csrf, "action": "edit", "pin_id": "31", "seen": f'{{"quantity": {shown}}}'}
        return await member.http.post(
            "/lists/pins", data={**body, "quantity": str(to)}, headers={"Accept": "application/json"}
        )

    assert (await press(3, 4)).json()["ok"] and pin["quantity"] == 4
    r = await press(3, 2)
    assert r.status_code == 400 and r.json()["now"]["quantity"] == 4 and pin["quantity"] == 4
    assert (await press(4, 3)).json()["ok"] and pin["quantity"] == 3


async def _watch(member, **data):
    csrf = await member.csrf("/watchlist")
    r = await member.http.post("/watchlist", data={"csrf": csrf, "action": "add_card", **data})
    page = (await member.http.get(r.headers["location"])).text if r.status_code == 303 else r.text
    return r, _text(page)


async def test_watching_a_watched_card_again_says_so(member) -> None:
    _r, page = await _watch(member, name="Sol Ring")
    assert "Added to your watchlist." in page
    _r, page = await _watch(member, name="Sol Ring")
    assert "You already watch this card." in page and "Price alert saved." not in page
    _r, page = await _watch(member, name="Sol Ring", alert_pct="15")
    assert "Price alert saved." in page


async def test_alerts_are_not_saved_when_the_list_is_refused(member, stack: Stack) -> None:
    svc = stack.gw.prices
    for n in range(prices.MAX_LISTS):
        svc.create_list(SUB, f"List {n}")
    await _watch(member, name="Sol Ring")
    (row,) = svc.find(SUB, "Sol Ring")
    form = await _form(member, f"/watchlist?open={row['id']}", action="alerts")
    r = await member.http.post("/watchlist", data={**form, "alert_drop": "12", "new_list": "One more"})
    assert "at most 50 lists" in _text(r.text)
    (now,) = svc.find(SUB, "Sol Ring")
    assert now["alert_drop_pct"] == row["alert_drop_pct"] and now["list_name"] == row["list_name"]
    r = await member.http.post("/watchlist", data={**form, "alert_drop": "12", "list": "List 3"})
    assert r.status_code == 303
    (now,) = svc.find(SUB, "Sol Ring")
    assert (now["alert_drop_pct"], now["list_name"]) == (12, "List 3")


async def test_watching_a_card_makes_no_list_past_the_limit(member, stack: Stack) -> None:
    svc = stack.gw.prices
    for n in range(prices.MAX_LISTS):
        svc.create_list(SUB, f"List {n}")
    r, page = await _watch(member, name="Sol Ring", new_list="One more")
    assert "at most 50 lists" in page and len(svc.lists(SUB)) == prices.MAX_LISTS
    assert not svc.find(SUB, "Sol Ring")
    r, _page = await _watch(member, name="Sol Ring", new_list="List 7")
    assert r.status_code == 303 and svc.find(SUB, "Sol Ring")[0]["list_name"] == "List 7"
    r, page = await _watch(member, name="Sol Ring", new_list="One more")
    assert "at most 50 lists" in page and len(svc.lists(SUB)) == prices.MAX_LISTS


def _fill_lists(svc) -> None:
    have = {x["name"] for x in svc.lists(SUB)}
    for n in range(prices.MAX_LISTS - len(have)):
        svc.create_list(SUB, f"List {n}")
    assert len(svc.lists(SUB)) == prices.MAX_LISTS


@pytest.mark.parametrize(
    ("where", "first"), [("/watchlist", "stop"), ("/binder", "stop"), ("/binder", "move")]
)
async def test_an_undo_makes_no_list_past_the_limit_and_says_so(
    member, stack: Stack, where: str, first: str
) -> None:
    svc = stack.gw.prices
    await _watch(member, name="Sol Ring", new_list="Gone")
    (row,) = svc.find(SUB, "Sol Ring")
    if where == "/watchlist":
        form = await _form(member, where, action="bulk")
        r = await member.http.post(where, data={**form, "do": "remove", "watch_id": row["id"]})
    else:
        csrf = re.search(r"data-csrf='([^']+)'", (await member.http.get(where)).text).group(1)
        picked = {"csrf": csrf, "keys": "w:" + row["id"], "back": where}
        act = {"action": "unwatch"} if first == "stop" else {"action": "list", "list": "-"}
        r = await member.http.post(where, data={**picked, **act})
    page = (await member.http.get(r.headers["location"])).text
    svc.delete_list(SUB, "Gone")
    _fill_lists(svc)
    r = await member.http.post(where, data=_in(page, action="rewatch" if where == "/watchlist" else "undo"))
    assert r.status_code == 303
    said = _text((await member.http.get(r.headers["location"])).text)
    assert "Not every list is back, because you can have at most 50. The cards whose list is" in said
    assert len(svc.lists(SUB)) == prices.MAX_LISTS
    assert "Gone" not in [x["name"] for x in svc.lists(SUB)]
    assert [w["list_name"] for w in svc.find(SUB, "Sol Ring")] == [""]


@pytest.mark.parametrize("room", [0, 1, 2])
async def test_an_undo_brings_back_as_many_lists_as_there_is_room_for(
    member, stack: Stack, room: int
) -> None:
    svc = stack.gw.prices
    await _watch(member, name="Sol Ring", new_list="Gone 1")
    (row,) = svc.find(SUB, "Sol Ring")
    receipt = Receipt()
    owned = [{"scryfall_id": "s-owned", "finish": "nonfoil", "name": "Opt"}]
    svc.put_owned_in_list(SUB, owned, "Gone 2")
    svc.move_to_list(SUB, [row["id"]], prices.NO_LIST, receipt=receipt)
    svc.put_owned_in_list(SUB, owned, prices.NO_LIST, receipt=receipt)
    svc.delete_list(SUB, "Gone 1")
    svc.delete_list(SUB, "Gone 2")
    _fill_lists(svc)
    for n in range(room):
        svc.delete_list(SUB, f"List {n}")
    full = svc.rewatch(SUB, svc.undos.keep(SUB, receipt)).lists_left_out
    assert full == {"Gone 1", "Gone 2"} - {f"Gone {n + 1}" for n in range(room)}
    assert len(svc.lists(SUB)) == prices.MAX_LISTS
    assert svc.find(SUB, "Sol Ring")[0]["list_name"] == ("Gone 1" if room else "")
    assert svc.owned_lists(SUB) == ({("s-owned", "nonfoil"): "Gone 2"} if room == 2 else {})


async def test_an_undo_into_a_list_that_is_there_needs_no_room(member, stack: Stack) -> None:
    svc = stack.gw.prices
    await _watch(member, name="Sol Ring", new_list="Kept")
    (row,) = svc.find(SUB, "Sol Ring")
    _fill_lists(svc)
    token, _rows = svc.stop_watching(SUB, [row["id"]])
    out = svc.rewatch(SUB, token)
    assert (out.back, out.lists_left_out, out.left, out.gone) == (["Sol Ring"], set(), [], [])
    assert svc.find(SUB, "Sol Ring")[0]["list_name"] == "Kept"
    with pytest.raises(prices.DeckError, match="no longer available"):
        svc.rewatch(SUB, token)


async def test_only_decks_switched_off_is_said_as_such(member, stack: Stack, monkeypatch) -> None:
    svc = stack.gw.prices
    real = svc._limit
    monkeypatch.setattr(svc, "_limit", lambda key: 0 if key == "watch_max_decks" else real(key))
    csrf = await member.csrf("/watchlist")
    r = await member.http.post("/watchlist", data={"csrf": csrf, "action": "add_deck", "deck": "42"})
    page = _text(r.text)
    assert "The watchlist for decks is switched off on this gateway." in page and "Watchlists are" not in page


async def test_units_stand_in_the_field(member) -> None:
    await _watch(member, name="Sol Ring")
    watch = (await member.http.get("/watchlist")).text
    row = re.search(r"/watchlist\?[^'\"]*open=(w_[A-Za-z0-9_-]+)", watch) or re.search(
        r"value='(w_[^']+)'", watch
    )
    opened = (await member.http.get(f"/watchlist?open={row.group(1)}")).text
    for suffix, money in ((row.group(1), r"[$€]"), ("def", r"\$ or €"), ("bulk", r"\$ or €")):
        for key in ("drop", "rise", "pct", "above", "below"):
            unit = "%" if key in ("drop", "rise", "pct") else money
            field = re.search(
                rf"<label for='{key}-{suffix}'>([^<]*)</label><span class='ui-unit has-u'><input id='{key}-"
                rf"{suffix}'[^>]*><span class='unit' id='{key}-{suffix}-u'>{unit}</span>",
                opened,
            )
            assert field and not re.search(r"[%$€]", field.group(1)), (suffix, key)


async def test_the_binders_alert_fields_have_the_units_inside(member) -> None:
    settings = (await member.http.get("/binder/settings")).text
    binder = (await member.http.get("/binder")).text
    for page, names in (
        (settings, {"alert_drop": "%", "alert_rise": "%", "alert_pct": "%", "alert_floor": "$"}),
        (binder, {"alert_drop": "%", "alert_rise": "%", "alert_pct": "%"}),
    ):
        for name, unit in names.items():
            assert re.search(
                rf"<span class='ui-unit has-u sign(?: lead)?'><input name='{name}'[^>]*>"
                rf"<span class='unit'[^>]*>"
                rf"{re.escape(unit)}</span></span>",
                page,
            ), name
    remove = binder[binder.index("id='bn-remove'") :]
    assert re.search(r"<p data-one='It is removed from your binder", remove)


@pytest.mark.parametrize("action", ["add", "import"])
def test_send_again_shows_every_field_it_sends_and_ends_with_its_button(action: str) -> None:
    data = {
        "action": action,
        "name": "Sol Ring",
        "text": "1 Sol Ring",
        "set": "cmm",
        "collector_number": "410",
        "remember": "1",
        "csrf": "x",
    }
    page = send_again_html(data, "token", "/collection")
    hidden = dict(re.findall(r"type='hidden' name='([^']+)' value='([^']*)'", page))
    assert hidden["action"] == action and hidden["remember"] == "1" and hidden["csrf"] == "token"
    if action == "add":
        assert "set" not in hidden and "collector_number" not in hidden
    assert "<div class='ui-actions form-save'>" in page
    assert re.search(r"<button class='btn-primary'>(Add|Import)</button></div></form>$", page)


async def test_an_undo_the_database_refuses_can_be_pressed_again(member, stack: Stack, monkeypatch) -> None:
    svc = stack.gw.prices
    await _watch(member, name="Sol Ring", new_list="Kept")
    token, _rows = svc.stop_watching(SUB, [svc.find(SUB, "Sol Ring")[0]["id"]])

    def refuse(*_a):
        raise RuntimeError("database is locked")

    with monkeypatch.context() as m:
        m.setattr(watch_undo, "_decks_back", refuse)
        with pytest.raises(RuntimeError):
            svc.rewatch(SUB, token)
    assert svc.rewatch(SUB, token).back == ["Sol Ring"]


async def test_a_page_that_is_too_old_says_try_again(member) -> None:
    for path in ("/watchlist/api/watch", "/watchlist/api/unwatch", "/collection/api/add"):
        r = await member.http.post(path, json={"name": "Sol Ring"}, headers={"X-CSRF-Token": "old"})
        assert r.status_code == 403, (path, r.text)
        assert r.json()["message"] == "Reload the page and try again.", path


async def test_the_empty_default_categories_page_names_the_menu_row(member, stack: Stack) -> None:
    stack.ark.account.defaults[WHO].clear()
    page = _text((await member.http.get("/lists/defaults")).text)
    assert "No cards with default categories yet" in page
    assert "with Lock categories." in page
