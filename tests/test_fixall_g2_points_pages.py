from __future__ import annotations

import re
from types import SimpleNamespace
from typing import Any

from mtg_gateway import deck_extras

from .conftest import Stack
from .test_deck_extras import _member, _templates, stack_options

__all__ = ["stack_options"]


async def _page(stack: Stack, path: str) -> str:
    b, _token = await _member(stack)
    try:
        r = await b.http.get(path)
        assert r.status_code == 200, r.text[:500]
        return r.text
    finally:
        await b.aclose()


def _box(page: str, box_id: str) -> str:
    start = page.index(f"id='{box_id}'")
    return page[start : page.find("class='ui-box", start + 1)]


def _deck(fmt: str | None, size: int) -> Any:
    return SimpleNamespace(tags=["Casual"], format=fmt, main_cards=[SimpleNamespace(quantity=size)])


def test_the_size_of_a_deck_without_a_format_names_both_ranges() -> None:
    text = re.sub("<[^>]+>", "", deck_extras.check_labels(_deck(None, 10)))
    assert "Size: 10 cards (needs 80 to 120 in a Commander format, 50 to 85 in the others)" in text
    for fmt, needs in (("commander", "needs 80 to 120)"), ("standard", "needs 50 to 85)")):
        assert needs in re.sub("<[^>]+>", "", deck_extras.check_labels(_deck(fmt, 10)))


async def test_the_help_box_reads_its_opening_in_normal_size_and_keeps_the_notice_in_view(
    stack: Stack,
) -> None:
    box = _box(await _page(stack, "/decks/42/help"), "help")
    assert "<p>Posts the deck on Archidekt" in box
    acts = box[box.index("class='acts") :]
    assert "is public on Archidekt under your name" in acts
    assert box.count("is public on Archidekt under your name") == 1


async def test_the_package_box_has_full_hints_and_names_the_basic_lands(stack: Stack) -> None:
    box = _box(await _page(stack, "/decks/42/package"), "package")
    assert "One copy of each, except basic lands" in box
    field = re.search(r"<input[^>]*id='dx-pk'[^>]*>|<textarea[^>]*id='dx-pk'[^>]*>", box)
    name = re.search(r"<input[^>]*id='dx-pkq'[^>]*>", box)
    assert field and "Archidekt link or package ID" in field[0], box[:200]
    assert name and "placeholder='Package name'" in name[0]


async def test_the_lock_box_without_a_template_leads_to_the_templates(stack: Stack) -> None:
    _templates(stack.ark)
    box = _box(await _page(stack, "/decks/42/lock?card=Cultivate"), "lock")
    assert "Lock categories for “Cultivate”" in box and "personal" not in box
    acts = box[box.index("class='acts") :]
    link = re.search(r"<a class='btn btn-primary' href='/lists/templates'[^>]*>", acts)
    lock = re.search(r"<button type='submit'[^>]*form='dx-lock-f'[^>]*>", acts)
    assert link and " hidden" not in link[0] and lock and " hidden" in lock[0], acts[:900]


async def test_a_built_in_category_says_why_it_has_no_bin(stack: Stack) -> None:
    page = await _page(stack, "/decks/42/settings")
    rows = re.findall(r"<li data-cat='[^']*' data-name='([^']+)'.*?</li>", page, re.S)
    assert "Sideboard" in rows
    for row in re.findall(r"<li data-cat='.*?</li>", page, re.S):
        assert ("class='fixed muted small'>built&nbsp;in<" in row) != ("name='delete'" in row), row


async def test_the_switches_of_a_new_category_come_before_its_button(stack: Stack) -> None:
    page = await _page(stack, "/decks/42/settings")
    form = page[page.index("id='catnew'") :]
    form = form[: form.index("</form>")]
    assert (
        form.index("id='newcat'") < form.index("Switches of the new category") < form.index("Create category")
    )


async def test_the_template_box_of_deck_settings_says_in_normal_size_that_there_are_none(
    stack: Stack,
) -> None:
    stack.ark.account.templates["alice"] = []
    page = await _page(stack, "/decks/42/settings?templates=1")
    assert "<p id='tplbox-why'>You have no category templates yet." in page
