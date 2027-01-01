from __future__ import annotations

import re
from typing import Any

import pytest

from mtg_gateway import companion_settings

from .test_deck_saves_as_sent_browser import MENTOR, NAME
from .test_kept_deck_9_browser import open_edhplay
from .test_lost_answers_browser import BINDER, WAIT, Lost, _quiet_saves, _undo, lost
from .waits import expect, open_page

pytest.importorskip("playwright")

__all__ = ["lost"]

MINE = re.compile("Lock")


def _fresh(lost: Lost, path: str = "/decks/42?view=text") -> None:
    lost.server.app.state.gateway.decks._forget_page_decks()
    open_page(lost.page, lost.server.base + path, idle=False)


def test_the_lock_box_names_the_category_the_menu_ticks(lost: Lost) -> None:
    lost.rows(NAME)[0]["categories"] = []
    _fresh(lost)
    menu = lost.menu(NAME)
    menu.get_by_role("menuitem", name="Move to").click()
    ticked = menu.locator(".sub button.on").inner_text().strip()
    lost.page.keyboard.press("Escape")
    if lost.page.locator(".ctxmenu[role=menu]").count():
        lost.page.keyboard.press("Escape")
    menu = lost.menu(NAME)
    more = menu.get_by_role("menuitem", name="More")
    if not menu.get_by_role("menuitem", name=MINE).is_visible() and more.count():
        more.first.click()
    menu.get_by_role("menuitem", name=MINE).first.click()
    box = lost.page.locator("#lock")
    box.locator("[data-sentence]").wait_for()
    expect(box).to_contain_text(ticked, timeout=10000)
    assert "has no category" not in box.inner_text(), box.inner_text()


@pytest.mark.parametrize("group", ["type", "mv"])
def test_the_lock_box_names_what_is_saved_in_every_grouping(lost: Lost, group: str) -> None:
    ark = lost.server.ark
    ark.account.templates["alice"] = [
        {"id": 70 + i, "name": n, "includedInDeck": True, "includedInPrice": True, "isPremier": False}
        for i, n in enumerate(("Ramp", "Sorcery"))
    ]
    row = lost.rows(NAME)[0]
    row["categories"] = []
    row["card"]["oracleCard"]["defaultCategory"] = "Ramp"
    _fresh(lost, f"/decks/42?view=text&group={group}")
    menu = lost.menu(NAME)
    more = menu.get_by_role("menuitem", name="More")
    if not menu.get_by_role("menuitem", name=MINE).is_visible() and more.count():
        more.first.click()
    menu.get_by_role("menuitem", name=MINE).first.click()
    expect(lost.page.locator("#lock [data-sentence]")).to_contain_text("it goes into Ramp", timeout=10000)


def test_an_empty_list_says_so_at_the_field(lost: Lost) -> None:
    lost.page.locator(".toolbar .addways").click()
    lost.page.locator("[role=menu]:visible [role=menuitem]", has_text="Paste a list").click()
    lost.page.locator(".mtgbox button", has_text="Check the list").click()
    expect(lost.page.locator(".mtgbox .field-err")).to_have_text("Paste one card per line first.")
    assert lost.page.locator("#batch-text").get_attribute("aria-invalid") == "true"


def test_two_finishes_of_one_printing_are_told_apart(lost: Lost) -> None:
    one = {"action": "add", "card_name": "Swamp", "quantity": 1, "set_code": "m21", "collector_number": "267"}
    changes = [one, {**one, "foil": True}, {**one, "finish": "etched"}]
    cards = [{"quantity": 1, "input": {"name": "Swamp"}, "card": {"name": "Swamp"}} for _ in changes]
    lost.page.route(
        "**/scan/api/sessions",
        lambda r: r.fulfill(json={"ok": True, "sessions": [{"id": "s1", "name": "Pile", "card_count": 3}]}),
    )
    lost.page.route(
        "**/scan/api/sessions/s1", lambda r: r.fulfill(json={"ok": True, "changes": changes, "cards": cards})
    )
    lost.page.locator(".toolbar .addways").click()
    lost.page.locator("[role=menu]:visible [role=menuitem]", has_text="Add from a scan").click()
    lines = lost.page.locator(".mtgbox.batchbox .batchlist .nm > small:first-of-type")
    expect(lines).to_have_count(3)
    assert [t.strip() for t in lines.all_inner_texts()] == ["M21 #267", "M21 #267 Foil", "M21 #267 Etched"]


