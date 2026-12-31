from __future__ import annotations

from mtg_gateway.saves import FORM_FIELD

from .conftest import Stack
from .test_deck_extras import _member, _post, _templates, stack_options

__all__ = ["stack_options"]


async def test_a_card_filed_by_its_type_can_be_locked_by_that_name(stack: Stack) -> None:
    ark = stack.ark
    _templates(ark)
    ark.account.templates["alice"].append(
        {"id": 13, "name": "Sorcery", "includedInDeck": True, "includedInPrice": True, "isPremier": False}
    )
    for row in ark.decks[42]["cards"]:
        if row["card"]["oracleCard"]["name"] == "Cultivate":
            row["categories"] = []
            row["card"]["oracleCard"]["defaultCategory"] = None
    b, _token = await _member(stack)
    try:
        page = (await b.http.get("/decks/42/lock?card=Cultivate")).text
        box = page[page.index("id='lock'") :]
        assert (
            "Sorcery" in box[: box.index("class='acts")]
            and "no category" not in box[: box.index("class='acts")]
        )
        r = await _post(b, "/decks/42/lock", card="Cultivate")
        assert r.status_code == 303, r.text[:2000]
    finally:
        await b.aclose()


async def test_the_new_package_box_sends_one_number_per_form(stack: Stack) -> None:
    b, _token = await _member(stack)
    try:
        page = (await b.http.get("/decks/new-package")).text
        form = page[page.index("id='npf'") :]
        form = form[: form.index("</form>")]
        assert form.count(f"name='{FORM_FIELD}'") == 1
    finally:
        await b.aclose()
