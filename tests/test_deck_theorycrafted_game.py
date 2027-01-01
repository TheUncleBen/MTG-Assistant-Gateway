from __future__ import annotations

import pytest

from mtg_gateway.decks import DeckError, details_payload, parse_details

from .conftest import Stack
from .test_decks_and_proxy import call, linked_user, structured
from .track_a_helpers import apply_any


def test_the_two_settings_parse_and_send_archidekts_fields() -> None:
    got = parse_details({"theorycrafted": True, "game": "Arena"})
    assert got == {"theorycrafted": True, "game": "arena"}
    assert details_payload(got) == {"theorycrafted": True, "game": 3}
    assert details_payload(parse_details({"game": "any"})) == {"game": None}
    assert details_payload(parse_details({"game": "paper"})) == {"game": 1}
    assert details_payload(parse_details({"game": "mtgo"})) == {"game": 2}


@pytest.mark.parametrize(
    "bad", [{"theorycrafted": "yes"}, {"game": "commander"}, {"game": 3}, {"game": True}]
)
def test_a_bad_value_is_refused(bad: dict) -> None:
    with pytest.raises(DeckError):
        parse_details(bad)


async def test_propose_apply_read_back_and_restore(stack: Stack) -> None:
    h, ark = stack.h, stack.ark
    token = await linked_user(stack)
    p = structured(
        await call(
            h,
            token,
            "propose_deck_details",
            {"deck_id": "42", "details": {"theorycrafted": True, "game": "arena"}},
        )
    )
    assert p["ok"] and p["kind"] == "details", p
    assert set(p["diff"].splitlines()) == {"Theorycrafted: no → yes", "Game type: Any → Arena"}, p["diff"]
    a = await apply_any(h, token, p["proposal_id"])
    assert a["ok"] and a["state"] == "applied" and a["result"]["verified"] is True, a
    assert [u for u in ark.updates if u["deck_id"] == 42] == [
        {"deck_id": 42, "theorycrafted": True, "game": 3}
    ]
    assert ark.decks[42]["theorycrafted"] is True and ark.decks[42]["game"] == 3
    r = structured(await call(h, token, "propose_restore_snapshot", {"snapshot_id": a["snapshot_id"]}))
    assert r["ok"], r
    assert {"Theorycrafted: yes → no", "Game type: Arena → Any"} <= set(r["diff"].splitlines()), r["diff"]
    a2 = await apply_any(h, token, r["proposal_id"])
    assert a2["ok"] and a2["result"]["verified"] is True, a2
    assert ark.decks[42]["theorycrafted"] is False and ark.decks[42].get("game") is None


async def test_the_theorycrafted_help_explains_archidekts_view(stack: Stack) -> None:
    from .test_companion import NAV, linked_browser

    b = await linked_browser(stack)
    try:
        page = (await b.http.get("/decks/42/settings", headers=NAV)).text
        assert "Left out of Archidekt’s “In decks” view unless you choose to show it." in page
        assert "Not included by default" not in page
    finally:
        await b.aclose()


async def test_the_settings_page_shows_and_saves_both(stack: Stack) -> None:
    import re

    from .test_companion import NAV, linked_browser

    ark = stack.ark
    b = await linked_browser(stack)
    try:
        page = (await b.http.get("/decks/42/settings", headers=NAV)).text
        assert "<label for='theorycrafted'>Theorycrafted</label>" in page
        assert "<input type='hidden' name='theorycrafted_shown' value='1'>" in page
        assert "<select id='game' name='game'><option value='any' selected>Any</option>" in page
        assert "<option value='arena'>Arena</option>" in page
        csrf = re.search(r"name='csrf' value='([0-9a-f]+)'", page).group(1)
        base = {"csrf": csrf, "name": ark.decks[42]["name"], "description": ""}
        r = await b.http.post(
            "/decks/42/settings",
            data={**base, "theorycrafted_shown": "1", "theorycrafted": "1", "game": "paper"},
            headers=NAV,
        )
        assert r.status_code == 303, r.text
        assert ark.decks[42]["theorycrafted"] is True and ark.decks[42]["game"] == 1
        sent = len(ark.updates)
        r = await b.http.post("/decks/42/settings", data={**base, "private": "1"}, headers=NAV)
        assert all("theorycrafted" not in u and "game" not in u for u in ark.updates[sent:]), ark.updates
        assert ark.decks[42]["theorycrafted"] is True and ark.decks[42]["game"] == 1
    finally:
        await b.aclose()


async def test_a_new_deck_takes_both(stack: Stack) -> None:
    h, ark = stack.h, stack.ark
    token = await linked_user(stack)
    p = structured(
        await call(
            h,
            token,
            "propose_new_deck",
            {
                "name": "Arena brew",
                "deck_format": "standard",
                "decklist_text": "4 Opt\n",
                "theorycrafted": True,
                "game": "arena",
            },
        )
    )
    assert p["ok"], p
    assert (
        p["diff"].splitlines()[0] == "New Standard deck “Arena brew” (4 cards, private, theorycrafted, Arena)"
    )
    a = await apply_any(h, token, p["proposal_id"])
    assert a["ok"] and a["result"]["verified"] is True, a
    made = ark.decks[int(a["result"]["deck_id"])]
    assert made["theorycrafted"] is True and made["game"] == 3
    bad = structured(
        await call(h, token, "propose_new_deck", {"name": "x", "decklist_text": "1 Opt", "game": "vintage"})
    )
    assert bad["ok"] is False, bad


