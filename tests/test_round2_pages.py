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


def test_a_list_rows_text_value_is_drawn_by_the_one_shared_piece() -> None:
    """C17: one list row on every page. A row's text value (with its whole text in its title, and a
    "·" kept with the part before it) is ui.row_value; no page draws its own copy."""
    from pathlib import Path

    from mtg_gateway import ui

    src = Path(theme.__file__).parent
    own = [
        f"{p.name}:{n}"
        for p in sorted(src.glob("*.py"))
        if p.name != "ui.py"
        for n, line in enumerate(p.read_text(encoding="utf-8").splitlines(), 1)
        if "<span class='val' title=" in line
    ]
    assert own == []
    assert ui.row_value("alice · linked") == (
        "<span class='val' title='alice · linked'>alice · linked</span>"
    )
    assert ui.row_value("") == ""


def test_no_page_hides_a_tables_stand_in_lines() -> None:
    """IR-48 (loop pass 2, Q4): a table's folded cells are said again in its row: the md-hide cells
    in .sub, the sm-hide cells in .sm-only, and the theme's fold rules show each line when they
    hide its cells. A page's own rule that hides one of those lines outright (Admin's
    `.adm .ui-table .sm-only{display:none}` hid Count, Share, Last seen and Changed between 600 px
    and the table's own fold) is how a column went missing; only the theme's resting rules (no
    fold: neither line drawn) and a page's own resting rule for a line its own fold shows may."""
    from pathlib import Path

    src = Path(theme.__file__).parent
    hide = re.compile(r"([^{}]*\.ui-table[^{}]*\.(?:sm-only|sub)\b[^{}]*)\{[^}]*display:none")
    allowed = {
        ("theme.py", ".ui-table .sub"),
        ("theme.py", ".ui-table .sm-only"),
        # the lists' flag line: hidden at rest, shown by the lists' own folds (lists_page.py)
        ("lists_page.py", ".lp .ui-table .sm-only.flags"),
    }
    found = []
    for f in sorted(src.glob("*.py")):
        for m in hide.finditer(f.read_text()):
            sel = m.group(1).strip().split("\n")[-1].strip().split("}")[-1].strip()
            # only a rule whose hidden element IS the line counts: one that hides a part inside
            # the line (the label icon in `.tr .sub .ui-lbl > svg`) leaves the line showing
            last = re.split(r"[\s>+~]+", sel)[-1]
            if not re.search(r"\.(?:sm-only|sub)\b", last):
                continue
            if (f.name, sel) not in allowed:
                found.append((f.name, sel))
    assert found == []
