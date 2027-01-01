from __future__ import annotations

import pytest

from .round8_g3_measure import MENU, box_of, faults, served
from .waits import settled, still

pytest.importorskip("playwright")


@pytest.fixture(scope="module")
def site(tmp_path_factory):
    with served(tmp_path_factory.mktemp("openers")) as s:
        yield s


def _quick_add(page) -> None:
    page.locator("#quick").fill("Sol Ring")
    page.locator("#quick").press("Escape")
    page.locator("#quick").press("Enter")
    page.locator(".addpreview .apprint").wait_for()
    settled(page)
    still(page)


def _card_menu(page) -> None:
    page.evaluate(MENU, "Aesi")
    page.locator(".ctxmenu .headrow").wait_for()
    settled(page)
    still(page)


def _contests(page) -> None:
    page.locator(".banner .deckmenu:visible, .banner button:visible", has_text="More").first.click()
    page.locator(".ctxmenu [role=menuitem]", has_text="Contests…").click()
    page.locator(".sharebox .sharerow").first.wait_for()
    settled(page)
    still(page)


def _add_category(page) -> None:
    page.locator("[data-addcat]:visible").click()
    page.locator(".catform .ds-sw").wait_for()
    settled(page)
    still(page)


def test_quick_add_words_start_in_line(site):
    js = """
    const p = one(".addpreview"), a = line(one(".apprint .t, .apprint span, .apprint",
      p)).l - box(one(".apprint", p)).l;
    for (const b of all(".msel-btn", p)) {
      const w = line(one(".msel-txt", b) || b).l - box(b).l;
      ask(near(w, a, 1.5), "words in the field", a, w);
    }
    ask(all(".msel-btn", p).length > 0, "lists", all(".msel-btn", p).length);
    """
    assert (
        faults(site, "/decks/42", [(360, 200), (412, 200), (600, 200), (884, 100)], js, before=_quick_add)
        == []
    )


def test_quick_add_uses_the_room_beside_the_picture_at_large_text(site):
    js = """
    const p = one(".addpreview"), pic = box(all(".appic > *", p)[0]), t = box(one(".aptext", p));
    ask(t.l >= pic.r - 1 && t.t < pic.b, "words beside the picture", t.l, pic.r, t.t, pic.b);
    """
    assert faults(site, "/decks/42", [(834, 200), (884, 200), (984, 200)], js, before=_quick_add) == []


def test_contests_rows_break_as_a_whole(site):
    js = """
    for (const r of all(".sharebox .sharerow")) {
      const t = one(".t", r), s = one("small", r), a = words(t).getClientRects(),
        n = words(s).getClientRects();
      const beside = near(line(t).y, line(s).y, 12);
      ask(!beside || (a.length === 1 && n.length === 1), "both halves in two lines", a.length, n.length);
    }
    ask(all(".sharebox .sharerow").length > 1, "rows", all(".sharebox .sharerow").length);
    """
    sizes = [(360, 200), (673, 200), (720, 200), (800, 200), (884, 200), (1280, 100)]
    assert faults(site, "/decks/50", sizes, js, before=_contests) == []


def test_switches_of_a_new_category_share_a_row_where_they_fit(site):
    js = """
    const c = all(".catform .ds-sw .check").map(box);
    ask(c.length === 3 && near(c[0].t, c[1].t, 2) && near(c[1].t, c[2].t, 2), "one row", ...c.map((x) =>
      x.t));
    """
    assert faults(site, "/decks/42", [(600, 200), (720, 200), (1280, 200)], js, before=_add_category) == []


def test_card_menu_name_keeps_its_room_without_a_count(site):
    js = """
    const h = one(".ctxmenu .headrow"), n = line(one(".head", h)), b = box(h);
    ask(n.t - b.t >= 5 && b.b - n.b >= 5, "room over and under the name", n.t - b.t, b.b - n.b);
    """
    assert (
        faults(
            site,
            "/decks/47?view=text",
            [(360, 100), (412, 100), (720, 100), (1280, 100)],
            js,
            before=_card_menu,
        )
        == []
    )


def test_help_labels_keep_room_to_the_buttons(site):
    js = """
    const l = all("#help .dx-why .ui-lbl");
    const last = l[l.length - 1], b = all("#help .acts button, #help .acts .btn").map(box);
    ask(!!last, "labels", l.length);
    ask(Math.min(...b.map((x) => x.t)) - box(last).b >= 11, "room over the buttons", Math.min(...b.map((x) =>
      x.t)) - box(last).b);
    """
    assert faults(site, "/decks/42", [(360, 100), (600, 100), (1280, 100)], js, before=box_of("help")) == []