@pytest.mark.parametrize("name", [NAME, MENTOR])
@pytest.mark.parametrize("where", ["menu", "viewer"])
def test_plus_is_grey_at_99_copies(lost: Lost, name: str, where: str) -> None:
    row = lost.server.ark.decks[42]["customCards"][0] if name == MENTOR else lost.rows(name)[0]
    row["quantity"] = 98
    _fresh(lost)
    posts: list[str] = []
    lost.page.on("request", lambda r: posts.append(r.url) if r.method == "POST" else None)
    menu = lost.menu(name)
    if where == "viewer":
        menu.get_by_role("menuitem", name="Open card").click()
        plus = lost.page.locator(".cardview.open .qtyctl button").nth(1)
    else:
        plus = menu.locator(".qtyrow .step").nth(1)
    assert plus.get_attribute("aria-disabled") is None
    plus.click()
    expect(plus).to_have_attribute("aria-disabled", "true")
    expect(plus).to_have_attribute("title", "At most 99\u00a0copies")
    expect(plus).to_have_attribute("aria-label", re.compile("at most 99"))
    plus.click(force=True)
    _quiet_saves(lost)
    expect(lost.card(name)).to_have_attribute("data-qty", "99")
    assert row["quantity"] == 99 or lost.count(name) == 99 or name == MENTOR
    assert len([u for u in posts if u.endswith(("/edit", "/custom_cards"))]) == 1


def test_the_edhplay_box_looks_like_the_others(lost: Lost) -> None:
    open_edhplay(lost.page)
    box = lost.page.locator(".edhplay-dialog")
    assert "fold-btn" in (box.locator("summary").get_attribute("class") or "")
    box.locator("summary").click()
    steps = box.locator("ol.ui-steps > li")
    assert steps.count() == 2
    mark = steps.first.evaluate("(li) => getComputedStyle(li, '::before').borderRadius")
    assert mark not in ("", "0px"), mark


def _gap(page: Any, field: str) -> float:
    return page.evaluate(
        """(sel) => { const box = document.querySelector(sel).closest('.mtgbox');
          const h = box.querySelector('h2').getBoundingClientRect();
          return box.querySelector('.body label').getBoundingClientRect().top - h.bottom; }""",
        field,
    )


def test_the_first_label_stands_where_it_does_in_other_boxes(lost: Lost) -> None:
    page = lost.page
    lost.menu(MENTOR).get_by_role("menuitem", name="Color tag").click()
    want = _gap(page, "#ct-input")
    page.keyboard.press("Escape")
    menu = lost.menu(NAME)
    menu.get_by_role("menuitem", name="Move to").click()
    menu.get_by_role("menuitem", name="New category").click()
    moved = _gap(page, "#movecat-name")
    page.keyboard.press("Escape")
    page.locator(".toolbar .addways").click()
    page.locator("[role=menu]:visible [role=menuitem]", has_text="Paste a list").click()
    pasted = _gap(page, "#batch-text")
    assert abs(moved - want) < 2 and abs(pasted - want) < 2, (want, moved, pasted)


def test_undo_takes_the_words_of_a_bulk_move_away(lost: Lost) -> None:
    page = lost.page
    page.locator(".pickstart").click()
    lost.card(NAME).click()
    page.locator('.bulktools select[aria-label="Move the selected cards to a category"]').select_option(
        "Artifact", force=True
    )
    status = page.locator(".bulkbar .status")
    expect(status).to_have_text("Moved to Artifact.")
    _undo(lost)
    lost.note("Undone.")
    expect(status).to_have_text("")


def test_a_bulk_removal_counts_copies(lost: Lost) -> None:
    lost.rows(NAME)[0]["quantity"] = 3
    _fresh(lost)
    page = lost.page
    page.locator(".pickstart").click()
    lost.card(NAME).click()
    lost.card("Sol Ring").first.click()
    page.locator(".bulktools button", has_text="Remove").click()
    expect(page.locator(".bulkbar .status")).to_have_text("4 cards removed.")


def test_the_viewer_puts_the_button_of_a_lost_binder_add_in_its_own_row(lost: Lost) -> None:
    lost.lose(BINDER, "dropped", every=True)
    lost.menu(NAME).get_by_role("menuitem", name="Open card").click()
    view = lost.page.locator(".cardview.open")
    add = view.get_by_role("button", name="Add to binder")
    add.click()
    said = view.locator(".notice.error[role=alert]")
    expect(said).to_be_visible(timeout=WAIT)
    words, link = said.locator(".msg").bounding_box(), said.get_by_role("link").bounding_box()
    assert link["y"] >= words["y"] + words["height"] - 1
    whole = said.bounding_box()
    assert whole["x"] + whole["width"] - link["x"] - link["width"] < 24
    assert add.get_attribute("aria-describedby") == said.get_attribute("id")


