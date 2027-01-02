from __future__ import annotations

from pathlib import Path

import pytest

from mtg_gateway import companion, companion_settings, deck_bulk
from mtg_gateway.theme import icon

from .conftest import Stack
from .test_companion import NAV
from .test_round8_g9_asked import CATS
from .test_round8_g9_settings import cat_form, member, words

__all__ = ["member"]


def test_a_kept_snapshot_is_described_in_one_way() -> None:
    for module in (companion, companion_settings):
        assert "from just before" not in Path(str(module.__file__)).read_text()
    kept = "A snapshot of the deck as it was before is under History"
    told = [*companion.SETTINGS_OK_MESSAGES.items(), *companion.DECK_OK_MESSAGES.items()]
    said = {k: text for k, text in told if "snapshot" in text and k != "categories"}
    assert len(said) >= 9 and all(kept in text for text in said.values()), said


@pytest.mark.parametrize(("name", "label"), [("Ramp", "Its cards"), ("Commander", "Its card")])
async def test_without_scripts_the_cards_of_a_category_are_asked_for_as_in_the_box(
    stack: Stack, member, name: str, label: str
) -> None:
    form = await cat_form(member)
    gone = next(
        k.removeprefix("was_name_") for k, v in form.items() if k.startswith("was_name_") and v == name
    )
    data = {"csrf": form["csrf"], "action": "delete", "delete": gone}
    ask = await member.http.post(CATS, data=data, headers=NAV)
    many = label.endswith("s")
    assert f"<label class='mv' for='move_to'>{label}</label>" in ask.text, words(ask.text)
    assert f"<option value=' '>{'Stay' if many else 'Stays'}, without a category</option>" in ask.text


async def test_a_category_outside_the_deck_says_that_its_cards_join_it(stack: Stack, member) -> None:
    ramp = next(c for c in stack.ark.decks[42]["categories"] if c["name"] == "Ramp")
    ramp["includedInDeck"] = False
    form = await cat_form(member)
    data = {"csrf": form["csrf"], "action": "delete", "delete": str(ramp["id"])}
    ask = await member.http.post(CATS, data=data, headers=NAV)
    assert "<option value=' '>Join the deck, without a category</option>" in ask.text, words(ask.text)


def test_moving_and_visibility_have_pictures_of_their_own_for_several_decks() -> None:
    page = deck_bulk.bulk_html("token", {"folders": []}, "/decks")
    move, sight = (page.split(words)[0].rsplit("<svg", 1)[1] for words in ("Move to folder…", "Visibility…"))
    assert move.startswith(icon("moveto").split("<svg", 1)[1].split("</svg>")[0])
    assert sight.startswith(icon("user").split("<svg", 1)[1].split("</svg>")[0])
    assert icon("moveto") in page.split('value="move"')[-1].split("value='move'")[-1]


async def test_watch_has_the_eye_and_the_criteria_field_says_what_it_does(stack: Stack, member) -> None:
    page = (await member.http.get("/cards?q=sol", headers=NAV)).text
    assert f"{icon('eye')}<span>Watch</span>" in page and f"{icon('bookmark')}<span>Watch" not in page
    assert "<label class='lbl' for='p-is'>Add a criterion</label>" in page
    assert "<h3 class='sub'>Criteria</h3>" in page


async def test_a_commander_left_without_its_category_is_told_to_be_one_no_longer(
    stack: Stack, member
) -> None:
    form = await cat_form(member)
    gone = next(
        k.removeprefix("was_name_") for k, v in form.items() if k.startswith("was_name_") and v == "Commander"
    )
    data = {"csrf": form["csrf"], "action": "delete", "delete": gone, "move_ok": "1", "move_to": " "}
    ask = await member.http.post(CATS, data=data, headers=NAV)
    said = words(ask.text)
    assert "It is no longer a commander, unless its other category makes it one." in said, said
    assert "makes it a commander" not in said and "makes them commanders" not in said
