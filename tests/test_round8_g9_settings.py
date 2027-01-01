from __future__ import annotations

import html
import json
import re

import pytest

from .conftest import Stack
from .test_companion import NAV, linked_browser
from .test_deck_categories_page import _give_categories
from .test_old_pages_keep_newer_values import Forms

SETTINGS = "/decks/42/settings"


def words(page: str) -> str:
    page = re.sub(r"<(script|style)[^>]*>.*?</\1>", " ", page, flags=re.S)
    return " ".join(re.sub(r"<[^>]+>", " ", html.unescape(page)).split())


@pytest.fixture
async def member(stack: Stack):
    stack.ark.decks[42].update(deckFormat=3, edhBracket=3)
    _give_categories(stack.ark)
    b = await linked_browser(stack)
    try:
        yield b
    finally:
        await b.aclose()


async def _forms(b, href: str = SETTINGS) -> list[dict[str, str]]:
    return Forms((await b.http.get(href, headers=NAV)).text).all


async def main_form(b) -> dict[str, str]:
    return next(f for f in await _forms(b) if "was_name" in f)


async def cat_form(b) -> dict[str, str]:
    return {**next(f for f in await _forms(b) if any(k.startswith("was_name_") for k in f)), "action": "save"}


def category(stack: Stack, name: str) -> dict:
    return next(c for c in stack.ark.decks[42]["categories"] if c["name"] == name)


FIELDS = [
    ("name", "Name of B", "Name of A", "name", "Deck name is now “Name of B”"),
    ("description", "Text of B", "Text of A", "description", "Description is now “Text of B”"),
    ("edh_bracket", "4", "2", "edhBracket", "Commander bracket is now Optimized (4)"),
    ("game", "arena", "paper", "game", "Game type is now Arena"),
    ("deck_format", "modern", "legacy", "deckFormat", "Format is now Modern"),
]


@pytest.mark.parametrize(("field", "theirs", "mine", "key", "said"), FIELDS, ids=[f[0] for f in FIELDS])
@pytest.mark.parametrize("script", [False, True])
async def test_a_field_changed_in_two_pages_is_refused_then_taken_as_an_answer(
    stack: Stack, member, field: str, theirs: str, mine: str, key: str, said: str, script: bool
) -> None:
    deck = stack.ark.decks[42]
    a, b = await main_form(member), await main_form(member)
    r = await member.http.post(SETTINGS, data={**b, field: theirs})
    assert r.status_code == 303, r.text
    stored = json.dumps(deck[key])
    sent = {**a, field: mine, **({"json": "1"} if script else {})}
    r = await member.http.post(SETTINGS, data=sent)
    told = r.json()["message"] if script else words(r.text)
    assert r.status_code == 400 and said in told and "Nothing was saved." in told, told
    assert json.dumps(deck[key]) == stored
    if script:
        again = {**sent, **{f"was_{k}": v for k, v in r.json()["was"].items()}}
    else:
        again = next(f for f in Forms(r.text).all if "was_name" in f)
        assert again[field] == mine
    r = await member.http.post(SETTINGS, data=again)
    assert r.status_code == (200 if script else 303), r.text
    assert json.dumps(deck[key]) != stored


async def test_an_old_page_keeps_every_field_it_did_not_change(stack: Stack, member) -> None:
    a = await main_form(member)
    b = await main_form(member)
    await member.http.post(
        SETTINGS, data={**b, "name": "Name of B", "description": "Text of B", "private": "1"}
    )
    r = await member.http.post(SETTINGS, data={**a, "edh_bracket": "2"})
    assert r.status_code == 303, r.text
    d = stack.ark.decks[42]
    assert (d["name"], d["private"], d["edhBracket"]) == ("Name of B", True, 2)
    assert "Text of B" in d["description"]


async def test_a_new_name_leaves_the_bracket_of_a_deck_that_is_not_commander(stack: Stack, member) -> None:
    d = stack.ark.decks[42]
    d["deckFormat"] = 1
    form = await main_form(member)
    for n, sent in enumerate((form, {k: v for k, v in form.items() if k != "edh_bracket"}), 2):
        sent["name"] = f"Renamed {n}"
        sent.update(was_name=d["name"], save_id=(await main_form(member))["save_id"])
        r = await member.http.post(SETTINGS, data=sent)
        assert r.status_code == 303, words(r.text)[:900]
        assert r.headers["location"].endswith("?ok=saved#ds-main")
        assert d["edhBracket"] == 3 and d["name"] == sent["name"]


async def test_a_bracket_cleared_with_the_format_is_told(stack: Stack, member) -> None:
    form = {**await main_form(member), "deck_format": "modern"}
    r = await member.http.post(SETTINGS, data=form)
    assert r.status_code == 303 and stack.ark.decks[42]["edhBracket"] is None
    page = words((await member.http.get(r.headers["location"], headers=NAV)).text)
    assert "The Commander bracket was cleared, because only a Commander deck has one." in page


