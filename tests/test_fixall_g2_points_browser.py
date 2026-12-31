from __future__ import annotations

import re

import pytest

from .test_deck_category_as_picked_browser import _open
from .test_deck_saves_as_sent_browser import NAME, _whole_rows
from .test_fixall_g2_saves_browser import Net, _all_picked, _bulk
from .test_kept_deck_9_browser import open_edhplay
from .test_lost_answers_browser import BINDER, EDIT, WAIT, Lost, _quiet_saves, _undo, lost
from .waits import expect, open_page

pytest.importorskip("playwright")

__all__ = ["lost"]


def _fresh(lost: Lost, path: str = "/decks/42?view=text") -> None:
    lost.server.app.state.gateway.decks._forget_page_decks()
    open_page(lost.page, lost.server.base + path, idle=False)


def _category_menu(lost: Lost, name: str, row: str) -> None:
    kebab = lost.page.locator(f'.stack[data-group="{name}"] .stackhead .kebab')
    kebab.scroll_into_view_if_needed()
    kebab.click()
    lost.page.locator("[role=menu]:visible [role=menuitem]", has_text=row).first.click()


def test_a_color_tag_without_a_name_survives_remove_and_undo(lost: Lost) -> None:
    lost.rows(NAME)[0]["label"] = ",#ff0000"
    _fresh(lost)
    first = _whole_rows(lost)
    lost.remove(NAME)
    _quiet_saves(lost)
    assert lost.rows(NAME) == []
    _undo(lost)
    _quiet_saves(lost)
    assert _whole_rows(lost) == first
    assert lost.rows(NAME)[0]["label"] == ",#ff0000"


def test_a_partly_saved_bulk_change_links_to_the_history(lost: Lost) -> None:
    Net(lost, ["ok", "refuse"])
    _all_picked(lost)
    _bulk(lost, "move")
    status = lost.page.locator(".bulkbar .status")
    expect(status).to_contain_text("The others were not saved", timeout=20000)
    link = status.get_by_role("link", name="History")
    expect(link).to_have_count(1)
    assert "history" in link.get_attribute("href")


def test_a_bulk_change_that_saves_nothing_has_no_link(lost: Lost) -> None:
    lost.page.route(
        EDIT, lambda r: r.fulfill(status=500, json={"ok": False, "error": "archidekt", "message": "Resting."})
    )
    _all_picked(lost)
    _bulk(lost, "move")
    status = lost.page.locator(".bulkbar .status")
    expect(status).to_contain_text("Could not save", timeout=20000)
    expect(status.get_by_role("link")).to_have_count(0)


@pytest.mark.parametrize("how", ["lost", "refused"])
def test_the_viewer_names_the_add_to_the_binder(lost: Lost, how: str) -> None:
    if how == "lost":
        lost.lose(BINDER, "dropped", every=True)
    else:
        lost.page.route(
            BINDER, lambda r: r.fulfill(status=400, json={"ok": False, "error": "x", "message": "Resting."})
        )
    lost.menu(NAME).get_by_role("menuitem", name="Open card").click()
    view = lost.page.locator(".cardview.open")
    view.get_by_role("button", name="Add to binder").click()
    said = view.locator(".notice.error[role=alert] .msg")
    expect(said).to_be_visible(timeout=WAIT)
    want = {
        "lost": f"It is not known whether {NAME} was added.",
        "refused": f"Adding {NAME} to your binder: Resting.",
    }[how]
    assert said.inner_text() == want


def test_the_mana_value_box_says_what_counts_in_this_deck(lost: Lost) -> None:
    lost.page.evaluate(
        "(n) => document.querySelector(`.row[data-card='${n}']`).removeAttribute('data-cmc')", NAME
    )
    lost.menu(NAME).get_by_role("menuitem", name="Mana value").click()
    assert lost.page.locator("#mv-hint").inner_text() == "A custom value counts in this deck only."


