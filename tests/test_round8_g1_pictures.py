from __future__ import annotations

import pytest

from mtg_gateway import theme

NEW = ("card", "newtab", "moveto", "up", "down", "logout", "keyboard", "page", "upload")


@pytest.mark.parametrize("name", NEW)
def test_every_meaning_has_a_picture_of_its_own(name: str) -> None:
    body = theme.ICONS[name]
    assert body.startswith("<") and "fill=" not in body and "stroke=" not in body
    assert [other for other, drawn in theme.ICONS.items() if drawn == body] == [name]
    assert body in theme.icon(name)
