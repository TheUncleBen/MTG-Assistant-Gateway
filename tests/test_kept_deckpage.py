from __future__ import annotations

import re
from html.parser import HTMLParser

import pytest

from mtg_gateway.archidekt import parse_deck
from mtg_gateway.deck_stats import compare, compute, stored
from mtg_gateway.decklist import DecklistError, ListCard, parse_decklist, to_text
from mtg_gateway.deckpage import (
    banner_html,
    cards_html,
    checks_panel_html,
    comments_html,
    compare_page_html,
    curve_html,
    export_box_html,
    goldfish_data,
    goldfish_page_html,
    social_html,
    stats_panel_html,
)

from .conftest import Stack
from .test_companion import NAV, linked_browser
from .test_deck_custom_cards import _custom
from .test_deck_stats import card, deck
from .test_goldfish_page import _deck

VOID = {"area", "br", "col", "embed", "hr", "img", "input", "link", "meta", "source", "wbr"}


class Tree(HTMLParser):
    def __init__(self, html: str) -> None:
        super().__init__()
        self.open: list[tuple[str, dict[str, str]]] = []
        self.seen: list[tuple[str, dict[str, str], list[tuple[str, dict[str, str]]]]] = []
        self.feed(html)

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        got = {k: v or "" for k, v in attrs}
        self.seen.append((tag, got, list(self.open)))
        if tag not in VOID:
            self.open.append((tag, got))

    def handle_endtag(self, tag: str) -> None:
        for i in range(len(self.open) - 1, -1, -1):
            if self.open[i][0] == tag:
                del self.open[i:]
                return

    def having(self, attr: str) -> list[tuple[str, dict[str, str], list[tuple[str, dict[str, str]]]]]:
        return [e for e in self.seen if attr in e[1]]


def classes(attrs: dict[str, str]) -> list[str]:
    return attrs.get("class", "").split()


def banner(d, stats: dict | None = None, **over) -> Tree:
    args: dict = {"own": True, "csrf": "t", "writes_enabled": True, **over}
    return Tree(banner_html(d, stats or {}, **args))


def of_class(tree: Tree, name: str) -> list[tuple[str, dict[str, str], list[tuple[str, dict[str, str]]]]]:
    return [e for e in tree.seen if name in classes(e[1])]


def test_a_newer_card_whose_text_allows_any_number_is_not_called_too_many() -> None:
    text = "A deck can have any number of cards named Tin Sparrow."
    d = deck([card("Tin Sparrow", 30, oracle_text=text), card("Brass Owl", 2)])
    over = str(compute(d)["checks"]["singleton_violations"])
    assert "Brass Owl" in over and "Tin Sparrow" not in over


def test_statistics_stored_under_the_old_spellings_are_read_under_the_new_ones() -> None:
    old = {
        "colour_pips": {"G": 1},
        "colour_identity": ["G"],
        "cards_colour_identity": ["G"],
        "checks": {"colour_identity_violations": ["Opt"]},
    }
    new = stored(old)
    assert new["color_pips"] == {"G": 1}
    assert new["color_identity"] == new["cards_color_identity"] == ["G"]
    assert new["checks"]["color_identity_violations"] == ["Opt"]


def test_a_markdown_heading_of_two_hashes_is_a_section() -> None:
    unread: list[str] = []
    cards = parse_decklist("## Tin Birds\n1 Sol Ring", unread)
    assert unread == [] and cards[0].categories == ["Tin Birds"]
    cards = parse_decklist("# Tin Birds\n1 Sol Ring", unread)
    assert unread == ["# Tin Birds"] and cards[0].categories == []


def test_a_line_far_longer_than_any_card_line_is_refused_before_it_is_matched() -> None:
    longest = "1 " + "Very " * 28 + "Long Name (abc) 123 *F* [Ramp,Artifact]"
    assert parse_decklist(longest)[0].quantity == 1
    with pytest.raises(DecklistError):
        parse_decklist("1 Sol Ring" + " " * 2000 + "x")


