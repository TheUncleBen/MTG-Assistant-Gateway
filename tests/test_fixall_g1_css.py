from __future__ import annotations

import pytest

from mtg_gateway import cardsearch_view, collection, deckpage, smallpage, theme


@pytest.mark.parametrize(
    "css",
    [
        theme.CSS,
        theme.CARD_MENU_CSS,
        smallpage.CSS,
        collection.COLLECTION_CSS,
        cardsearch_view.CARDS_CSS,
        deckpage.DECK_CSS,
    ],
    ids=["theme", "card-menu", "small-page", "collection", "card-search", "deck-page"],
)
def test_every_block_of_a_style_sheet_that_opens_is_closed(css: str) -> None:
    depth = 0
    for at, letter in enumerate(css):
        depth += (letter == "{") - (letter == "}")
        assert depth >= 0, css[max(0, at - 200) : at + 1]
    assert depth == 0
