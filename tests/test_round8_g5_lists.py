from __future__ import annotations

import html
import re

import pytest

from mtg_gateway import account_lists
from mtg_gateway.decks import DeckError

from .conftest import Stack, stack_with
from .test_approval_modes import SHIPPED
from .test_lists_page import WHO, _member, _post, _seed
from .test_old_pages_keep_newer_values import _form, _in

stack_options = stack_with(SHIPPED)
TABS = ("templates", "defaults", "tags", "pins", "custom", "btags")


@pytest.fixture
async def member(stack: Stack):
    _seed(stack.ark)
    b = await _member(stack)
    try:
        yield b
    finally:
        await b.aclose()


def _said(page: str) -> str:
    found = re.findall(r"<div class='notice[^>]*>(.*?)</div>", page, re.S)
    return " ".join(html.unescape(re.sub(r"<[^>]+>", " ", x)) for x in found)


def _undo_form(page: str) -> tuple[str, dict[str, str]]:
    m = re.search(r"<form method='post' action='([^']+)' class='inline'>(?:(?!</form>).)*>Undo<", page, re.S)
    assert m, _said(page)
    return html.unescape(m.group(1)), _in(page, action="undo")


async def _press(b, page: str) -> str:
    at, form = _undo_form(page)
    r = await b.http.post(at, data=form)
    if r.status_code != 303:
        return r.text
    return (await b.http.get(r.headers["location"], follow_redirects=True)).text


async def _edit(b, tab: str, form: dict[str, str], **typed) -> str:
    r = await _post(b, tab, **{**form, **typed})
    assert r.status_code == 303, _said(r.text)
    return (await b.http.get(r.headers["location"], follow_redirects=True)).text


async def test_k12_undo_of_a_custom_card_keeps_a_field_changed_in_another_tab(member, stack: Stack) -> None:
    form = await _form(member, "/lists/custom?edit=41", action="edit")
    other = dict(form)
    page = await _edit(member, "custom", form, f_x="Flying")
    await _edit(member, "custom", other, f_p="7")
    card = stack.ark.account.customs[WHO][0]
    assert (card["frontText"], card["frontPower"]) == ("Flying", "7")
    for text in (None, "Flying", None, "Flying", None):
        page = await _press(member, page)
        assert "Undone" in _said(page)
        assert (card["frontText"], card["frontPower"]) == (text, "7")


async def test_k12_undo_names_the_field_changed_in_another_tab_and_leaves_it(member, stack: Stack) -> None:
    form = await _form(member, "/lists/custom?edit=41", action="edit")
    page = await _edit(member, "custom", form, f_x="Flying", f_p="5")
    later = await _form(member, "/lists/custom?edit=41", action="edit")
    await _edit(member, "custom", later, f_p="7")
    page = await _press(member, page)
    card = stack.ark.account.customs[WHO][0]
    assert (card["frontText"], card["frontPower"]) == (None, "7")
    assert "The power of “Grizzled Mentor” was changed in another place since and stays as it is." in _said(
        page
    )


async def test_k12_undo_that_can_put_nothing_back_says_so_and_stays(member, stack: Stack) -> None:
    form = await _form(member, "/lists/custom?edit=41", action="edit")
    page = await _edit(member, "custom", form, f_p="5")
    later = await _form(member, "/lists/custom?edit=41", action="edit")
    await _edit(member, "custom", later, f_p="7")
    page = await _press(member, page)
    card = stack.ark.account.customs[WHO][0]
    assert "Nothing was put back." in _said(page) and card["frontPower"] == "7"
    card["frontPower"] = "5"
    page = await _press(member, page)
    assert "Undone. “Grizzled Mentor” is as it was." in _said(page) and card["frontPower"] == "2"


async def test_k12_undo_of_a_template_keeps_a_switch_changed_elsewhere(member, stack: Stack) -> None:
    form = await _form(member, "/lists/templates?edit=11", action="edit")
    page = await _edit(member, "templates", form, name="Mana")
    t = stack.ark.account.templates[WHO][0]
    t["includedInPrice"] = False
    for name in ("Ramp", "Mana", "Ramp", "Mana"):
        page = await _press(member, page)
        assert (t["name"], t["includedInPrice"]) == (name, False)