def test_commanders_lead_the_list_because_goldfish_takes_the_first_line_as_commander() -> None:
    cards = [
        ListCard(quantity=1, name="Sol Ring"),
        ListCard(quantity=1, name="Aesi", categories=["Commander"]),
    ]
    assert [line.split()[1] for line in to_text(cards).splitlines()] == ["Aesi", "Sol"]


def test_a_category_cannot_close_its_brackets_and_add_to_the_list_line() -> None:
    hostile = ListCard(quantity=1, name="Sol Ring", categories=["Ramp] *F* [x,y^z"])
    line = to_text([hostile])
    assert line.count("[") == 1 and line.count("]") == 1
    assert "," not in line and "^" not in line
    back = parse_decklist(line)
    assert len(back) == 1 and len(back[0].categories) == 1 and not back[0].foil


def test_a_deck_without_a_format_gets_no_legality_chip() -> None:
    stats = {"legality_problems": [{"name": "Opt", "status": "banned"}]}
    assert of_class(banner(deck([card("Opt")]), stats), "legal")
    assert not of_class(banner(deck([card("Opt")], format_id=None), stats), "legal")


def test_a_deck_without_tags_has_no_line_about_tags() -> None:
    d = deck([card("Opt")])
    assert not of_class(banner(d), "tags")
    d.tags = ["Combo"]
    assert of_class(banner(d), "tags")


def test_any_member_who_can_read_a_deck_is_offered_a_clone_of_it() -> None:
    forms = [e[1].get("form") for e in banner(deck([card("Opt")]), own=False).having("form")]
    assert "clonef" in forms


def test_the_edhplay_item_still_leads_to_edhplay_without_script() -> None:
    [(tag, attrs, _)] = banner(deck([card("Opt")])).having("data-edhplay")
    assert tag == "a" and re.match(r"https://(www\.)?edhplay\.com", attrs["href"])


def test_the_owner_is_named_in_the_facts_rows_where_a_phone_hides_the_avatar() -> None:
    tree = banner(deck([card("Opt")]))
    inside = [
        a
        for tag, a, up in tree.seen
        if tag == "a" and a.get("href") == "/users/o" and any("rows" in classes(u[1]) for u in up)
    ]
    assert len(inside) == 1


@pytest.mark.parametrize(
    "part, stats, hidden",
    [
        ("cost", {"priced_cards": 0, "price_total": 0}, True),
        ("cost", {"priced_cards": 3, "price_total": 4.5}, False),
        ("salt", {}, True),
        ("salt", {"salt_total": 0.0}, True),
        ("salt", {"salt_total": 2.5}, False),
    ],
)
def test_an_unknown_cost_and_a_zero_salt_sum_are_not_shown(part: str, stats: dict, hidden: bool) -> None:
    [(_, attrs, _)] = of_class(banner(deck([card("Opt")]), stats), part)
    assert ("hidden" in attrs) is hidden


def test_every_export_list_is_read_only_and_only_the_open_panes_copy_button_shows() -> None:
    tree = Tree(export_box_html(parse_deck(_deck())))
    areas = [a for tag, a, _ in tree.seen if tag == "textarea"]
    assert len(areas) > 1 and all("readonly" in a for a in areas)
    buttons = [a for _, a, _ in tree.having("data-pane-btn")]
    assert len(buttons) == len(areas) and sum("hidden" not in a for a in buttons) == 1


def test_a_down_vote_cast_elsewhere_shows_so_it_can_be_taken_back() -> None:
    d = deck([card("Opt")])
    d.user_vote = 2
    html = social_html(d, own=False)
    [(_, attrs, _)] = [e for e in Tree(html).having("data-social") if e[1]["data-social"] == "vote"]
    assert attrs["data-state"] == "2" and "Voted down" in html


def test_reading_the_thread_on_archidekt_is_a_button() -> None:
    tree = Tree(comments_html(deck([card("Opt")])))
    [link] = [a for t, a, _ in tree.seen if t == "a" and a.get("href") == "https://archidekt.com/decks/1"]
    assert "btn" in classes(link)