async def test_the_new_deck_box_has_both(stack: Stack) -> None:
    import re

    from .test_companion import NAV, linked_browser

    b = await linked_browser(stack)
    try:
        page = (await b.http.get("/decks", headers=NAV)).text
        assert "<input type='checkbox' name='theorycrafted' value='1'>" in page
        assert "<select id='game' name='game'><option value='any' selected>Any</option>" in page
        csrf = re.search(r"name='csrf' value='([0-9a-f]+)'", page).group(1)
        r = await b.http.post(
            "/decks/new",
            data={
                "csrf": csrf,
                "name": "Paper",
                "format": "commander",
                "game": "paper",
                "theorycrafted": "1",
            },
            headers=NAV,
        )
        assert r.status_code == 303, r.text
        made = max(stack.ark.decks)
        assert stack.ark.decks[made]["game"] == 1 and stack.ark.decks[made]["theorycrafted"] is True
    finally:
        await b.aclose()


async def test_the_settings_page_has_one_element_per_id(stack: Stack) -> None:
    import re
    from collections import Counter

    from .test_companion import NAV, linked_browser

    b = await linked_browser(stack)
    try:
        page = (await b.http.get("/decks/42/settings", headers=NAV)).text
        twice = [i for i, n in Counter(re.findall(r"\bid='([^']+)'", page)).items() if n > 1]
        assert twice == [], twice
        assert "<a href='#ds-main'>Main settings</a>" in page and "id='ds-main'" in page
    finally:
        await b.aclose()


async def test_a_stale_settings_page_sends_only_what_the_member_changed(stack: Stack) -> None:
    import re

    from .test_companion import NAV, linked_browser

    ark = stack.ark
    b = await linked_browser(stack)
    try:
        page = (await b.http.get("/decks/42/settings", headers=NAV)).text
        csrf = re.search(r"name='csrf' value='([0-9a-f]+)'", page).group(1)
        was = dict(re.findall(r"<input type='hidden' name='(was_[a-z_]+)' value='([^']*)'>", page))
        assert {"was_private", "was_unlisted", "was_theorycrafted", "was_game", "was_name"} <= set(was), was
        ark.decks[42].update(theorycrafted=True, game=3, unlisted=True, description="Changed elsewhere")
        name = ark.decks[42]["name"]
        form = {
            **was,
            "csrf": csrf,
            "name": name + " v2",
            "description": "",
            "theorycrafted_shown": "1",
            "game": "any",
            "deck_format": was["was_deck_format"],
        }
        r = await b.http.post("/decks/42/settings", data=form, headers=NAV)
        assert r.status_code == 303, r.text
        assert ark.updates[-1] == {"deck_id": 42, "name": name + " v2"}, ark.updates[-1]
        d = ark.decks[42]
        assert d["theorycrafted"] is True and d["game"] == 3 and d["unlisted"] is True
        assert d["description"] == "Changed elsewhere"
        clash = {**form, "name": name + " v2", "game": "paper"}
        r = await b.http.post("/decks/42/settings", data=clash, headers=NAV)
        assert r.status_code == 400 and "Game type is now Arena. Nothing was saved." in r.text
        assert d["game"] == 3
        r = await b.http.post("/decks/42/settings", data={**clash, "was_game": "arena"}, headers=NAV)
        assert r.status_code == 303, r.text
        assert d["game"] == 1 and d["theorycrafted"] is True
        sent = len(ark.updates)
        r = await b.http.post("/decks/42/settings", data={**form, "name": name}, headers=NAV)
        assert len(ark.updates) == sent and "nothing to save" in r.text.lower(), r.text[-600:]
    finally:
        await b.aclose()


@pytest.mark.parametrize(
    ("text", "says"),
    [
        ("".join(f"1 Card {i} [C{i}{{noPrice}}]\n" for i in range(101)), "at most 100"),
        ("1 Opt [" + "L" * 61 + "{noPrice}]\n", "1 to 60 characters"),
    ],
)
async def test_a_new_decks_flagged_categories_are_held_to_the_category_limits(
    stack: Stack, text: str, says: str
) -> None:
    h = stack.h
    token = await linked_user(stack)
    p = structured(
        await call(
            h, token, "propose_new_deck", {"name": "Big", "deck_format": "commander", "decklist_text": text}
        )
    )
    assert p["ok"] is False and says in p.get("error", "") + p.get("message", ""), p


async def test_two_flagged_categories_that_differ_only_in_capitals_are_named(stack: Stack) -> None:
    token = await linked_user(stack)
    text = "1 Island [Ramp{noPrice}]\n1 Forest [ramp{noPrice}{top}]\n"
    asked = {"name": "Big", "deck_format": "commander", "decklist_text": text}
    p = structured(await call(stack.h, token, "propose_new_deck", asked))
    assert p["ok"] and "Category “ramp”" in p["diff"] and "Premier on, Not in price on." in p["diff"], p
