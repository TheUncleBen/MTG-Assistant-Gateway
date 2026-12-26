from __future__ import annotations

from mtg_gateway import ui


def test_all_shown_names_one_alone() -> None:
    assert ui.all_shown(1, "entry", "entries") == "1 entry shown."
    assert ui.all_shown(1, "deck") == "1 deck shown."
    assert ui.all_shown(2, "deck") == "All 2 decks shown."
    assert ui.all_shown(1234, "entry", "entries") == "All 1,234 entries shown."


def test_make_one_is_a_capsule() -> None:
    from mtg_gateway import collection

    html = collection._tag_boxes([], [])
    assert "<a class='tlink' href='/lists/btags'>Make one</a>" in html
