from __future__ import annotations

import asyncio
import re

import httpx
import pytest

from mtg_gateway import browse, saves
from mtg_gateway.deck_stats import compare
from mtg_gateway.decklist import DecklistError, clean_category, parse_decklist, to_text

from .conftest import Stack, stack_with
from .test_approval_modes import SHIPPED
from .test_decks_and_proxy import call, linked_user, structured
from .test_folder_move_delete import _browser, _setup

stack_options = stack_with(SHIPPED)
NAV = {"Sec-Fetch-Mode": "navigate", "Sec-Fetch-Site": "same-origin"}


def _rows(text: str) -> list[tuple[str, int, list[str]]]:
    return [(c.name, c.quantity, c.categories) for c in parse_decklist(text)]


def test_two_lines_of_one_printing_keep_their_own_categories() -> None:
    text = "2 Island (cmr) 512 [Ramp]\n1 Island (cmr) 512 [Draw]\n3 Island (cmr) 512 [Ramp]\n"
    assert _rows(text) == [("Island", 5, ["Ramp"]), ("Island", 1, ["Draw"])]
    assert to_text(parse_decklist(text)) == "5 Island (cmr) 512 [Ramp]\n1 Island (cmr) 512 [Draw]\n"
    assert _rows("1 Opt [Draw,Blue]\n1 Opt [Blue,Draw]") == [
        ("Opt", 1, ["Draw", "Blue"]),
        ("Opt", 1, ["Blue", "Draw"]),
    ]


def test_side_and_maybeboard_copies_of_one_card_stay_apart() -> None:
    cards = parse_decklist("1 Sol Ring\nSideboard\n1 Opt\nMaybeboard\n2 Opt\n")
    assert [(c.name, c.quantity, c.board) for c in cards[1:]] == [
        ("Opt", 1, "Sideboard"),
        ("Opt", 2, "Maybeboard"),
    ]


async def test_a_new_deck_from_a_pasted_list_has_one_row_for_each_category(stack: Stack) -> None:
    token = await linked_user(stack)
    text = "1 Sol Ring (cmr) 472 [Ramp]\n2 Sol Ring (cmr) 472 [Artifact]\n"
    p = structured(
        await call(
            stack.h,
            token,
            "propose_new_deck",
            {"name": "Two rows", "format": "commander", "decklist_text": text},
        )
    )
    done = await stack.gw.decks.apply("user-1", p["proposal_id"], via="browser", version=p["version"])
    assert done["state"] == "applied", done
    made = stack.ark.decks[max(stack.ark.decks)]["cards"]
    assert sorted((c["quantity"], tuple(c["categories"])) for c in made) == [
        (1, ("Ramp",)),
        (2, ("Artifact",)),
    ]


def test_a_category_name_keeps_its_brackets_in_the_text_form() -> None:
    text = "1 Sol Ring (cmr) 472 *F* [Ramp [2]{top},Draw]\n"
    card = parse_decklist(text)[0]
    assert card.categories == ["Ramp [2]", "Draw"] and card.flags == {"Ramp [2]": {"top"}}
    assert to_text([card]) == "1 Sol Ring (cmr) 472 *F* [Ramp [2],Draw]\n"
    assert clean_category("Ramp [2]") == "Ramp [2]"
    for broken in ("Ramp [2", "Ramp 2]", "a ]b[ c"):
        safe = clean_category(broken)
        assert "[" not in safe and "]" not in safe
        assert parse_decklist(f"1 Opt [{safe}]")[0].categories == [safe]


def test_a_list_that_is_too_long_is_called_a_list_with_a_comma_in_the_number() -> None:
    with pytest.raises(DecklistError) as exc:
        parse_decklist("\n".join(["1 Sol Ring"] * 5001))
    assert str(exc.value) == "this list has more than 5,000 lines"


def test_the_most_copies_of_one_line_can_be_named_by_the_caller() -> None:
    for line in ("401 Forest", "1000x Forest"):
        with pytest.raises(DecklistError) as exc:
            parse_decklist(line, most=400)
        assert "a whole number from 1 to 400" in str(exc.value)
    assert parse_decklist("400 Forest", most=400)[0].quantity == 400
    assert parse_decklist("999 Forest")[0].quantity == 999


