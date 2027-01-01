from __future__ import annotations

from pathlib import Path

import pytest

from .kept_browser import borrowed, one_browser  # noqa: F401
from .test_deck_extras_browser import _chromium, _link, _page, server
from .test_suggest_browser import Server
from .waits import open_page

pytest.importorskip("playwright")

__all__ = ["server"]

LISTS = [
    ("csv", 'Name,Quantity,Text\r\n"Sol, ""Ring""",3,"two\nlines"\r\nOpt,2,\r\n', "5 cards"),
    ("csv", "Qty,Name\n1,Opt\n", "1 card"),
    ("csv", "Name,Set\nOpt,c21\n", None),
    ("csv", "Quantity,Name\nmany,Opt\n", None),
    ("json", '{"cards": [{"name": "Opt", "quantity": 4}, {"name": "Sol Ring"}]}', "5 cards"),
    ("json", '[{"name": "Opt", "quantity": 2}]', "2 cards"),
    ("json", '{"cards": [', None),
    ("list", "2 Opt\nSol Ring\n# Sideboard\n", "3 cards"),
]


def test_the_count_under_the_list_reads_the_file_as_it_will_be_read(server: Server, tmp_path: Path) -> None:
    sid, exe = _link(server), _chromium()
    deck = sum(c["quantity"] for c in server.ark.decks[42]["cards"])
    with borrowed() as p:
        browser, page, errors = _page(p, server, sid, 1280, "light", exe)
        for ending, kind in (("archidekt.txt", "list"), ("csv", "csv"), ("json", "json")):
            text = page.request.get(f"{server.base}/decks/42/export.{ending}").text()
            file = tmp_path / f"deck.{ending}"
            file.write_text(text, encoding="utf-8")
            open_page(page, f"{server.base}/decks/new")
            page.locator("#ndf .nd-tabs [data-src=file]").click()
            page.locator("#ndf input[type=file]").set_input_files(str(file))
            page.wait_for_function("() => document.querySelector('#source').value.length > 0")
            assert page.locator("#kind").input_value() == kind
            assert page.locator(".nd-pn").inner_text() == f"{deck} cards", ending
            assert page.locator(".nd-pc").inner_text().startswith(f"{deck} cards named in the list")
        open_page(page, f"{server.base}/decks/new")
        page.locator("#ndf .nd-tabs [data-src=paste]").click()
        for kind, text, said in LISTS:
            page.locator("#kind").evaluate("(s, v) => { s.value = v; }", kind)
            page.locator("#source").fill(text)
            tile = page.locator(".nd-pn")
            assert tile.is_visible() is (said is not None), text
            assert page.locator(".nd-pc").is_visible() is (said is not None), text
            if said:
                assert tile.inner_text() == said, text
        assert errors == []
        browser.close()
