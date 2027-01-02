from __future__ import annotations

import pytest

from .test_cards_browser import PRINTINGS, ROWS
from .test_round8_g9_cards_browser import _deck, _said, cards_html, chat
from .waits import frame

pytest.importorskip("playwright")

__all__ = ["chat"]

FORM = """() => { const at = q => { const e = document.querySelector(q), b = e.getBoundingClientRect();
  return [b.left, b.top, b.right, b.bottom].map(Math.round); };
  return { back: at('#back'), name: at('#dname'), pic: at('#detail .body img.big'), facts: at('#dcap'),
    text: at('#dtext'), link: at('#dacts a') }; }"""


def _card(chat, kind: str, **kw):
    kw = {"pictures": True, **kw}
    if kind == "deck-card":
        page, card = _deck(chat, **kw)
        press = ".cardrow"
    else:
        rows = {"rows": ROWS} if kind == "picker-card" else {"printings": PRINTINGS}
        meta = {"mtg/card": rows}
        page, card = chat(cards_html(kind), {"structuredContent": {"ok": True}, "_meta": meta}, **kw)
        press = ".picbtn" if kind == "picker-card" else ".tile"
    card.locator(press).first.click()
    card.locator("#detail:not(.hidden)").wait_for()
    card.locator("#dtext .pips").first.wait_for()
    frame(page)
    return page, card


@pytest.mark.parametrize("width", [360, 744])
def test_a_cards_own_view_has_one_form_in_every_card_of_the_chat(chat, width: int) -> None:
    forms = {}
    for kind in ("deck-card", "picker-card"):
        page, card = _card(chat, kind, width=width)
        forms[kind] = card.locator("body").evaluate(FORM)
        assert _said(card.locator("#dacts a")) == "Open on Scryfall"
        page.keyboard.press("Escape")
        assert card.locator("#detail").is_hidden() and card.locator("#title").is_visible()
    for kind, at in forms.items():
        assert at["back"][0] == at["name"][0] == at["pic"][0], (kind, at)
        assert at["back"][3] <= at["name"][1] and at["name"][3] <= at["pic"][1], (kind, at)
        if width > 600:
            assert at["facts"][0] >= at["pic"][2] and at["link"][3] == at["pic"][3], (kind, at)
        else:
            assert at["facts"][1] >= at["pic"][3], (kind, at)
        assert at["text"][1] >= at["facts"][3] and at["link"][1] >= at["text"][3], (kind, at)
    assert forms["deck-card"]["pic"] == forms["picker-card"]["pic"]


def test_the_way_back_from_a_decks_card_names_the_deck(chat) -> None:
    _page, card = _card(chat, "deck-card")
    assert _said(card.locator("#back")) == "Sample Deck"
    card.locator("#back").click()
    assert card.locator("#list").is_visible()