def test_compare_adds_up_every_spelling_of_one_card() -> None:
    out = compare({"Forest": 15, "Fire // Ice": 2}, {"Forest": 10, "forest": 5, "Fire": 1, "fire // ice": 1})
    assert out["changed"] == [] and out["added"] == [] and out["removed"] == []
    assert out["summary"]["basic_land_changes"] == [] and out["summary"]["kept"] == 2
    out = compare({"Forest": 10, "forest": 5}, {"Forest": 12})
    assert out["changed"] == [{"name": "Forest", "before": 15, "after": 12}]


@pytest.mark.parametrize(("before", "after"), [(10, 20), (20, 10)])
def test_kept_counts_the_copies_both_decks_have(before: int, after: int) -> None:
    out = compare({"Relentless Rats": before, "Sol Ring": 1}, {"Relentless Rats": after, "Sol Ring": 1})
    assert out["summary"]["kept"] == 11


async def test_compare_with_a_pasted_list_adds_up_the_lines_of_one_card(stack: Stack) -> None:
    await linked_user(stack)
    b, _csrf = await _browser(stack)
    try:
        deck = await stack.gw.decks.get_deck("user-1", "42")
        n = deck.counts_by_name()["Forest"]
        paste = f"{n - 5} Forest (cmr) 510\n5 forest (znr) 384\n15 Island\n"
        page = (await b.http.get("/decks/42/compare", params={"paste": paste})).text
        assert "Forest" not in re.sub(r"<(script|style|textarea).*?</\1>|<[^>]+>", " ", page, flags=re.S)
    finally:
        await b.aclose()


def _lose(stack: Stack, path: str, *, at: int, how: str, unread: bool = False) -> None:
    seen = {"n": 0}
    real = stack.ark.handle

    def handle(request: httpx.Request) -> httpx.Response:
        if request.method != "GET" and re.search(path, request.url.path):
            seen["n"] += 1
            if seen["n"] == at:
                real(request)
                stack.ark.fail_deck_reads = unread
                if how == "timeout":
                    raise httpx.ReadTimeout("no answer", request=request)
                return httpx.Response(int(how), text="Bad gateway")
        return real(request)

    stack.gw.decks.client._http = httpx.AsyncClient(transport=httpx.MockTransport(handle))


@pytest.mark.parametrize("how", ["timeout", "502"])
async def test_a_move_whose_answer_is_lost_names_the_deck_that_may_have_moved(stack: Stack, how: str) -> None:
    await linked_user(stack)
    ids = _setup(stack)
    b, csrf = await _browser(stack)
    try:
        await b.http.get("/decks", headers=NAV)
        _lose(stack, r"mass", at=2, how=how)
        r = await b.http.post(
            "/decks/bulk",
            data={
                "csrf": csrf,
                "do": "move",
                "folder_id": str(ids["archive"]),
                "deck_id": ["42", "202", "201"],
            },
        )
        page = (await b.http.get(r.headers["location"], headers=NAV)).text
        assert stack.ark.deck_folder[202] == ids["archive"] and stack.ark.deck_folder[201] == ids["precons"]
        assert "1 deck changed, then it stopped: " in page
        assert "“Loose deck” was being sent when it stopped, so it may have gone through too." in page
    finally:
        await b.aclose()


@pytest.mark.parametrize("read_again", [True, False])
async def test_a_visibility_change_whose_answer_is_lost_is_read_back_or_names_the_deck(
    stack: Stack, read_again: bool
) -> None:
    await linked_user(stack)
    _setup(stack)
    b, csrf = await _browser(stack)
    try:
        await b.http.get("/decks", headers=NAV)
        _lose(stack, r"/decks/202/", at=1, how="timeout", unread=not read_again)
        r = await b.http.post(
            "/decks/bulk",
            data={"csrf": csrf, "do": "visibility", "visibility": "private", "deck_id": ["42", "202", "201"]},
        )
        stack.ark.fail_deck_reads = False
        page = (await b.http.get(r.headers["location"], headers=NAV)).text
        assert stack.ark.decks[202]["private"] is True, page
        if read_again:
            assert "Visibility set on 3 decks." in page
            return
        assert "1 deck changed, then it stopped: " in page
        assert "“Loose deck” was being sent when it stopped, so it may have gone through too." in page
    finally:
        await b.aclose()