@pytest.mark.parametrize("box", ["move", "tag", "value"])
def test_an_empty_field_says_so_at_the_field(lost: Lost, box: str) -> None:
    menu = lost.menu(MENTOR)
    if box == "move":
        menu.get_by_role("menuitem", name="Move to").click()
        menu.get_by_role("menuitem", name="New category").click()
        field = lost.page.locator("#movecat-name")
    elif box == "tag":
        menu.get_by_role("menuitem", name="Color tag").click()
        field = lost.page.locator("#ct-input")
    else:
        menu.get_by_role("menuitem", name="Mana value").click()
        field = lost.page.locator("#mv-input")
    field.fill(" " if box != "value" else "77")
    field.press("Enter")
    expect(lost.page.locator(".mtgbox .field-err")).to_be_visible()
    assert field.get_attribute("aria-invalid") == "true"


def test_the_mana_value_box_saves_with_the_shared_button(lost: Lost) -> None:
    lost.menu(NAME).get_by_role("menuitem", name="Mana value").click()
    save = lost.page.locator(".mtgbox button.primary", has_text="Save")
    expect(save.locator("svg")).to_have_count(1)


def test_a_typed_list_is_not_shown_to_the_next_member(lost: Lost) -> None:
    lost.page.locator(".toolbar .addways").click()
    lost.page.locator("[role=menu]:visible [role=menuitem]", has_text="Paste a list").click()
    lost.page.locator("#batch-text").fill("1 Swamp")
    _fresh(lost)
    assert lost.page.evaluate("() => sessionStorage.getItem('mtg-paste-42')") == "1 Swamp"

    lost.page.evaluate("() => sessionStorage.setItem('mtg-paste-42-who', 'another member')")
    _fresh(lost)
    lost.page.locator(".toolbar .addways").click()
    lost.page.locator("[role=menu]:visible [role=menuitem]", has_text="Paste a list").click()
    assert lost.page.locator("#batch-text").input_value() == ""
    assert lost.page.evaluate("() => sessionStorage.getItem('mtg-paste-42')") is None


def test_the_sentence_without_templates_ends_with_a_full_stop(lost: Lost) -> None:
    assert re.search(
        r"Make one under (Binder › Lists ›|Archidekt lists,) Category templates.*</a>\.",
        companion_settings.TEMPLATES_NONE,
    )
    script = lost.page.evaluate(
        "() => [...document.scripts].map((s) => s.src).find((s) => /deck\\.js/.test(s))"
    )
    text = lost.page.evaluate("(u) => fetch(u).then((r) => r.text())", script)
    end = text.index("Make one under Archidekt lists, ")
    assert 'createTextNode(".")' in text[end : end + 240]


def test_the_hand_never_has_to_give_more_cards_than_it_holds(lost: Lost) -> None:
    deck = lost.server.ark.decks[42]
    deck["customCards"] = []
    deck["cards"] = [r for r in deck["cards"] if (r["categories"] or [""])[0] == "Commander"] + deck["cards"][
        :4
    ]
    _fresh(lost, "/decks/42/goldfish")
    page = lost.page
    for _ in range(9):
        again = page.locator("[data-act=mulligan]")
        if not again.is_visible() or again.is_disabled():
            break
        again.click()
    page.locator("[data-act=keep]").click()
    held = page.locator("#gf-hand .gf-card").count()
    said = re.search(r"(\d+) cards? (?:on|to put on) the bottom", page.locator("body").inner_text())
    assert not said or int(said[1]) <= held, (said and said[0], held)


def test_put_them_in_stands_clear_of_the_scan_above_it(lost: Lost) -> None:
    change = {"card_name": "Swamp", "action": "add", "quantity": 1}
    line = {"card": {"name": "Swamp", "type_line": "Basic Land"}, "status": "matched"}
    page = lost.page
    page.route(
        re.compile(r"/scan/api/sessions$"),
        lambda r: r.fulfill(
            json={"ok": True, "sessions": [{"id": "s1", "name": "Pile of lands", "card_count": 1}]}
        ),
    )
    page.route(
        re.compile(r"/scan/api/sessions/s1$"),
        lambda r: r.fulfill(json={"ok": True, "changes": [change], "items": [line]}),
    )
    page.locator(".toolbar .addways").click()
    page.locator("[role=menu]:visible [role=menuitem]", has_text="Add from a scan").click()
    expect(page.locator("label[for=batch-all]")).to_be_visible()
    space = page.evaluate(
        """() => { const r = (s) => document.querySelector(s).getBoundingClientRect();
        const field = document.querySelector('#batch-scan').closest('.field').getBoundingClientRect();
        return r('label[for=batch-all]').top - field.bottom; }"""
    )
    assert space >= 8, space