async def test_without_script_the_local_filter_has_a_button_that_sends_it(stack: Stack) -> None:
    b = await linked_browser(stack)
    try:
        tree = Tree((await b.http.get("/decks/42", headers=NAV)).text)
    finally:
        await b.aclose()
    sends = [
        a
        for tag, a, up in tree.seen
        if tag == "button"
        and a.get("type") == "submit"
        and any(u[0] == "noscript" for u in up)
        and any(u[1].get("id") == "viewform" for u in up)
    ]
    assert len(sends) == 1


def test_a_companion_row_is_marked_so_an_undo_can_restore_the_mark() -> None:
    d = deck([card("Tin Sparrow", companion=True), card("Brass Owl")])
    html = cards_html(d, view="text", group="category", sort="name", q="", own=True)
    marked = [a.get("data-card") for _, a, _ in Tree(html).having("data-companion")]
    assert marked == ["Tin Sparrow"]


def test_a_stack_of_only_custom_cards_comes_before_the_maybeboards() -> None:
    raw = _deck(
        customCards=[{"id": 3100, "quantity": 1, "categories": ["Homebrew"], "card": _custom(41, "Mentor")}]
    )
    d = parse_deck(raw)
    html = cards_html(d, view="text", group="category", sort="name", q="", own=True)
    order = [a["data-group"] for _, a, _ in Tree(html).having("data-group")]
    out = [name for name in order if name in d.excluded_categories()]
    assert out and order.index("Homebrew") < order.index(out[0])


def test_only_the_members_own_deck_is_marked_for_card_and_category_edits() -> None:
    d = parse_deck(_deck())
    for own in (True, False):
        html = cards_html(d, view="text", group="category", sort="name", q="", own=own)
        tree = Tree(html)
        [(_, root, _)] = [e for e in tree.seen if e[1].get("id") == "cards"]
        assert ("data-own" in root) is own
        assert bool(of_class(tree, "catdd")) is own


def test_a_category_outside_the_deck_is_tagged_under_its_count_and_never_struck() -> None:
    d = parse_deck(_deck())
    html = cards_html(d, view="text", group="category", sort="name", q="", own=True)
    tree = Tree(html)
    [(_, _, up)] = of_class(tree, "outtag")
    assert "h2" not in [u[0] for u in up]
    head = next(h for h in re.findall(r"<div class='stackhead'>.*?</section>", html) if "outtag" in h)
    assert head.index("class='meta'") < head.index("outtag")
    assert not [t for t, _, _ in tree.seen if t in ("s", "del", "strike")]


def test_a_stacks_count_reads_as_words() -> None:
    d = deck([card("Tin Sparrow", 4, categories=["Birds"])])
    html = cards_html(d, view="text", group="category", sort="name", q="", own=False)
    assert re.search(r"<div class='meta'>4 cards\u00a0· not\u00a0priced<", html)


def test_the_card_menus_icons_sit_in_a_template_out_of_the_pages_flow() -> None:
    d = deck([card("Opt")])
    icons = Tree(cards_html(d, view="text", group="category", sort="name", q="", own=True)).having("data-ic")
    assert icons and all("template" in [u[0] for u in up] for _, _, up in icons)


def test_the_fold_lists_every_card_without_a_category() -> None:
    names = [f"Stray {n}" for n in range(12)]
    d = deck([card(n) for n in names])
    html = checks_panel_html(d, compute(d))
    fold = re.search(r"<details class='fold chk-list'>.*?</details>", html, re.S).group(0)
    assert all(f"{n}," in fold or f"{n}</p>" in fold for n in names)


def test_a_charts_choices_are_compact_segmented_switches() -> None:
    d = deck([card("Opt", cmc=1.0, types=["Instant"])])
    tree = Tree(stats_panel_html(d, compute(d)))
    buttons = [e for e in tree.having("data-set") if e[1]["data-set"] in ("curve", "chart")]
    assert {a["data-set"] for _, a, _ in buttons} == {"curve", "chart"}
    assert all("ui-seg" in classes(up[-1][1]) for _, _, up in buttons)