async def test_a_move_that_was_refused_before_it_was_sent_names_no_deck(stack: Stack) -> None:
    await linked_user(stack)
    ids = _setup(stack)
    b, csrf = await _browser(stack)
    try:
        await b.http.get("/decks", headers=NAV)
        stack.ark.fail_deck_reads = True
        r = await b.http.post(
            "/decks/bulk",
            data={"csrf": csrf, "do": "move", "folder_id": str(ids["archive"]), "deck_id": ["42"]},
        )
        stack.ark.fail_deck_reads = False
        page = (await b.http.get(r.headers["location"], headers=NAV)).text
        assert "may have gone through too" not in page
    finally:
        await b.aclose()


NUMBER = re.compile(r"id='ndf'.*?name='save_id' value='([0-9a-f]+)'", re.S)


async def test_the_new_deck_form_sent_twice_makes_one_deck(stack: Stack) -> None:
    await linked_user(stack)
    b, csrf = await _browser(stack)
    try:
        page = (await b.http.get("/decks/new", headers=NAV)).text
        number = NUMBER.search(page)
        assert number, "the form has no number"
        data = {"csrf": csrf, "save_id": number.group(1), "name": "Only once", "format": "commander"}
        had = set(stack.ark.decks)
        both = await asyncio.gather(*(b.http.post("/decks/new", data=data) for _ in range(2)))
        again = await b.http.post("/decks/new", data=data)
        assert {r.status_code for r in (*both, again)} == {303}
        assert len({r.headers["location"] for r in (*both, again)}) == 1
        assert len(set(stack.ark.decks) - had) == 1
        other = await b.http.post("/decks/new", data={**data, "name": "Another"})
        assert other.status_code == 303 and len(set(stack.ark.decks) - had) == 2
        assert NUMBER.search((await b.http.get("/decks/new", headers=NAV)).text).group(1) != number.group(1)
    finally:
        await b.aclose()


async def test_a_new_deck_form_from_before_a_restart_makes_nothing_and_keeps_what_was_typed(
    stack: Stack,
) -> None:
    await linked_user(stack)
    b, csrf = await _browser(stack)
    try:
        had = set(stack.ark.decks)
        data = {"csrf": csrf, "save_id": "0" * 24, "name": "From before", "format": "commander"}
        r = await b.http.post("/decks/new", data=data)
        assert r.status_code == 409 and "value='From before'" in r.text
        assert "it is not known whether this was made already" in r.text
        assert set(stack.ark.decks) == had
        fresh = NUMBER.search(r.text)
        assert fresh and fresh.group(1).startswith(saves.BOOT)
        r = await b.http.post("/decks/new", data={**data, "save_id": fresh.group(1)})
        assert r.status_code == 303 and len(set(stack.ark.decks) - had) == 1
    finally:
        await b.aclose()


async def test_a_refused_new_deck_can_be_sent_again(stack: Stack) -> None:
    await linked_user(stack)
    b, csrf = await _browser(stack)
    try:
        data = {
            "csrf": csrf,
            "save_id": saves.BOOT + "a" * 16,
            "name": "Try again",
            "format": "commander",
            "folder_id": "999999",
        }
        first = await b.http.post("/decks/new", data=data)
        second = await b.http.post("/decks/new", data=data)
        assert first.status_code == second.status_code == 400
    finally:
        await b.aclose()


@pytest.mark.parametrize("field", ["save_id", "menu_id"])
async def test_a_clone_sent_twice_makes_one_deck(stack: Stack, field: str) -> None:
    await linked_user(stack)
    b, csrf = await _browser(stack)
    try:
        had = set(stack.ark.decks)
        number = saves.BOOT + "b" * 16 if field == "save_id" else "c" * 24
        data = {"csrf": csrf, field: number}
        both = await asyncio.gather(*(b.http.post("/decks/42/clone", data=data) for _ in range(2)))
        assert {r.status_code for r in both} == {303}, [r.text[:300] for r in both]
        assert len({r.headers["location"] for r in both}) == 1
        assert len(set(stack.ark.decks) - had) == 1
    finally:
        await b.aclose()


async def test_a_new_package_form_with_a_number_sent_twice_makes_one_package(stack: Stack) -> None:
    await linked_user(stack)
    b, csrf = await _browser(stack)
    try:
        had = set(stack.ark.decks)
        data = {"csrf": csrf, "save_id": saves.BOOT + "d" * 16, "name": "Rocks", "keywords": "rocks"}
        both = await asyncio.gather(*(b.http.post("/decks/new-package", data=data) for _ in range(2)))
        assert {r.status_code for r in both} == {303}, [r.text[:300] for r in both]
        assert len(set(stack.ark.decks) - had) == 1
    finally:
        await b.aclose()