def test_a_maybeboard_card_tells_its_own_mana_value(lost: Lost) -> None:
    lost.rows(NAME)[0]["categories"] = ["Maybeboard"]
    _fresh(lost)
    assert lost.card(NAME).get_attribute("data-zone") == "side"
    lost.menu(NAME).get_by_role("menuitem", name="Mana value").click()
    assert re.match(
        r"The card's own mana value is \d+\. This one", lost.page.locator("#mv-hint").inner_text()
    )


def test_import_and_replace_stays_on_one_line(lost: Lost) -> None:
    open_edhplay(lost.page)
    text = lost.page.locator(".edhplay-dialog").evaluate("(n) => n.textContent")
    assert "Import\u00a0&\u00a0Replace" in text


@pytest.mark.parametrize("box", ["add", "rename", "deck"])
def test_an_empty_name_is_asked_for_by_what_it_names(lost: Lost, box: str) -> None:
    page = lost.page
    if box == "deck":
        page.locator(".banner .deckmenu").click()
        page.locator(".ctxmenu [role=menuitem]", has_text="Rename…").first.click()
        field, want = page.locator("#dk-name"), "Give the deck a name."
    else:
        _open(lost, Sol_Ring=["Artifact"])
        _category_menu(lost, "Artifact", "Rename" if box == "rename" else "Add category")
        field, want = page.locator("#catname"), "Give the category a name."
    field.fill(" ")
    page.locator(".mtgbox .acts button.primary:visible").click()
    assert page.locator(".mtgbox .field-err").inner_text() == want


GAP = """() => { const box = [...document.querySelectorAll('.mtgbox')].find((b) => b.offsetWidth);
  const low = Math.max(
    ...[...box.querySelectorAll('.catform input')].map((n) => n.getBoundingClientRect().bottom));
  return box.querySelector('.acts').getBoundingClientRect().top - low; }"""


def test_the_switches_of_a_new_category_keep_the_common_gap(lost: Lost) -> None:
    _open(lost, Sol_Ring=["Artifact"])
    _category_menu(lost, "Artifact", "Rename")
    lost.page.locator("#catname").wait_for()
    common = lost.page.evaluate(GAP)
    lost.page.keyboard.press("Escape")
    expect(lost.page.locator("#catname")).to_have_count(0)
    _category_menu(lost, "Artifact", "Add category")
    lost.page.locator("#catname").wait_for()
    assert abs(lost.page.evaluate(GAP) - common) <= 4, (lost.page.evaluate(GAP), common)


def test_deleting_a_category_does_not_say_the_cards_have_none(lost: Lost) -> None:
    _open(lost, Sol_Ring=["Artifact", "Ramp"])
    _category_menu(lost, "Artifact", "Delete")
    box = lost.page.locator(".mtgbox:visible")
    box.locator("button.danger").wait_for()
    box.locator("select").select_option(label="Without this category")
    text = box.locator("p").first.inner_text()
    options = box.locator("select option").all_inner_texts()
    assert "stay in the deck without this category; those with no other category are listed by type." in text
    assert not [o for o in options if o.startswith("No category")], options


def test_templates_that_are_missing_are_said_in_normal_size(lost: Lost) -> None:
    lost.page.locator(".stackhead .kebab").first.click()
    lost.page.locator("[role=menu]:visible [role=menuitem]", has_text="Add from a template").first.click()
    why = lost.page.locator("#cat-tpl-why")
    why.wait_for()
    assert "small" not in (why.get_attribute("class") or "")


def test_goldfish_counts_like_the_lists_and_its_viewer_reads_the_links(lost: Lost) -> None:
    _fresh(lost, "/decks/42/goldfish")
    page = lost.page
    page.locator(".gf-card").first.wait_for()
    counts = [t.strip() for t in page.locator(".gf-n").all_inner_texts()]
    assert all(re.fullmatch(r"\d+", t) for t in counts if t) and any(counts), counts
    assert page.locator(".gf-card .ph .nm").first.evaluate("(n) => getComputedStyle(n).textWrap") == "wrap"
    page.locator("#gf-hand .gf-card, .gf-zone .gf-card").first.click()
    view = page.locator(".cardview.open")
    view.wait_for()
    expect(view.locator("[data-shop=tcgplayer]")).to_have_count(1, timeout=WAIT)