async def test_k12_undo_of_a_pins_copies_moves_by_the_difference(member, stack: Stack) -> None:
    pin = stack.ark.account.pins[WHO][0]
    page = await _edit(member, "pins", {}, action="edit", pin_id="31", quantity="3")
    pin.update(quantity=5, notes="written elsewhere")
    page = await _press(member, page)
    assert (pin["quantity"], pin["notes"]) == (3, "written elsewhere")
    page = await _press(member, page)
    assert (pin["quantity"], pin["notes"]) == (5, "written elsewhere")


async def test_k12_undo_of_default_categories_keeps_a_later_choice(member, stack: Stack) -> None:
    mine = stack.ark.account.defaults[WHO]
    page = await _edit(
        member, "defaults", {}, action="set", card="Sol Ring", cat=["Ramp", "Commander"], main="Commander"
    )
    oid = next(k for k, v in mine.items() if v == ["Commander", "Ramp"])
    mine[oid] = ["Commander"]
    page = await _press(member, page)
    assert "Nothing was put back." in _said(page) and mine[oid] == ["Commander"]


async def test_undo_of_a_new_template_leaves_it_once_cards_use_it(member, stack: Stack) -> None:
    page = await _edit(member, "templates", {}, action="create", name="Draw", in_deck="1", in_price="1")
    stack.ark.account.defaults[WHO][9003] = ["Ramp", "Draw"]
    page = await _press(member, page)
    assert "Nothing was undone: “Draw” was changed in another place since, so it stays." in _said(page)
    assert "Draw" in [t["name"] for t in stack.ark.account.templates[WHO]]
    stack.ark.account.defaults[WHO][9003] = ["Ramp"]
    for there in (False, True, False, True):
        page = await _press(member, page)
        assert ("Draw" in [t["name"] for t in stack.ark.account.templates[WHO]]) == there, _said(page)


async def test_k17_undo_of_a_deleted_template_gives_the_cards_their_default_back(
    member, stack: Stack
) -> None:
    mine = stack.ark.account.defaults[WHO]
    mine[9003] = ["Commander", "Ramp"]
    mine[9001] = ["Ramp"]
    was = {k: list(v) for k, v in mine.items()}
    page = await _edit(member, "templates", {}, action="delete", was_name="Ramp", confirmed="1")
    assert mine == {9003: ["Commander"], 9001: []}
    for _ in range(3):
        page = await _press(member, page)
        assert "Undone. “Ramp” is as it was." in _said(page) and mine == was
        page = await _press(member, page)
        assert "Undone" in _said(page) and mine == {9003: ["Commander"], 9001: []}


async def test_k17_a_default_chosen_since_stays_and_is_named(member, stack: Stack) -> None:
    mine = stack.ark.account.defaults[WHO]
    mine[9001] = ["Ramp"]
    page = await _edit(member, "templates", {}, action="delete", was_name="Ramp", confirmed="1")
    mine[9003] = ["Commander"]
    page = await _press(member, page)
    assert mine == {9003: ["Commander"], 9001: ["Ramp"]}
    assert "were changed in another place since and stay as they are." in _said(page)


async def test_k17_cards_that_could_not_be_reached_wait_for_the_next_undo(
    member, stack: Stack, monkeypatch
) -> None:
    mine = stack.ark.account.defaults[WHO]
    page = await _edit(member, "templates", {}, action="delete", was_name="Ramp", confirmed="1")
    real = stack.gw.decks.client.set_default_categories

    async def no(*_a, **_k):
        raise DeckError("unavailable", "Archidekt did not answer.")

    monkeypatch.setattr(stack.gw.decks.client, "set_default_categories", no)
    page = await _press(member, page)
    assert "not yet a default category on every card that had it" in _said(page) and mine == {9003: []}
    monkeypatch.setattr(stack.gw.decks.client, "set_default_categories", real)
    page = await _press(member, page)
    assert "Undone." in _said(page) and mine == {9003: ["Ramp"]}