@pytest.mark.parametrize("known", [False, None, True])
def test_a_profile_without_decks_uses_the_shared_empty_state(known: bool | None) -> None:
    html = browse.profile_empty_html("<b>o", known)
    assert html.startswith("<div class='ui-empty panel'><p class='t'>") and "<h2" not in html
    assert "“&lt;b&gt;o”" in html


async def test_homes_decks_name_the_folder_they_are_in(stack: Stack) -> None:
    await linked_user(stack)
    ids = _setup(stack)
    b, _csrf = await _browser(stack)
    try:
        await b.http.get("/decks", headers=NAV)
        html = (await b.http.get("/api/decks/mine?shape=recent")).json()["html"]
        assert re.search(rf"data-deck-id='42' [^>]*data-folder='{ids['brews']}'", html), html
    finally:
        await b.aclose()


def test_a_single_bracket_in_a_category_does_not_refuse_the_list() -> None:
    assert _rows("1 Sol Ring [Ramp [2]\n1 Opt [Draw]") == [("Sol Ring", 1, ["Ramp [2"]), ("Opt", 1, ["Draw"])]


@pytest.mark.parametrize(
    ("written", "kept"),
    [
        ("[Ramp 2]]", ["Ramp 2]"]),
        ("[a [b [c]]]", ["a [b [c]]"]),
        ("[Ramp 2],Draw]", ["Ramp 2]", "Draw"]),
        ("[a [b [c]],Draw]", ["a [b [c]]", "Draw"]),
    ],
)
def test_a_closing_bracket_too_many_does_not_refuse_the_list(written: str, kept: list[str]) -> None:
    assert _rows(f"1 Sol Ring {written}\n1 Opt [Draw]") == [("Sol Ring", 1, kept), ("Opt", 1, ["Draw"])]


async def test_a_new_deck_that_failed_is_tried_again_by_the_same_form(stack: Stack) -> None:
    await linked_user(stack)
    b, csrf = await _browser(stack)
    orig = stack.ark.transport.handler
    refuse = {"on": True}

    async def handler(req: httpx.Request) -> httpx.Response:
        if refuse["on"] and req.method == "POST" and "/api/decks" in req.url.path:
            return httpx.Response(400, json={"error": "no"}, request=req)
        return orig(req)

    stack.ark.transport.handler = handler
    try:
        had = set(stack.ark.decks)
        data = {"csrf": csrf, "save_id": saves.BOOT + "d" * 16, "name": "Second try", "format": "commander"}
        first = await b.http.post("/decks/new", data=data)
        assert "/proposals/" in first.headers["location"] and set(stack.ark.decks) == had
        refuse["on"] = False
        second = await b.http.post("/decks/new", data=data)
        assert second.headers["location"] != first.headers["location"]
        assert len(set(stack.ark.decks) - had) == 1
    finally:
        stack.ark.transport.handler = orig
        await b.aclose()


async def test_tiles_of_a_members_page_know_it_also_after_load_more(stack: Stack) -> None:
    from mtg_gateway import browse as page

    found = {"decks": [{"id": 1, "name": "A", "owner": "bo"}], "has_more": True}
    query = page.read_query({"owner": "bo"})
    assert "&amp;member=1" in page.search_results_html(found, query, view="grid", member=True)
    assert "member=1" not in page.search_results_html(found, query, view="grid")
    assert page.on_owner_page(found["decks"])[0]["owner_page"] is True


def test_card_tiles_say_a_doubled_name_once_and_keep_the_dash_with_its_word() -> None:
    from mtg_gateway.cardsearch_view import card_row_html, card_tile_html

    card = {"name": "Aesi, Tyrant // Aesi, Tyrant", "type_line": "Legendary Creature \u2014 Serpent"}
    for html in (card_tile_html(card, can_add=True, reason=""), card_row_html(card, can_add=True, reason="")):
        assert "data-card='Aesi, Tyrant // Aesi, Tyrant'" in html
        assert "data-add='Aesi, Tyrant // Aesi, Tyrant'" in html
        assert ">Aesi, Tyrant<" in html and ">Aesi, Tyrant // " not in html
        assert "Creature\u00a0\u2014 Serpent" in html
    split = card_tile_html({"name": "Fire // Ice"}, can_add=True, reason="")
    assert ">Fire // Ice<" in split