async def _js(b, **fields: str) -> dict:
    form = await main_form(b)
    return (await b.http.post(SETTINGS, data={**form, "json": "1", **fields})).json()


async def _undo(b, pid: str) -> dict:
    csrf = (await main_form(b))["csrf"]
    return (await b.http.post(SETTINGS, data={"csrf": csrf, "json": "1", "undo": pid})).json()


async def test_undo_and_redo_of_a_format_bring_the_bracket_along_every_time(stack: Stack, member) -> None:
    d = stack.ark.decks[42]
    got = await _js(member, deck_format="modern")
    assert got["ok"] and (d["deckFormat"], d["edhBracket"]) == (2, None)
    for _ in range(3):
        got = await _undo(member, got["undo"])
        assert got["ok"] and got["message"].startswith("Undone"), got
        assert (d["deckFormat"], d["edhBracket"]) == (3, 3) and got["was"]["edh_bracket"] == "3"
        got = await _undo(member, got["undo"])
        assert got["ok"] and (d["deckFormat"], d["edhBracket"]) == (2, None), got


async def test_undo_goes_back_one_save_at_a_time(stack: Stack, member) -> None:
    d = stack.ark.decks[42]
    got = await _js(member, name="First", description="One")
    got = await _js(member, name="Second", description="Two")
    for _ in range(3):
        got = await _undo(member, got["undo"])
        assert got["ok"] and d["name"] == "First" and "One" in d["description"], got
        got = await _undo(member, got["undo"])
        assert got["ok"] and d["name"] == "Second" and "Two" in d["description"], got


async def test_undo_leaves_what_another_page_changed_and_says_so(stack: Stack, member) -> None:
    d = stack.ark.decks[42]
    first = await _js(member, name="Name of A", description="Text of A")
    await _js(member, name="Name of B", private="1")
    got = await _undo(member, first["undo"])
    assert got["ok"] and d["name"] == "Name of B" and d["private"] is True
    assert "Text of A" not in d["description"]
    assert got["message"] == (
        "The rest was undone. Deck name was changed in another place since and stays as it is."
    )
    writes = len(stack.ark.updates)
    alone = await _js(member, name="Name of C")
    await _js(member, name="Name of D")
    got = await _undo(member, alone["undo"])
    assert got["ok"] is False and d["name"] == "Name of D"
    assert got["message"].startswith("Nothing was undone: Deck name was changed")
    assert got["was"]["name"] == "Name of D" and len(stack.ark.updates) == writes + 2


async def test_undo_pressed_twice_says_it_is_back_already(stack: Stack, member) -> None:
    first = await _js(member, name="Name of A")
    assert (await _undo(member, first["undo"]))["ok"]
    got = await _undo(member, first["undo"])
    assert got["ok"] is False and got["message"].startswith("Nothing to undo")


@pytest.mark.parametrize("bad", ["7", "x", "0"])
async def test_a_bracket_that_is_not_in_the_list_is_refused(stack: Stack, member, bad: str) -> None:
    r = await member.http.post(SETTINGS, data={**await main_form(member), "edh_bracket": bad})
    assert r.status_code == 400 and "pick a bracket from the list" in r.text
    assert stack.ark.decks[42]["edhBracket"] == 3


async def _package(stack: Stack, b) -> dict[str, str]:
    stack.ark.decks[42]["cardPackage"] = {
        "id": 900,
        "keywords": "ramp",
        "budget": 2,
        "intendedFormats": [3],
        "importCount": 0,
    }
    form = next(f for f in await _forms(b) if "was_keywords" in f)
    return {**form, "budget": "2", "format": "commander"}


async def test_package_settings_refuse_a_bad_budget_and_a_field_changed_elsewhere(
    stack: Stack, member
) -> None:
    form = await _package(stack, member)
    block = stack.ark.decks[42]["cardPackage"]
    url = "/decks/42/package-settings"
    r = await member.http.post(url, data={**form, "budget": "9"})
    assert r.status_code == 400 and "pick a budget from the list" in r.text and block["budget"] == 2
    block["keywords"] = "ramp, green"
    r = await member.http.post(url, data={**form, "keywords": "mana"})
    assert r.status_code == 400 and "Keywords are now “ramp, green”. Nothing was saved." in words(r.text)
    assert "name='was_keywords' value='ramp, green'" in r.text
    r = await member.http.post(url, data={**form, "budget": "3"})
    assert r.status_code == 303, words(r.text)[-500:]
    assert stack.ark.decks[42]["cardPackage"]["keywords"] == "ramp, green"
    assert stack.ark.decks[42]["cardPackage"]["budget"] == 3


async def test_set_cover_without_a_change_says_nothing_was_saved(stack: Stack, member) -> None:
    form = next(f for f in await _forms(member) if "was_cover" in f)
    writes = len(stack.ark.updates)
    r = await member.http.post("/decks/42/cover", data=form)
    assert r.status_code == 400 and "Nothing to save: the deck has that cover already." in r.text
    assert len(stack.ark.updates) == writes