async def test_k37_undo_brings_the_back_picture_back(member, stack: Stack) -> None:
    card = stack.ark.account.customs[WHO][0]
    url = "https://storage.example.com/uploads/b.png"
    card.update(hasBack=True, backName="My Land", backTypes="Land", backImageUrl=url)
    form = await _form(member, "/lists/custom?edit=41", action="edit")
    form.pop("has_back", None)
    page = await _edit(member, "custom", form)
    for _ in range(3):
        assert not card["hasBack"] and not card.get("backImageUrl")
        page = await _press(member, page)
        assert (card["hasBack"], card["backName"], card["backImageUrl"]) == (True, "My Land", url)
        page = await _press(member, page)


@pytest.mark.parametrize("tab", TABS)
async def test_k39_the_undo_of_every_lists_notice_works(member, stack: Stack, tab: str) -> None:
    ark = stack.ark.account
    did = {
        "templates": {"action": "delete", "was_name": "Ramp", "confirmed": "1"},
        "defaults": {"action": "clear", "card": "Sol Ring", "confirmed": "1"},
        "tags": {"action": "delete", "was_name": "Cut", "confirmed": "1"},
        "pins": {"action": "unpin", "pin_id": "31", "confirmed": "1"},
        "custom": {"action": "delete", "was_name": "Grizzled Mentor", "confirmed": "1", "understood": "1"},
        "btags": {"action": "create", "name": "Trade", "color": "#aa0000"},
    }[tab]
    if tab == "pins":
        ark.pins[WHO][0].update(quantity=4)
    if tab == "defaults":
        await _edit(member, tab, {}, action="set", card="Sol Ring", cat="Ramp", main="Ramp")

    def state() -> object:
        return {
            "templates": [t["name"] for t in ark.templates[WHO]],
            "defaults": {k: v for k, v in ark.defaults[WHO].items() if v},
            "tags": [(t["name"], t["color"]) for t in ark.tags[WHO]],
            "pins": [(p["quantity"], p["notes"]) for p in ark.pins[WHO]],
            "custom": [c["frontName"] for c in ark.customs[WHO]],
            "btags": [],
        }[tab]

    was = state()
    page = await _edit(member, tab, {}, **did)
    assert tab == "btags" or state() != was
    at, _form_ = _undo_form(page)
    assert at == f"/lists/{tab}"
    page = await _press(member, page)
    assert "Nothing was" not in _said(page) and "Undo" in _said(page) or tab == "pins"
    assert sorted(map(str, state())) == sorted(map(str, was))


async def test_a_card_whose_default_is_on_a_later_page_gets_it_back(member, stack: Stack) -> None:
    mine = stack.ark.account.defaults[WHO]
    mine.clear()
    mine.update({n: ["Ramp"] for n in range(1, 101)})
    mine[9003] = ["Ramp"]
    name = (await account_lists.read(stack.gw.decks, "user-1", "default_categories", page=2))["items"][0][
        "name"
    ]
    page = await _edit(member, "defaults", {}, action="set", card=name, cat="Commander", main="Commander")
    assert mine[9003] == ["Commander"]
    await _press(member, page)
    assert mine[9003] == ["Ramp"]


async def test_a_list_form_sent_again_adds_nothing_twice(member, stack: Stack) -> None:
    form = await _form(member, "/lists/custom?new=1", action="create")
    assert form.get("save_id")
    data = {**form, "f_n": "Twice", "f_t": "Creature"}
    for _ in range(2):
        r = await member.http.post("/lists/custom", data=data)
        assert r.status_code == 303, _said(r.text)
    assert [c["frontName"] for c in stack.ark.account.customs[WHO]].count("Twice") == 1


async def test_a_script_that_sends_a_list_change_again_gets_the_first_answer(member, stack: Stack) -> None:
    csrf = await member.csrf("/collection/wants")
    form = {"csrf": csrf, "action": "edit", "pin_id": "31", "quantity": "4"}
    head = {"Accept": "application/json", "X-Save-Id": "a" * 24}
    first = await member.http.post("/lists/pins", data=form, headers=head)
    assert first.status_code == 200 and first.json()["ok"], first.text
    stack.ark.account.pins[WHO][0]["quantity"] = 9
    again = await member.http.post("/lists/pins", data=form, headers=head)
    assert again.json() == first.json() and stack.ark.account.pins[WHO][0]["quantity"] == 9
