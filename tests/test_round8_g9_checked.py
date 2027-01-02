from __future__ import annotations

import asyncio
import html
import json
import re

import httpx
import pytest

from mtg_gateway import decks as decks_module

from .conftest import Stack
from .test_companion import NAV
from .test_deck_extras import _member
from .test_old_pages_keep_newer_values import Forms
from .test_packages import _browser_apply, _new_package
from .test_round8_g9_folders import Trouble
from .test_round8_g9_settings import (
    SETTINGS,
    _forms,
    _js,
    _package,
    _undo,
    cat_form,
    category,
    main_form,
    member,
    words,
)

__all__ = ["member"]

CATS = "/decks/42/categories"
PACKAGE = "/decks/42/package-settings"
GONE_THROUGH = "It may have gone through"


@pytest.fixture(autouse=True)
def no_wait(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(decks_module, "EDIT_REREAD_DELAY", 0.01)


async def follow(b, r: httpx.Response) -> str:
    while r.status_code == 303:
        r = await b.http.get(r.headers["location"], headers=NAV)
    return words(r.text)


def at_read(stack: Stack, nth: int, act) -> None:
    seen = [0]

    def handle(rq: httpx.Request) -> httpx.Response:
        got = stack.ark.handle(rq)
        if rq.method == "GET" and rq.url.path.rstrip("/").endswith("/decks/42"):
            seen[0] += 1
            if seen[0] == nth:
                act()
                stack.ark.bump(42)
        return got

    stack.gw.decks.client._http = httpx.AsyncClient(transport=httpx.MockTransport(handle))


def formats_on(page: str) -> list[str]:
    form = re.search(r"<form[^>]*id='package'.*?</form>", page, re.S)
    boxes = re.findall(r"<input[^>]*name='format'[^>]*>", form[0] if form else page)
    assert boxes
    return [re.search(r"value='([^']*)'", b)[1] for b in boxes if "checked" in b]


async def test_a_refused_package_save_shows_the_stored_value_of_what_was_not_typed(stack: Stack, member):
    form = await _package(stack, member)
    block = stack.ark.decks[42]["cardPackage"]
    block.update(keywords="foreign", intendedFormats=[3, 2], budget=4)
    r = await member.http.post(PACKAGE, data={**form, "keywords": "mine"})
    assert r.status_code == 400
    again = next(f for f in Forms(r.text).all if "was_keywords" in f)
    assert again["keywords"] == "mine"
    assert again["budget"] == "4"
    assert len(formats_on(r.text)) == 2
    await member.http.post(PACKAGE, data={**again, "format": formats_on(r.text)})
    assert (block["keywords"], sorted(block["intendedFormats"]), block["budget"]) == ("mine", [2, 3], 4)


async def test_a_refused_category_save_shows_the_stored_switches_of_what_was_not_touched(
    stack: Stack, member
):
    old = await cat_form(member)
    ramp = category(stack, "Ramp")
    cid = ramp["id"]
    ramp["includedInPrice"] = False
    stack.ark.bump(42)
    r = await member.http.post(CATS, data={**old, f"name_{cid}": "Commander"})
    assert r.status_code == 400
    again = next(f for f in Forms(r.text).all if f"was_name_{cid}" in f)
    assert again[f"name_{cid}"] == "Commander"
    assert again.get(f"not_in_price_{cid}") == "1"
    await follow(
        member, await member.http.post(CATS, data={**again, "action": "save", f"name_{cid}": "Mana"})
    )
    assert (category(stack, "Mana")["includedInPrice"]) is False


async def unused_form(b) -> dict[str, str]:
    page = (await b.http.get(SETTINGS, headers=NAV)).text
    form = re.search(r"<form[^>]*id='catunused'.*?</form>", page, re.S)
    return {**Forms(form[0]).all[0], "action": "unused"}


def add_category(stack: Stack, cid: int, name: str) -> None:
    first = stack.ark.decks[42]["categories"][0]
    stack.ark.decks[42]["categories"].append(
        {**first, "id": cid, "name": name, "isPremier": False, "includedInDeck": True}
    )
    stack.ark.bump(42)


async def test_only_the_unused_categories_that_the_page_named_are_deleted(stack: Stack, member):
    add_category(stack, 9101, "Alpha")
    form = await unused_form(member)
    add_category(stack, 9102, "Beta")
    r = await member.http.post(CATS, data=form)
    assert "“Alpha”" in words(r.text)
    assert "“Beta”" not in words(r.text)
    asked = next(f for f in Forms(r.text).all if f.get("confirmed") == "1")
    add_category(stack, 9103, "Gamma")
    await follow(member, await member.http.post(CATS, data=asked))
    names = [c["name"] for c in stack.ark.decks[42]["categories"]]
    assert "Alpha" not in names
    assert {"Beta", "Gamma"} <= set(names)


async def test_the_same_form_again_after_another_save_is_done_again(stack: Stack, member):
    deck = stack.ark.decks[42]
    first = {**await main_form(member), "name": "One"}
    await member.http.post(SETTINGS, data=first)
    second = {**await main_form(member), "name": first["was_name"]}
    await member.http.post(SETTINGS, data=second)
    assert deck["name"] == first["was_name"]
    r = await member.http.post(SETTINGS, data=first)
    assert "saved" in (await follow(member, r)).lower()
    assert deck["name"] == "One"


async def test_a_form_whose_save_failed_is_tried_again(stack: Stack, member):
    form = {**await main_form(member), "name": "New"}
    trouble = Trouble(stack)
    trouble.arm("backup")
    await member.http.post(SETTINGS, data=form)
    assert stack.ark.decks[42]["name"] != "New"
    trouble.arm("")
    await member.http.post(SETTINGS, data=form)
    assert stack.ark.decks[42]["name"] == "New"


async def test_a_failed_backup_leaves_no_waiting_proposal_and_plain_words(stack: Stack, member):
    trouble = Trouble(stack)
    form = await main_form(member)
    trouble.arm("backup")
    r = await member.http.post(SETTINGS, data={**form, "name": "New", "json": "1"})
    got = r.json()
    assert not got["ok"]
    assert "pending" not in got["message"] and "proposal" not in got["message"]
    assert "Nothing was changed." in got["message"]
    assert not got.get("lost")
    assert [p["state"] for p in stack.gw.db.list_proposals("user-1") if p["state"] == "pending"] == []


@pytest.mark.parametrize("when", ["deck", "read_back"])
async def test_a_save_that_did_go_through_is_told_as_saved(stack: Stack, member, when: str):
    trouble = Trouble(stack)
    form = await main_form(member)
    trouble.arm(when)
    got = (await member.http.post(SETTINGS, data={**form, "name": "New", "json": "1"})).json()
    assert trouble.hit == when
    assert stack.ark.decks[42]["name"] == "New"
    assert got["ok"], got
    assert got["was"]["name"] == "New"


@pytest.mark.parametrize("when", ["deck", "read_back"])
async def test_a_save_told_as_saved_after_a_lost_answer_can_be_undone(stack: Stack, member, when: str):
    trouble = Trouble(stack)
    first = await main_form(member)
    early = (await member.http.post(SETTINGS, data={**first, "name": "Early", "json": "1"})).json()
    assert early["ok"]
    form = await main_form(member)
    trouble.arm(when)
    got = (await member.http.post(SETTINGS, data={**form, "name": "New", "json": "1"})).json()
    assert trouble.hit == when and got["ok"]
    back = {"csrf": form["csrf"], "json": "1", "undo": got["undo"]}
    undone = (await member.http.post(SETTINGS, data=back)).json()
    assert undone["ok"], undone
    assert stack.ark.decks[42]["name"] == "Early"
    again = (await member.http.post(SETTINGS, data={**back, "undo": undone["undo"]})).json()
    assert again["ok"] and stack.ark.decks[42]["name"] == "New", again


async def test_undo_after_a_save_with_a_lost_answer_goes_back_to_that_save(stack: Stack, member):
    trouble = Trouble(stack)
    for name in ("Early", "New", "Third"):
        form = await main_form(member)
        if name == "New":
            trouble.arm("read_back")
        got = (await member.http.post(SETTINGS, data={**form, "name": name, "json": "1"})).json()
        assert got["ok"]
    back = {"csrf": form["csrf"], "json": "1", "undo": got["undo"]}
    assert (await member.http.post(SETTINGS, data=back)).json()["ok"]
    assert stack.ark.decks[42]["name"] == "New"


async def test_a_bracket_cleared_elsewhere_is_not_called_saved(stack: Stack, member):
    deck = stack.ark.decks[42]
    deck["edhBracket"] = 3
    form = {**await main_form(member), "edh_bracket": "4"}
    assert (await member.http.post(SETTINGS, data=form)).status_code == 303
    assert deck["edhBracket"] == 4
    deck["deckFormat"], deck["edhBracket"] = 2, None
    stack.ark.bump(42)
    assert (await member.http.post(SETTINGS, data=form)).status_code == 400
    assert deck["edhBracket"] is None


async def test_the_question_of_a_deleted_category_names_it(stack: Stack, member):
    ramp = category(stack, "Ramp")
    for card in stack.ark.decks[42]["cards"]:
        if "Ramp" in (card.get("categories") or []):
            card["categories"] = ["Ramp", "Maybeboard"]
    stack.ark.bump(42)
    form = {**await delete_form(stack, member), "move_ok": "1", "move_to": "", "no_category": "1"}
    assert form["delete"] == str(ramp["id"])
    told = html.unescape((await member.http.post(CATS, data=form)).text)
    assert "Deleting “Ramp” can change" in told and "Deleting it can" not in told.split("<main", 1)[-1]


async def small_form(stack: Stack, b, what: str) -> tuple[str, dict[str, str]]:
    if what == "cover":
        uid = "11bf83bb-c95b-4b4f-9a56-ce7a1816307a"
        stack.ark.decks[42]["cards"][0]["card"]["uid"] = uid
        return "/decks/42/cover", {
            **next(f for f in await _forms(b) if "was_cover" in f),
            "cover": uid,
        }
    if what == "move":
        stack.ark.folders["alice"] = [{"id": 501, "name": "Kitchen", "private": False}]
        return "/decks/42/move", {
            **next(f for f in await _forms(b) if "folder_id" in f),
            "folder_id": "501",
        }
    form = await main_form(b)
    return "/decks/42/tags", {"csrf": form["csrf"], "save_id": form["save_id"], "name": "budget"}


@pytest.mark.parametrize("what", ["cover", "move", "tag"])
async def test_a_lost_answer_of_a_small_form_says_it_may_have_gone_through(stack: Stack, member, what: str):
    url, form = await small_form(stack, member, what)
    trouble = Trouble(stack)
    trouble.arm("change")
    told = await follow(member, await member.http.post(url, data=form))
    assert trouble.hit == "change"
    assert GONE_THROUGH in told


@pytest.mark.parametrize("what", ["cover", "move", "tag"])
async def test_a_refused_small_form_does_not_say_so(stack: Stack, member, what: str):
    url, form = await small_form(stack, member, what)
    trouble = Trouble(stack)
    trouble.arm("refused")
    told = await follow(member, await member.http.post(url, data=form))
    assert GONE_THROUGH not in told


async def delete_form(stack: Stack, b) -> dict[str, str]:
    page = (await b.http.get(SETTINGS, headers=NAV)).text
    form = re.search(r"<form[^>]*id='catdel'.*?</form>", page, re.S)
    return {**Forms(form[0]).all[0], "action": "delete", "delete": str(category(stack, "Ramp")["id"])}


async def test_deleting_a_category_renamed_elsewhere_asks_again_with_the_new_name(stack: Stack, member):
    form = await delete_form(stack, member)
    ramp = category(stack, "Ramp")
    ramp["name"] = "Rocks"
    for card in stack.ark.decks[42]["cards"]:
        card["categories"] = ["Rocks" if c == "Ramp" else c for c in card.get("categories") or []]
    stack.ark.bump(42)
    sent = {**form, "confirmed": "1", "move_to": "Commander"}
    r = await member.http.post(CATS, data=sent)
    assert r.status_code == 200
    assert "“Ramp” is called “Rocks” now" in html.unescape(r.text)
    assert ramp in stack.ark.decks[42]["categories"]
    asked = next(f for f in Forms(r.text).all if f.get("delete"))
    await follow(
        member, await member.http.post(CATS, data={**asked, "confirmed": "1", "move_to": "Commander"})
    )
    assert ramp not in stack.ark.decks[42]["categories"]


async def test_a_deck_moved_elsewhere_is_not_moved_by_an_old_page(stack: Stack, member):
    stack.ark.folders["alice"] = [
        {"id": 501, "name": "Kitchen", "private": False},
        {"id": 502, "name": "Attic", "private": False},
    ]
    form = next(f for f in await _forms(member) if "folder_id" in f)
    await stack.gw.decks.move_deck("user-1", "42", 502)
    told = await follow(member, await member.http.post("/decks/42/move", data={**form, "folder_id": "501"}))
    assert "it is in “Attic” now. Nothing was moved." in told
    assert stack.ark.deck_folder.get(42) == 502
    form = next(f for f in await _forms(member) if "folder_id" in f)
    await follow(member, await member.http.post("/decks/42/move", data={**form, "folder_id": "501"}))
    assert stack.ark.deck_folder.get(42) == 501


async def test_a_move_to_the_same_folder_is_not_called_moved(stack: Stack, member):
    form = next(f for f in await _forms(member) if "folder_id" in f)
    told = await follow(member, await member.http.post("/decks/42/move", data=form))
    assert "Nothing was moved: the deck is in that folder already." in told


@pytest.mark.parametrize("script", [False, True])
@pytest.mark.parametrize("nth", [1, 2])
async def test_a_name_saved_elsewhere_between_two_reads_is_not_lost(
    stack: Stack, member, nth: int, script: bool
):
    deck = stack.ark.decks[42]
    form = await main_form(member)
    at_read(stack, nth, lambda: deck.update(name="Foreign"))
    r = await member.http.post(SETTINGS, data={**form, "name": "Mine", **({"json": "1"} if script else {})})
    assert r.status_code == 400
    told = r.json()["message"] if script else words(r.text)
    assert "Deck name is now “Foreign”" in told
    assert deck["name"] == "Foreign"
    assert [p for p in stack.gw.db.list_proposals("user-1") if p["state"] == "pending"] == []


@pytest.mark.parametrize("nth", [1, 2])
async def test_package_words_saved_elsewhere_between_two_reads_are_not_lost(stack: Stack, member, nth: int):
    form = await _package(stack, member)
    block = stack.ark.decks[42]["cardPackage"]
    at_read(stack, nth, lambda: block.update(keywords="foreign"))
    r = await member.http.post(PACKAGE, data={**form, "keywords": "mine"})
    assert r.status_code == 400
    assert block["keywords"] == "foreign"
    assert [p for p in stack.gw.db.list_proposals("user-1") if p["state"] == "pending"] == []


@pytest.mark.parametrize("nth", [1, 2])
async def test_undo_does_not_take_back_a_name_saved_between_two_reads(stack: Stack, member, nth: int):
    deck = stack.ark.decks[42]
    done = await _js(member, name="Mine")
    at_read(stack, nth, lambda: deck.update(name="Foreign"))
    got = await _undo(member, done["undo"])
    assert not got["ok"]
    assert deck["name"] == "Foreign"


async def test_undo_of_a_bracket_after_the_format_changed_tells_the_truth(stack: Stack, member):
    deck = stack.ark.decks[42]
    done = await _js(member, edh_bracket="2")
    deck["deckFormat"] = 2
    stack.ark.bump(42)
    got = await _undo(member, done["undo"])
    assert deck["edhBracket"] == 2
    assert "already as it was" not in got["message"]
    assert "stays empty" not in got["message"]
    assert got["message"].startswith("Nothing was undone: the Commander bracket can't be put back")


async def test_a_category_save_names_the_fields_it_made(stack: Stack, member):
    csrf = (await main_form(member))["csrf"]
    ramp = category(stack, "Ramp")
    cid = ramp["id"]
    was = {f"was_name_{cid}": "Ramp", f"was_premier_{cid}": "0"}
    was |= {f"was_not_in_deck_{cid}": "0", f"was_not_in_price_{cid}": "0"}
    ramp["includedInPrice"] = False
    stack.ark.bump(42)
    got = await member.http.post(
        CATS,
        data={
            **was,
            "csrf": csrf,
            "json": "1",
            "action": "save",
            f"name_{cid}": "Mana",
            f"not_in_price_{cid}": "1",
        },
    )
    assert got.json()["ok"], got.text
    assert got.json()["made"] == ["name"]


async def test_two_pages_that_save_at_once_lose_nothing(stack: Stack, member):
    one, two = await main_form(member), await main_form(member)
    got = await asyncio.gather(
        *(
            member.http.post(SETTINGS, data={**f, "name": n, "json": "1"})
            for f, n in ((one, "AA"), (two, "BB"))
        )
    )
    said = {n: json.loads(r.text)["ok"] for n, r in zip(("AA", "BB"), got, strict=True)}
    assert said == {n: n == stack.ark.decks[42]["name"] for n in said}
    assert [p for p in stack.gw.db.list_proposals("user-1") if p["state"] == "pending"] == []


@pytest.mark.parametrize("what", ["cover", "move", "tag"])
async def test_the_same_small_form_twice_gives_one_answer_and_acts_again_after_a_change_elsewhere(
    stack: Stack, member, what: str
):
    url, form = await small_form(stack, member, what)
    deck = stack.ark.decks[42]

    def state() -> object:
        tags = [t["name"] for t in stack.ark.deck_tags.get(42, [])]
        return {"cover": deck.get("customFeatured"), "move": stack.ark.deck_folder.get(42), "tag": tags}[what]

    first = await member.http.post(url, data=form)
    assert "err=" not in first.headers["location"]
    done = state()
    again = await member.http.post(url, data=form)
    assert (again.status_code, again.headers["location"]) == (303, first.headers["location"])
    assert state() == done
    if what == "cover":
        await stack.gw.decks.set_cover("user-1", "42", None)
    elif what == "move":
        await stack.gw.decks.move_deck("user-1", "42", int(form["was_folder"]))
    else:
        now = await stack.gw.decks.get_own_deck("user-1", "42")
        await stack.gw.decks.remove_tag("user-1", "42", int(now.tag_relations[0]["id"]))
    assert state() != done
    await member.http.post(url, data=form)
    assert state() == done


async def test_two_forms_sent_at_once_each_give_their_own_answer(stack: Stack, member):
    one, two = await main_form(member), await main_form(member)
    url = "/decks/42/tags"
    first = {"csrf": one["csrf"], "save_id": one["save_id"], "name": "budget"}
    other = {"csrf": one["csrf"], "save_id": two["save_id"], "name": "tribal"}
    got = await asyncio.gather(*(member.http.post(url, data=f) for f in (first, other, first)))
    assert [r.status_code for r in got] == [303, 303, 303]


async def test_delete_unused_says_what_is_true_when_only_another_one_is_unused(stack: Stack, member):
    add_category(stack, 9101, "Alpha")
    form = await unused_form(member)
    form["unused_names"] = json.dumps(["Alpha"])
    cats = stack.ark.decks[42]["categories"]
    cats[:] = [c for c in cats if c["name"] != "Alpha"]
    add_category(stack, 9102, "Beta")
    told = await follow(member, await member.http.post(CATS, data=form))
    assert "no category of that list is unused any more" in told


async def test_a_half_known_save_is_sent_as_lost(stack: Stack, member, monkeypatch: pytest.MonkeyPatch):
    form = await main_form(member)
    orig = stack.ark.handle
    gone = [False]

    def handle(rq: httpx.Request) -> httpx.Response:
        if gone[0]:
            raise httpx.ReadTimeout("x", request=rq)
        got = orig(rq)
        if rq.method == "PATCH" and "/decks/42/" in rq.url.path:
            gone[0] = True
            raise httpx.ReadTimeout("x", request=rq)
        return got

    stack.gw.decks.client._http = httpx.AsyncClient(transport=httpx.MockTransport(handle))
    got = (await member.http.post(SETTINGS, data={**form, "name": "New", "json": "1"})).json()
    assert not got["ok"] and got["lost"] is True
    assert GONE_THROUGH in got["message"]


async def test_a_category_deleted_again_after_undo_is_not_called_deleted(stack: Stack, member):
    form = {**await delete_form(stack, member), "confirmed": "1", "move_to": "Commander"}
    first = await member.http.post(CATS, data=form)
    assert "ok=category_deleted" in first.headers["location"]
    again = await member.http.post(CATS, data=form)
    assert again.headers["location"] == first.headers["location"]
    add_category(stack, 9201, "Ramp")
    third = await member.http.post(CATS, data=form)
    assert third.status_code == 400
    assert any(c["id"] == 9201 for c in stack.ark.decks[42]["categories"])


async def test_a_tag_removed_again_after_it_came_back_is_not_called_removed(stack: Stack, member):
    await stack.gw.decks.add_tag("user-1", "42", "budget")
    form = next(f for f in await _forms(member) if "relation_id" in f)
    first = await member.http.post("/decks/42/tags", data=form)
    assert "ok=tag_removed" in first.headers["location"]
    again = await member.http.post("/decks/42/tags", data=form)
    assert again.headers["location"] == first.headers["location"]
    await stack.gw.decks.add_tag("user-1", "42", "budget")
    third = await member.http.post("/decks/42/tags", data=form)
    assert third.status_code == 400


async def test_unused_categories_deleted_again_after_one_came_back_are_not_called_deleted(
    stack: Stack, member
):
    add_category(stack, 9101, "Alpha")
    form = {**await unused_form(member), "confirmed": "1"}
    first = await member.http.post(CATS, data=form)
    assert first.status_code == 303
    add_category(stack, 9102, "Alpha")
    stack.ark.decks[42]["cards"][0]["categories"] = ["Alpha"]
    third = await member.http.post(CATS, data=form)
    assert third.status_code == 400


async def test_a_saved_form_sent_again_while_archidekt_is_down_gets_its_first_answer(stack: Stack, member):
    form = {**await main_form(member), "name": "One"}
    first = await member.http.post(SETTINGS, data=form)

    def down(rq: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("x", request=rq)

    stack.gw.decks.client._http = httpx.AsyncClient(transport=httpx.MockTransport(down))
    again = await member.http.post(SETTINGS, data=form)
    assert (again.status_code, again.headers["location"]) == (303, first.headers["location"])


@pytest.mark.parametrize("alone", [True, False])
async def test_an_empty_sideboard_deleted_twice_gets_its_first_answer(stack: Stack, member, alone: bool):
    add_category(stack, 9101, "Sideboard")
    if alone:
        sent = {**await delete_form(stack, member), "delete": "9101", "was_name": "Sideboard"}
    else:
        sent = await unused_form(member)
    sent["confirmed"] = "1"
    first = await member.http.post(CATS, data=sent)
    assert first.status_code == 303
    again = await member.http.post(CATS, data=sent)
    assert (again.status_code, again.headers.get("location")) == (303, first.headers["location"])


async def test_package_settings_sent_again_after_another_field_changed_get_their_first_answer(
    stack: Stack,
):
    member, token = await _member(stack)
    made = await _browser_apply(stack.h, (await _new_package(stack, token))["proposal_id"])
    deck_id = str(made["result"]["deck_id"])
    page = (await member.http.get(f"/decks/{deck_id}/settings", headers=NAV)).text
    form = next(f for f in Forms(page).all if "was_keywords" in f)
    sent = {**form, "keywords": "fetches"}
    url = f"/decks/{deck_id}/package-settings"
    first = await member.http.post(url, data=sent)
    assert first.status_code == 303
    stack.ark.decks[int(deck_id)]["cardPackage"]["budget"] = 1
    again = await member.http.post(url, data=sent)
    assert (again.status_code, again.headers.get("location")) == (303, first.headers["location"])
    assert stack.ark.decks[int(deck_id)]["cardPackage"]["budget"] == 1
    await member.aclose()


async def test_a_form_stored_a_little_differently_gets_its_first_answer_again(stack: Stack, member):
    deck = stack.ark.decks[42]
    deck["edhBracket"] = 3
    for typed in ({"name": "Two   words"}, {"deck_format": "modern", "edh_bracket": "4"}):
        form = {**await main_form(member), **typed}
        first = await member.http.post(SETTINGS, data=form)
        if "name" in typed:
            deck["name"] = "Two words"
            stack.ark.bump(42)
        held = dict(deck)
        again = await member.http.post(SETTINGS, data=form)
        assert first.status_code == again.status_code == 303, typed
        assert again.headers["location"] == first.headers["location"]
        assert (deck["name"], deck["edhBracket"]) == (held["name"], held["edhBracket"])


async def test_the_cover_left_to_archidekt_twice_gets_its_first_answer(stack: Stack, member):
    url, form = await small_form(stack, member, "cover")
    await member.http.post(url, data=form)
    deck = stack.ark.decks[42]
    chosen = deck["customFeatured"]
    _url, form = await small_form(stack, member, "cover")
    form = {**form, "cover": "", "card": ""}
    first = await member.http.post(url, data=form)
    assert not deck["customFeatured"]
    deck["featured"] = chosen
    stack.ark.bump(42)
    again = await member.http.post(url, data=form)
    assert not deck["customFeatured"] and first.status_code == again.status_code == 303
    assert again.headers["location"] == first.headers["location"]
