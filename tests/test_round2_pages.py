"""Issue rules for two classes of the 0.7.48 round-2 review that a page's own markup shows:

IR-21 (C7): technical text is never a page's main content. Home's connection tile showed the
server's address as its body; it now offers Copy address (the value stays in the button, for the
clipboard) beside the ways to connect.

IR-24 (C10): an empty group of rows is not drawn. Account's groups whose rows were all hidden (an
Android-only row inside the app) left a heading over an empty box. The one shared rule hides a
group with no shown row and no empty state, on every page (site.css carries the inset list)."""

from __future__ import annotations

import re

from mtg_gateway import home, theme


def test_the_connection_tile_shows_no_server_address_as_its_content() -> None:
    url = "https://gateway.example.test/mcp"
    html = home.connect_html(url)
    shown = re.sub(r"<[^>]+>", " ", html)  # the words a person reads, not the button's copy value
    assert url not in shown and "gateway.example.test" not in shown
    assert "<code" not in html
    assert f"data-copy-text='{url}'" in html  # still one press away


def test_an_empty_group_of_rows_is_not_drawn_on_any_page() -> None:
    css = theme._site_css()
    assert ".ygrp:not(:has(.yrow:not([hidden]), .ui-empty)){display:none}" in css
