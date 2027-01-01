from __future__ import annotations

import re

import pytest

from .shared_parts import SRC
from .test_look_points_browser import site, visit
from .waits import poll, quiet, redrawn

pytest.importorskip("playwright")

__all__ = ["site", "visit"]

DENIED = re.compile(r"nothing was (changed|added|saved|removed|deleted)|is back in|\bnot saved\b", re.I)
SAVES = {
    "one more copy in the Binder": ("/collection?view=list", ["form.qty button[value=inc] >> nth=0"]),
    "a card removed from the Binder": ("/collection?view=list", ["form.qty button[value=dec] >> nth=-1"]),
    "a setting kept on the account": ("/cards?q=s", ["[data-card-size-set=s]:visible"]),
    "a card on the Watchlist": ("/cards?q=s", ["button.wbtn >> nth=0"]),
    "a new folder": ("/decks", ["button:has-text('New folder')", "=Later", ".mtgbox button.primary:visible"]),
}

TOLD = """() => [...document.querySelectorAll('[role=alert], [role=status], .toast, .notice, .strip')]
  .filter((e) => e.checkVisibility()).map((e) => e.innerText).join(' / ')"""


@pytest.mark.parametrize("what", list(SAVES))
def test_a_save_whose_answer_is_lost_is_not_called_unchanged(visit, what: str) -> None:
    path, steps = SAVES[what]
    page = visit(path, 1280, touch=False)
    sent: list[str] = []

    def lose(route) -> None:
        if route.request.method == "GET":
            route.fallback()
            return
        route.fetch()
        sent.append(route.request.url)
        route.abort("connectionreset")

    page.route("**/*", lose)
    for step in steps:
        if step.startswith("="):
            page.locator(".mtgbox input[type=text]:visible").first.fill(step[1:])
        else:
            page.locator(step).first.click()
        redrawn(page)
    poll(page, lambda: bool(sent))
    quiet(page)
    redrawn(page)
    assert sent, f"{what}: nothing was sent"
    told = page.evaluate(TOLD)
    assert not DENIED.search(told), f"{what}: the change arrived, only the answer was lost; it says: {told}"


def test_only_the_shared_reader_words_a_lost_connection() -> None:
    own = []
    for f in sorted((SRC / "static").glob("*.js")) + sorted((SRC / "scan" / "static").glob("*.js")):
        if f.name != "fetchjson.js":
            own += [
                f"{f.name}:{n}"
                for n, line in enumerate(f.read_text().splitlines(), 1)
                if re.search(r"[Nn]o connection[;,] nothing was", line)
            ]
    assert own == [], "say it with MtgFetch.problem from fetchjson.js: " + ", ".join(own)