def test_a_mana_value_with_no_cards_is_a_label_and_not_a_button() -> None:
    tree = Tree(curve_html([card("Opt", cmc=1.0, types=["Instant"])]))
    labels = [(t, "data-focus" in a) for t, a, _ in of_class(tree, "mv")]
    assert ("button", True) in labels and ("span", False) in labels
    assert ("button", False) not in labels


def test_a_rarity_name_picks_out_its_cards_as_a_type_does() -> None:
    d = deck([card("Tin Sparrow", rarity="mythic", types=["Creature"])])
    tree = Tree(stats_panel_html(d, compute(d)))
    picks = [a for _, a, _ in of_class(tree, "rowbtn") if a.get("data-focus-label") == "Mythic"]
    assert len(picks) == 1 and "tin sparrow" in picks[0]["data-focus"]


def compared(other_ref: str, *, results: bool = True) -> Tree:
    d = parse_deck(_deck())
    other = parse_deck(_deck(id=43))
    return Tree(
        compare_page_html(
            d,
            other=other if results else None,
            other_name="Other",
            other_ref=other_ref,
            paste="",
            result=compare(other, d) if results else None,
            precons={},
            csrf="t",
            forge_on=True,
        )
    )


def orange(tree: Tree) -> list[str]:
    return [
        next((u[1].get("action", "") for u in reversed(up) if u[0] == "form"), "")
        for tag, a, up in tree.seen
        if tag == "button" and {"primary", "btn-primary"} & set(classes(a))
    ]


def test_forge_pairs_two_decks_so_a_snapshot_comparison_gets_no_forge_panel() -> None:
    assert of_class(compared("43"), "cmp-forge")
    assert not of_class(compared("snap_abc"), "cmp-forge")


def test_the_one_orange_button_leaves_compare_once_results_show() -> None:
    assert orange(compared("", results=False)) == ["/decks/42/compare"]
    assert orange(compared("43")) == ["/decks/42/compare/forge"]


def test_extra_copies_of_a_commander_stay_in_the_library() -> None:
    d = deck(
        [card("Aesi", 3, categories=["Commander"]), card("Opt")],
        categories=[{"name": "Commander", "isPremier": True, "includedInDeck": True}],
    )
    data = goldfish_data(d)
    assert [(c["name"], c["qty"]) for c in data["commanders"]] == [("Aesi", 1)]
    assert {c["name"]: c["qty"] for c in data["library"]} == {"Aesi": 2, "Opt": 1}


def test_a_gateway_without_forge_results_shows_no_solo_test_line() -> None:
    d = parse_deck(_deck())
    assert of_class(Tree(goldfish_page_html(d, forge_solo=None, csrf="t")), "gf-solo")
    assert not of_class(Tree(goldfish_page_html(d, csrf="t")), "gf-solo")


async def test_the_deck_count_includes_every_deck_and_says_how_many_are_in_folders(stack: Stack) -> None:
    ark = stack.ark
    ark.folders["alice"] = [{"id": 501, "name": "Commander", "private": False}]
    ark.decks[46] = dict(ark.decks[42], id=46, name="In a folder")
    ark.deck_folder[46] = 501
    ark.users["alice"]["decks"].append(46)
    b = await linked_browser(stack)
    try:
        page = (await b.http.get("/decks", headers=NAV)).text
    finally:
        await b.aclose()
    count = re.search(r"id='decks-total'[^>]*>([^<]*)<", page).group(1)
    assert re.findall(r"\d+", count) == ["2", "1"] and "folder" in count


async def test_an_older_link_that_carries_a_formats_name_still_picks_that_format(stack: Stack) -> None:
    b = await linked_browser(stack)
    try:
        tree = Tree((await b.http.get("/decks?format=Pauper+EDH", headers=NAV)).text)
    finally:
        await b.aclose()
    picked = [
        a["value"]
        for t, a, up in tree.seen
        if t == "option" and "selected" in a and up[-1][1].get("id") == "f-format"
    ]
    assert picked == ["paupercommander"]
