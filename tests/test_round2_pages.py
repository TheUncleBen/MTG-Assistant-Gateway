from __future__ import annotations

import re

from mtg_gateway import home, theme


def test_the_connection_tile_shows_no_server_address_as_its_content() -> None:
    url = "https://gateway.example.test/mcp"
    html = home.connect_html(url)
    shown = re.sub(r"<[^>]+>", " ", html)
    assert url not in shown and "gateway.example.test" not in shown
    assert "<code" not in html
    assert f"data-copy-text='{url}'" in html


def test_an_empty_group_of_rows_is_not_drawn_on_any_page() -> None:
    css = theme._site_css()
    assert ".ygrp:not(:has(.yrow:not([hidden]), .ui-empty, .cmp-chips)){display:none}" in css


def test_a_list_rows_text_value_is_drawn_by_the_one_shared_piece() -> None:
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
    from pathlib import Path

    src = Path(theme.__file__).parent
    hide = re.compile(r"([^{}]*\.ui-table[^{}]*\.(?:sm-only|sub)\b[^{}]*)\{[^}]*display:none")
    allowed = {
        ("theme.py", ".ui-table .sub"),
        ("theme.py", ".ui-table .sm-only"),
        ("lists_page.py", ".lp .ui-table .sm-only.flags"),
    }
    found = []
    for f in sorted(src.glob("*.py")):
        for m in hide.finditer(f.read_text()):
            sel = m.group(1).strip().split("\n")[-1].strip().split("}")[-1].strip()
            last = re.split(r"[\s>+~]+", sel)[-1]
            if not re.search(r"\.(?:sm-only|sub)\b", last):
                continue
            if (f.name, sel) not in allowed:
                found.append((f.name, sel))
    assert found == []