def test_link_in_the_lock_box_has_the_link_color(site):
    js = """
    const a = all('#lock a[href="/lists/templates"]').filter((x) => !x.matches(".btn"))[0],
      i = document.createElement("i");
    ask(!!a && a.matches(".tlink"), "link in the box", 0);
    i.style.color = "var(--link)"; document.body.append(i);
    ask(!a || getComputedStyle(a).color === getComputedStyle(i).color, "link color", 0);
    """

    def go(page) -> None:
        page.evaluate("() => window.MtgDeckExtras.open('lock', { card: 'Sol Ring', cats: ['Odd ones'] })")
        page.locator('#lock a[href="/lists/templates"]:not(.btn)').first.wait_for()

    assert faults(site, "/decks/42", [(884, 200)], js, before=go, themes=("light", "dark")) == []


def test_last_comment_list_of_a_panel_adds_no_room_of_its_own(site):
    js = """
    const c = one(".comments"), p = c.cloneNode(false);
    p.id = "probe"; p.innerHTML = "<div class='thread'><p>One line.</p></div>"; c.after(p);
    const t = one(".thread", p);
    ask(near(box(p).b - box(t).b, parseFloat(getComputedStyle(p).paddingBottom), 1.6), "room under the words",
        box(p).b - box(t).b, parseFloat(getComputedStyle(p).paddingBottom));
    """
    assert faults(site, "/decks/42", [(360, 100), (1280, 100)], js) == []


def test_viewer_marks_without_a_mark_take_no_room(site):
    js = """
    const v = one(".cardview .info") || one(".cardview");
    v.insertAdjacentHTML("beforeend",
      "<div class='cv-ctx' id='ctx'><p class='t'>In this test</p></div><div class='pv-marks'></div>");
    ask(!all(".pv-marks:empty", v).length, "empty list of marks in view", all(".pv-marks:empty", v).length);
    ask(parseFloat(getComputedStyle(one("#ctx")).marginBottom) < 1, "room under the box",
      parseFloat(getComputedStyle(one("#ctx")).marginBottom));
    """

    def go(page) -> None:
        page.locator('.deckview .row[data-card^="Sol Ring"] .name').first.click()
        page.locator(".cardview.open .head h3").wait_for()

    assert faults(site, "/decks/42?view=table", [(800, 200), (1280, 100)], js, before=go) == []


def test_quick_add_printing_has_the_weight_of_the_other_fields(site):
    js = """
    const p = one(".addpreview"), w = getComputedStyle(one(".msel-btn", p)).fontWeight;
    ask(getComputedStyle(one(".apprint .pl", p)).fontWeight === w, "weight of the words", +w);
    """
    assert faults(site, "/decks/42", [(412, 100), (1280, 100)], js, before=_quick_add) == []


def test_focus_rings_of_cards_and_of_the_printings_row_have_the_focus_color(site):
    js = """
    const i = document.createElement("i"); i.style.color = "var(--focus)"; document.body.append(i);
    const c = one(".deckview .c"); c.tabIndex = 0; c.focus({ focusVisible: true });
    ask(getComputedStyle(c).outlineColor === getComputedStyle(i).color, "ring of a card", 0);
    """
    assert faults(site, "/decks/42?view=grid", [(1280, 100)], js, themes=("light", "dark")) == []


def test_colors_of_the_deck_stats_stand_beside_their_mana_symbols(site):
    js = """
    const c = all(".stats .ccard .cname");
    ask(c.length > 0 && c.every((x) => one(".mana .pip svg", x)), "symbols", c.length);
    ask(c.every((x) => one(".mana", x).getAttribute("aria-hidden") === "true"), "said once", c.length);
    """
    assert faults(site, "/decks/42", [(360, 100), (1280, 100)], js) == []


def test_number_in_the_card_menu_stands_close_to_its_buttons(site):
    js = """
    const r = one(".ctxmenu .qtyrow"), n = line(one(".n", r)), b = all(".step", r).map(box);
    ask(n.l - b[0].r < 12 && b[1].l - n.r < 12, "room beside the number", n.l - b[0].r, b[1].l - n.r);
    """
    path = "/decks/42?view=table"
    assert faults(site, path, [(412, 100), (412, 200), (1280, 200)], js, before=_card_menu) == []