async def test_an_old_page_does_not_replace_a_cover_picked_elsewhere(stack: Stack, member) -> None:
    uids = ["11bf83bb-c95b-4b4f-9a56-ce7a1816307a", "22bf83bb-c95b-4b4f-9a56-ce7a1816307a"]
    for row, uid in zip(stack.ark.decks[42]["cards"], uids, strict=False):
        row["card"]["uid"] = uid
    old = next(f for f in await _forms(member) if "was_cover" in f)
    r = await member.http.post("/decks/42/cover", data={**old, "cover": uids[0]})
    assert r.status_code == 303, words(r.text)[-400:]
    was = stack.ark.decks[42]["customFeatured"]
    r = await member.http.post("/decks/42/cover", data={**old, "cover": uids[1]})
    assert r.status_code == 400 and "changed in another place" in r.text
    assert stack.ark.decks[42]["customFeatured"] == was


async def test_an_old_page_adds_its_switch_to_one_set_elsewhere(stack: Stack, member) -> None:
    old = await cat_form(member)
    cid = str(category(stack, "Ramp")["id"])
    for form, flag in ((await cat_form(member), "not_in_price"), (old, "not_in_deck")):
        r = await member.http.post(
            "/decks/42/categories", data={**form, f"{flag}_{cid}": "1", "json": "1", "confirmed": "1"}
        )
        assert r.status_code == 200, r.text
    ramp = category(stack, "Ramp")
    assert ramp["includedInPrice"] is False and ramp["includedInDeck"] is False


@pytest.mark.parametrize("page", ["", "deck"])
async def test_a_category_named_in_two_places_is_refused_with_the_page_as_it_is(
    stack: Stack, member, page: str
) -> None:
    old = await cat_form(member)
    ramp = category(stack, "Ramp")
    cid = ramp["id"]
    ramp["name"] = "Rocks"
    for row in stack.ark.decks[42]["cards"]:
        row["categories"] = ["Rocks" if c == "Ramp" else c for c in row.get("categories") or []]
    sent = {**old, f"name_{cid}": "Mana", "json": "1", **({"page": page} if page else {})}
    d = (await member.http.post("/decks/42/categories", data=sent)).json()
    assert d["ok"] is False and "Rocks" in d["cards_html" if page else "html"]
    assert ("panel" in d["message"]) is (page == "")
    sent[f"was_name_{cid}"] = "Rocks"
    d = (await member.http.post("/decks/42/categories", data=sent)).json()
    assert d["ok"] is True and ramp["name"] == "Mana"


async def test_undo_of_a_category_change_leaves_what_changed_elsewhere(stack: Stack, member) -> None:
    csrf = (await cat_form(member))["csrf"]
    cid = str(category(stack, "Ramp")["id"])
    category(stack, "Ramp").update(includedInPrice=False, includedInDeck=True)
    base = {"csrf": csrf, "json": "1", "action": "save", "undo": "1", "confirmed": "1"}
    undo = {
        f"was_name_{cid}": "Rocks",
        f"name_{cid}": "Ramp",
        f"was_not_in_price_{cid}": "1",
        f"was_not_in_deck_{cid}": "0",
    }
    d = (await member.http.post("/decks/42/categories", data={**base, **undo})).json()
    assert d["ok"] is True, d
    d = (await member.http.post("/decks/42/categories", data={**base, **undo})).json()
    assert d["ok"] is False and d["message"].startswith("Nothing to undo"), d
    category(stack, "Ramp")["name"] = "Elsewhere"
    undo[f"was_not_in_price_{cid}"], undo[f"not_in_price_{cid}"] = "1", ""
    d = (await member.http.post("/decks/42/categories", data={**base, **undo})).json()
    assert "was changed in another place since and stays as it is." in d["message"], d
    assert category(stack, "Elsewhere")["name"] == "Elsewhere"


async def test_a_category_renamed_elsewhere_is_named_before_an_old_page_deletes_it(
    stack: Stack, member
) -> None:
    ramp = category(stack, "Ramp")
    ramp["name"] = "Rocks"
    csrf = (await cat_form(member))["csrf"]
    data = {"csrf": csrf, "json": "1", "action": "delete", "delete": str(ramp["id"]), "was_name": "Ramp"}
    d = (await member.http.post("/decks/42/categories", data={**data, "confirmed": "1"})).json()
    assert d["needs_confirm"] and "“Ramp” is called “Rocks” now" in d["text"] and d["name"] == "Rocks"
    assert category(stack, "Rocks")


async def test_a_form_without_scripts_sent_twice_creates_one_category_and_says_so_twice(
    stack: Stack, member
) -> None:
    form = next(f for f in await _forms(member) if f.get("action") == "create" and "category" in f)
    for _ in range(2):
        r = await member.http.post("/decks/42/categories", data={**form, "category": "Draw"})
        assert r.status_code == 303 and "ok=category_created" in r.headers["location"], r.text
    assert [c["name"] for c in stack.ark.decks[42]["categories"]].count("Draw") == 1
