from __future__ import annotations

import copy
import dataclasses
import itertools
import re
from pathlib import Path
from typing import Any

import pytest

from mtg_gateway import deckpage
from mtg_gateway.deck_stats import compute
from mtg_gateway.decks import (
    Change,
    DeckError,
    _printing_mismatches,
    fill_commander_names,
    no_card_called,
    parse_changes,
    plan,
    printing_plan_rows,
    refuse_row_and_whole,
)

from .conftest import COLLECTION, Stack, stack_with
from .test_deck_stats import _CAT, _basics, _cmdr, card, deck
from .test_decks_and_proxy import call, linked_user, structured
from .test_folder_move_delete import _browser, _setup
from .test_tool_review import BOLT, commander_deck

stack_options = stack_with(COLLECTION)
NAV = {"Sec-Fetch-Mode": "navigate", "Sec-Fetch-Site": "same-origin"}


async def test_a_bulk_move_shows_in_the_deck_list_at_once(stack: Stack) -> None:
    await linked_user(stack)
    ids = _setup(stack)
    b, csrf = await _browser(stack)
    try:
        inside = f"/decks?folder={ids['archive']}"
        assert "Loose deck" not in (await b.http.get(inside, headers=NAV)).text
        r = await b.http.post(
            "/decks/bulk",
            data={"csrf": csrf, "do": "move", "folder_id": str(ids["archive"]), "deck_id": ["202"]},
        )
        assert r.status_code == 303, r.text
        assert "Loose deck" in (await b.http.get(inside, headers=NAV)).text
    finally:
        await b.aclose()


async def test_the_registration_form_leaves_none_of_the_details_in_the_database(stack: Stack) -> None:
    await linked_user(stack)
    b, csrf = await _browser(stack)
    try:
        r = await b.http.post(
            "/decks/42/registration",
            data={
                "csrf": csrf,
                "first_name": "Quillon",
                "last_name": "Vantablume",
                "event": "Lantern Cup",
                "dci_number": "9081726354",
            },
        )
        assert r.status_code == 200, r.text[:300]
        assert stack.ark.account.pdfs[0]["firstName"] == "Quillon"
        files = Path(stack.h.settings.db_path).parent.glob(Path(stack.h.settings.db_path).name + "*")
        kept = b"".join(f.read_bytes() for f in files)
        assert b"alice" in kept
        for detail in ("Quillon", "Vantablume", "Lantern Cup", "9081726354"):
            assert detail.encode() not in kept, detail
    finally:
        await b.aclose()


def test_sideboard_copies_count_toward_the_four_copy_limit_in_constructed() -> None:
    side: dict[str, Any] = {"categories": ["Sideboard"]}
    d = deck([card("Opt", 3), _basics(57), card("Opt", 2, **side), card("Duress", 5, **side)], format_id=1)
    checks = compute(d)["checks"]
    assert checks["copy_limit_violations"] == [
        {"name": "Opt", "quantity": 5},
        {"name": "Duress", "quantity": 5},
    ], checks


def test_exactly_ten_canadian_highlander_points_are_allowed() -> None:
    d = deck(
        [card("Sol Ring", 1, canlander_points=4), card("Mox", 1, canlander_points=6), _basics(98)],
        format_id=25,
    )
    checks = compute(d)["checks"]
    assert checks["canlander_points"] == {"total": 10, "maximum": 10, "ok": True}
    assert checks["problems"] == []


def test_the_legality_chips_tooltip_names_every_failing_rule() -> None:
    d = deck([_cmdr("Aesi"), card("Opt", 2), _basics(50)], categories=_CAT)
    stats = compute(d)
    problems = stats["checks"]["legal_problems"]
    assert len(problems) >= 2
    chip = deckpage.legality_chip_html(d, stats).replace("&#x27;", "'")
    title = re.search(r'title=[\'"](.*?)[\'"]>', chip)
    assert title is not None
    for problem in problems:
        assert problem in title.group(1), problem


def test_greyed_deck_buttons_have_their_reason_written_under_them_for_phones() -> None:
    d = deck([_basics(1)])
    off = deckpage.social_html(d, own=False, writes_enabled=False)
    under = off.split("</div>", 1)[1]
    assert deckpage.WRITES_OFF_LINE in under and "id='social-off'" in under
    assert deckpage.WRITES_OFF_LINE not in deckpage.social_html(d, own=False)


def test_the_colour_cards_facts_never_leave_a_dot_alone_at_a_lines_start() -> None:
    d = deck([card("Opt", 4, types=["Instant"], mana_cost="{U}", colors=["Blue"], color_identity=["U"])])
    html = deckpage.colours_html(d, compute(d))
    subs = re.findall(r"<div class='sub'>(.{0,40})", html)
    assert subs and all(s.startswith("<span class='ui-dots-w'>") for s in subs), subs
    assert " · " not in html


def test_a_long_description_is_all_there_to_unfold() -> None:
    d = deck([])
    d.description = "Ramp early. " * 250 + "Then close with the finale."
    html = deckpage.description_html(d)
    assert "Then close with the finale." in html and "data-fold" in html


def _result(removed: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    return {
        "removed": removed or [],
        "added": [],
        "changed": [],
        "summary": {
            "before_size": 100,
            "after_size": 100,
            "cut": 3,
            "cut_pct": 3,
            "added": 0,
            "added_pct": 0,
            "kept": 90,
            "basic_land_changes": [],
        },
    }


def _compare(other: Any, result: dict[str, Any], **kw: Any) -> str:
    return deckpage.compare_page_html(
        deck([_cmdr("Aesi"), _basics(99)], categories=_CAT),
        other=other,
        other_name="Other",
        other_ref="43",
        paste="",
        result=result,
        precons={},
        **kw,
    )


def test_the_ab_test_offers_forge_games_only_when_both_decks_have_a_commander() -> None:
    flags: dict[str, Any] = {"csrf": "c0", "forge_on": True, "ab_on": True}
    with_one = deck([_cmdr("Ezuri"), _basics(99)], categories=_CAT)
    assert "name='forge'" in _compare(with_one, _result(), **flags)
    without = deck([_basics(100)])
    page = _compare(without, _result(), **flags)
    assert "/compare/ab" in page and "name='forge'" not in page


def test_compare_offers_no_forge_games_against_a_deck_without_a_commander() -> None:
    mine = deck([_cmdr("Aesi"), _basics(99)], categories=_CAT)
    other = deck([_cmdr("Ezuri"), _basics(99)], categories=_CAT)
    assert "/compare/forge" in deckpage.compare_forge_html(mine, other, "o", csrf="c0", forge_on=True)
    for a, b in ((mine, deck([_basics(100)])), (deck([_basics(100)]), other)):
        assert deckpage.compare_forge_html(a, b, "o", csrf="c0", forge_on=True) == ""


def test_compare_leaves_basic_lands_out_of_the_taken_out_list_and_its_count() -> None:
    rows = [{"name": "Island", "quantity": 5}, {"name": "Opt", "quantity": 1}]
    page = _compare({"Opt": 1}, _result(rows))
    table = page.split("Taken out of Other", 1)[1].split("</section>", 1)[0]
    assert "<span class='n'>1</span>" in table and "Opt" in table and "Island" not in table


def test_compare_counts_the_cards_taken_out_not_the_rows() -> None:
    rows = [{"name": "Arcane Signet", "quantity": 1}, {"name": "Cultivate", "quantity": 2}]
    page = _compare({"Opt": 1}, _result(rows))
    assert "Taken out of Other\u00a0<span class='n'>3</span>" in page


def test_a_custom_card_is_marked_where_the_viewer_opens_it() -> None:
    own = card("Grizzled Mentor", custom=True)
    row = deckpage._compare_row("Grizzled Mentor", "1x", {"grizzled mentor": own})
    assert "data-custom='1'" in row
    assert "data-custom" not in deckpage._compare_row("Opt", "1x", {"opt": card("Opt")})
    data = deckpage.goldfish_data(deck([own, card("Opt")]))
    marks = {c["name"]: c.get("custom") for c in data["library"]}
    assert marks == {"Grizzled Mentor": True, "Opt": None}


def test_a_chosen_folder_stays_chosen_when_the_folders_cannot_be_read() -> None:
    kept = deckpage.folder_options_html(None, "17")
    assert "<option value='17' selected>The folder you chose</option>" in kept
    assert "<option value=''>No folder" in kept
    assert "The folder you chose" not in deckpage.folder_options_html(None, "")
    assert "The folder you chose" not in deckpage.folder_options_html({"folders": []}, "17")


def test_the_goldfish_run_button_and_card_models_wrap_together_as_one_group() -> None:
    page = deckpage.goldfish_page_html(
        deck([_basics(60)]),
        forge_solo=None,
        csrf="c0",
        models="<button type='button'>Card models</button>",
    )
    group = re.search(r"<span class='gf-acts'>(.*?)</span></div>", page)
    assert group is not None
    assert "Run test" in group.group(1) and "Card models" in group.group(1)


@pytest.mark.parametrize(("reload", "hidden"), [(False, True), (True, False)])
def test_the_check_strip_shows_before_its_answer_only_on_a_reload(reload: bool, hidden: bool) -> None:
    tag = deckpage.deck_check_html("42", None, reload=reload).split(">", 1)[0]
    assert tag.endswith(" hidden") is hidden


def _commander_row(after: str) -> list[dict[str, Any]]:
    return [{"kind": "commander", "before": "(none)", "after": after}]


def test_a_commander_whose_name_holds_a_comma_is_not_cut_at_a_shorter_cards_name() -> None:
    d = deck([card("Vorel", 1), card("Vorel, the Tidecaller", 1)])
    rows = fill_commander_names(_commander_row("Vorel, the Tidecaller"), d, [])
    assert rows is not None and rows[0]["names"] == ["Vorel, the Tidecaller"]


def test_an_old_commander_row_is_named_from_the_changes_when_the_deck_lacks_the_card() -> None:
    changes = [{"action": "set_commander", "card_name": "Vorel, the Tidecaller"}]
    rows = fill_commander_names(_commander_row("Vorel, the Tidecaller"), deck([]), changes)
    assert rows is not None and rows[0]["names"] == ["Vorel, the Tidecaller"]


def test_only_a_decks_adds_allow_for_a_custom_card_the_deck_already_holds() -> None:
    assert no_card_called(["Rampant"]) == "No card is called “Rampant”."
    assert "unless the deck already has it" in no_card_called(["Rampant"], in_deck=True)


def test_a_printing_change_naming_a_row_leaves_the_cards_other_rows_alone() -> None:
    d = deck(
        [
            card("Sol Ring", 1, relation_id=1, card_id=11),
            card("Sol Ring", 2, relation_id=2, card_id=11),
        ]
    )
    specs, _rows = printing_plan_rows(d, [Change("set_finish", "Sol Ring", finish="Foil", relation_id=2)])
    assert [s["relation_ids"] for s in specs] == [[2]]
    assert specs[0]["quantity"] == 2


@pytest.mark.parametrize(
    ("raw", "after"),
    [
        ({"action": "set_mana_value", "mana_value": 5}, {"custom_cmc": 5.0}),
        ({"action": "set_label", "label": "Have"}, {"label": "Have,#656565"}),
        ({"action": "set_companion", "companion": True}, {"companion": True}),
        ({"action": "set_printing", "set_code": "cmr", "collector_number": "472"}, {}),
    ],
    ids=lambda v: v.get("action", "") if isinstance(v, dict) else "",
)
def test_a_change_naming_a_row_is_checked_on_that_row_only(
    raw: dict[str, Any], after: dict[str, Any]
) -> None:
    rows = [card("Sol Ring", n, relation_id=n, card_id=9 + n) for n in (1, 2)]
    changes = parse_changes([{**raw, "card_name": "Sol Ring", "relation_id": 2}])
    specs, _rows = printing_plan_rows(deck(rows), changes)
    assert specs[0]["relation_ids"] == [2]
    if raw["action"] == "set_printing":
        specs[0].update(cardid=10, modifiers={"Normal": 2})
        rows[1] = dataclasses.replace(rows[1], relation_id=3, card_id=10)
    assert _printing_mismatches(deck([rows[0], dataclasses.replace(rows[1], **after)]), specs) == []
    if after:
        assert _printing_mismatches(deck(rows), specs) == ["Sol Ring"]


@pytest.mark.parametrize("whole", [0, 1])
@pytest.mark.parametrize("other", [{"action": "set_mana_value", "mana_value": 5}, {"action": "remove"}])
def test_a_card_and_one_of_its_rows_do_not_change_in_one_proposal(whole: int, other: dict[str, Any]) -> None:
    changes = [{"action": "set_label", "label": "Have"}, other]
    changes = [{**ch, "card_name": "Sol Ring"} for ch in changes]
    changes[1 - whole]["relation_id"] = 2
    with pytest.raises(DeckError, match="propose"):
        refuse_row_and_whole(parse_changes(changes))


def test_a_line_about_one_row_names_its_category() -> None:
    d = deck([card("Sol Ring", 1, relation_id=n, card_id=9, categories=[c]) for n, c in ((1, "A"), (2, "B"))])
    for raw in ({"action": "set_label", "label": "Have"}, {"action": "set_mana_value", "mana_value": 5}):
        changes = parse_changes([{**raw, "card_name": "Sol Ring", "relation_id": 2}])
        assert printing_plan_rows(d, changes)[1][0]["category"] == "B"


def test_the_plans_lines_include_category_changes() -> None:
    d = deck([card("Sol Ring", 1, relation_id=1, card_id=11, categories=["Ramp"])])
    _before, _after, lines = plan(d, [Change("set_category", "Sol Ring", category="Artifacts")])
    assert any("Sol Ring" in line and "Artifacts" in line for line in lines), lines


@pytest.mark.parametrize(("finish", "price"), [("foil", 7.5), ("etched", 9.25), ("", 1.5)])
async def test_an_added_card_is_priced_in_its_own_finish(stack: Stack, finish: str, price: float) -> None:
    commander_deck(stack)
    stack.sf.cards.remove(BOLT)
    stack.sf.cards.append({**BOLT, "prices": {"usd": "1.5", "usd_foil": "7.5", "usd_etched": "9.25"}})
    token = await linked_user(stack)
    change = {"action": "add", "name": "Lightning Bolt", **({"finish": finish} if finish else {})}
    args = {"deck_id": "42", "changes": [change]}
    p = structured(await call(stack.h, token, "propose_deck_changes", args))
    assert p["deck_after"]["price_change"] == price, p["deck_after"]


def _second_row(stack: Stack, zone: str = "main") -> list[dict[str, Any]]:
    rows = stack.ark.decks[42]["cards"]
    own = next(r for r in rows if r["card"]["oracleCard"]["name"] == "Cultivate")
    rows.append({**own, "id": 5001, "quantity": 2, "modifier": "Foil"})
    if zone == "side":
        stack.ark.add_side_row(42, "Sol Ring", 1)
        for r in rows:
            if r["card"]["oracleCard"]["name"] == "Cultivate":
                r["categories"] = ["Maybeboard"]
    return rows


def _cultivates(stack: Stack) -> list[tuple[int, int, str]]:
    rows = stack.ark.decks[42]["cards"]
    return [
        (r["id"], r["quantity"], r["modifier"])
        for r in rows
        if r["card"]["oracleCard"]["name"] == "Cultivate"
    ]


@pytest.mark.parametrize("zone", ["main", "side"])
async def test_an_add_by_name_leaves_the_cards_other_row(stack: Stack, zone: str) -> None:
    _second_row(stack, zone)
    await linked_user(stack)
    decks = stack.gw.decks
    (first, _, _), other = _cultivates(stack)
    add = {"action": "add", "card_name": "Cultivate", "quantity": 1, "zone": zone}
    p = await decks.propose("user-1", "42", [add])
    done = await decks.apply("user-1", p["proposal_id"], via="browser", version=1)
    assert done["state"] == "applied", done
    assert _cultivates(stack) == [(first, 2, "Normal"), other]


@pytest.mark.parametrize("zone", ["main", "side"])
@pytest.mark.parametrize(
    ("in_deck", "finish", "then"),
    [
        (["Normal"], "foil", [(1, "Normal"), (2, "Foil")]),
        (["Foil"], "normal", [(1, "Foil"), (2, "Normal")]),
        (["Normal", "Foil"], "foil", [(1, "Normal"), (3, "Foil")]),
        (["Normal", "Foil"], "normal", [(3, "Normal"), (1, "Foil")]),
        (["Foil"], "", [(3, "Foil")]),
    ],
)
async def test_an_add_with_a_finish_is_saved_in_that_finish(
    stack: Stack, zone: str, in_deck: list[str], finish: str, then: list[tuple[int, str]]
) -> None:
    rows = stack.ark.decks[42]["cards"]
    own = next(r for r in rows if r["card"]["oracleCard"]["name"] == "Cultivate")
    rows.remove(own)
    own["card"]["options"] = ["Normal", "Foil"]
    where = ["Maybeboard"] if zone == "side" else own["categories"]
    for n, held in enumerate(in_deck):
        rows.append({**own, "id": 5001 + n, "quantity": 1, "modifier": held, "categories": where})
    if zone == "side":
        stack.ark.add_side_row(42, "Sol Ring", 1)
    await linked_user(stack)
    decks = stack.gw.decks
    add = {"action": "add", "card_name": "Cultivate", "quantity": 2, "zone": zone}
    p = await decks.propose("user-1", "42", [{**add, **({"finish": finish} if finish else {})}])
    done = await decks.apply("user-1", p["proposal_id"], via="browser", version=1)
    assert done["state"] == "applied", done
    assert [(n, held) for _, n, held in _cultivates(stack)] == then
    same = [r for r in stack.ark.decks[42]["cards"] if r["card"]["oracleCard"]["name"] == "Cultivate"]
    assert {r["card"]["id"] for r in same} == {own["card"]["id"]}
    assert all(r["categories"] == where for r in same), same


ADDED: dict[str, dict[str, str]] = {
    "plain": {},
    "foil": {"finish": "foil"},
    "normal": {"finish": "normal"},
    "printing in foil": {"set_code": "cmr", "collector_number": "424", "finish": "foil"},
    "printing": {"set_code": "cmr", "collector_number": "424"},
}


@pytest.mark.parametrize("zone", ["main", "side"])
@pytest.mark.parametrize("in_deck", [[], ["Normal"], ["Foil"], ["Normal", "Foil"]])
async def test_two_adds_of_one_card_each_keep_their_own_finish(
    stack: Stack, zone: str, in_deck: list[str]
) -> None:
    own = next(r for r in stack.ark.decks[42]["cards"] if r["card"]["oracleCard"]["name"] == "Cultivate")
    own["card"]["options"] = ["Normal", "Foil"]
    stack.ark._deck_printings()
    where = ["Maybeboard"] if zone == "side" else own["categories"]
    if zone == "side":
        stack.ark.add_side_row(42, "Sol Ring", 1)
    await linked_user(stack)
    decks = stack.gw.decks
    wrong = []
    for first, second in itertools.product(ADDED, ADDED):
        if first.startswith("printing") and second.startswith("printing"):
            continue
        rows = stack.ark.decks[42]["cards"]
        rows[:] = [r for r in rows if r["card"]["oracleCard"]["name"] != "Cultivate"]
        for n, held in enumerate(in_deck):
            rows.append({**own, "id": 5001 + n, "quantity": 1, "modifier": held, "categories": where})
        want = {"Normal": in_deck.count("Normal"), "Foil": in_deck.count("Foil")}
        adds = []
        for quantity, how in ((2, first), (4, second)):
            adds.append(
                {"action": "add", "card_name": "Cultivate", "quantity": quantity, "zone": zone, **ADDED[how]}
            )
            foil = "foil" in how or (how == "plain" and in_deck == ["Foil"])
            want["Foil" if foil else "Normal"] += quantity
        p = await decks.propose("user-1", "42", adds)
        done = await decks.apply("user-1", p["proposal_id"], via="browser", version=1)
        got = sorted((held, n) for _, n, held in _cultivates(stack))
        if done["state"] != "applied" or got != sorted((held, n) for held, n in want.items() if n):
            wrong.append((first, second, got, want))
    assert wrong == []


TWO_FACES = "Delver of Secrets // Insectile Aberration"


@pytest.mark.parametrize("zone", ["main", "side"])
@pytest.mark.parametrize(
    "names", [["Delver of Secrets"] * 2, ["Delver of Secrets", TWO_FACES], [TWO_FACES] * 2]
)
async def test_a_two_faced_card_keeps_its_finish_by_either_name(
    stack: Stack, zone: str, names: list[str]
) -> None:
    rows = stack.ark.decks[42]["cards"]
    own = next(r for r in rows if r["card"]["oracleCard"]["name"] == "Cultivate")
    if zone == "side":
        stack.ark.add_side_row(42, "Sol Ring", 1)
    printed = {
        **own["card"],
        "id": 7001,
        "oracleCard": {**own["card"]["oracleCard"], "name": TWO_FACES},
        "options": ["Normal", "Foil"],
    }
    where = ["Maybeboard"] if zone == "side" else own["categories"]
    rows.append(
        {**own, "id": 5001, "quantity": 1, "modifier": "Normal", "card": printed, "categories": where}
    )
    await linked_user(stack)
    decks = stack.gw.decks
    adds = [
        {"action": "add", "card_name": name, "quantity": quantity, "zone": zone, "finish": finish}
        for name, quantity, finish in zip(names, (2, 4), ("foil", "normal"), strict=True)
    ]
    for change, then in ((adds[:1], [("Foil", 2), ("Normal", 1)]), (adds, [("Foil", 4), ("Normal", 5)])):
        p = await decks.propose("user-1", "42", change)
        done = await decks.apply("user-1", p["proposal_id"], via="browser", version=1)
        assert done["state"] == "applied", done
        saved = stack.ark.decks[42]["cards"]
        got = [(r["modifier"], r["quantity"]) for r in saved if r["card"]["oracleCard"]["name"] == TWO_FACES]
        assert sorted(got) == then


async def test_an_add_in_a_finish_beside_a_removal_of_that_card_is_refused(stack: Stack) -> None:
    await linked_user(stack)
    with pytest.raises(DeckError, match="propose the removal and the add separately"):
        await stack.gw.decks.propose(
            "user-1",
            "42",
            [
                {"action": "remove", "card_name": "Cultivate"},
                {"action": "add", "card_name": "Cultivate", "quantity": 1, "finish": "foil"},
            ],
        )


ROW_CHANGES: list[dict[str, Any]] = [
    {"action": "set_label", "label": "Alpha"},
    {"action": "set_mana_value", "mana_value": 5},
    {"action": "set_companion", "companion": True},
    {"action": "set_back_face", "back_face": True},
    {"action": "set_finish", "finish": "normal"},
    {"action": "set_category", "category": "Ramp"},
    {"action": "remove"},
]


@pytest.mark.parametrize("change", ROW_CHANGES, ids=[c["action"] for c in ROW_CHANGES])
async def test_an_add_and_a_change_of_one_row_of_that_card_are_refused_together(
    stack: Stack, change: dict[str, Any]
) -> None:
    _second_row(stack)
    await linked_user(stack)
    add = {"action": "add", "card_name": "Cultivate", "quantity": 2}
    with pytest.raises(DeckError, match="propose them separately"):
        await stack.gw.decks.propose(
            "user-1", "42", [add, {**change, "card_name": "Cultivate", "relation_id": 5001}]
        )


async def test_an_older_stored_proposal_that_mixes_both_is_refused_before_anything_is_sent(
    stack: Stack, monkeypatch: pytest.MonkeyPatch
) -> None:
    _second_row(stack)
    await linked_user(stack)
    before = _cultivates(stack)
    with monkeypatch.context() as older:
        older.setattr("mtg_gateway.decks.refuse_row_and_whole", lambda changes: None)
        p = await stack.gw.decks.propose(
            "user-1",
            "42",
            [
                {"action": "set_category", "card_name": "Cultivate", "category": "Ramp"},
                {"action": "remove", "card_name": "Cultivate", "relation_id": 5001},
            ],
        )
    with pytest.raises(DeckError, match="propose them separately"):
        await stack.gw.decks.apply("user-1", p["proposal_id"], via="browser", version=1)
    assert _cultivates(stack) == before


@pytest.mark.parametrize(
    ("field", "value", "own"),
    [
        ("mana_value", 7, "set_mana_value"),
        ("mana_value", 0, "set_mana_value"),
        ("companion", True, "set_companion"),
        ("flipped_default", True, "set_back_face"),
    ],
)
async def test_an_assistants_add_never_drops_a_setting_without_a_word(
    stack: Stack, field: str, value: Any, own: str
) -> None:
    await linked_user(stack)
    with pytest.raises(DeckError, match=f"then use {own}"):
        await stack.gw.decks.propose("user-1", "42", [{"action": "add", "card_name": "Opt", field: value}])


@pytest.mark.parametrize("zone", ["main", "side"])
async def test_an_add_of_a_printing_that_stands_in_two_rows_raises_the_first(stack: Stack, zone: str) -> None:
    rows = _second_row(stack, zone)
    next(r for r in rows if r["id"] == 5001).update(modifier="Normal", label="Mine,#ff0000")
    await linked_user(stack)
    decks, (first, *others) = stack.gw.decks, _cultivates(stack)
    pin = {"set_code": "cmr", "collector_number": "424", "zone": zone}
    if zone == "side":
        pin["category"] = "Maybeboard"
    p = await decks.propose("user-1", "42", [{"action": "add", "card_name": "Cultivate", **pin}])
    done = await decks.apply("user-1", p["proposal_id"], via="browser", version=1)
    assert done["state"] == "applied", done
    assert _cultivates(stack) == [(first[0], first[1] + 1, first[2]), *others]


CULTIVATE: dict[str, Any] = {"card_name": "Cultivate", "relation_id": 1011}
SEEN: dict[str, tuple[dict[str, Any], int, int | None]] = {
    "a count": ({**CULTIVATE, "action": "set_quantity", "quantity": 3, "seen": 2}, 2, 3),
    "a count that is there": ({**CULTIVATE, "action": "set_quantity", "quantity": 3, "seen": 2}, 3, None),
    "a count from elsewhere": ({**CULTIVATE, "action": "set_quantity", "quantity": 3, "seen": 2}, 5, None),
    "an add": ({"action": "add", "card_name": "Cultivate", "quantity": 2, "seen": 1}, 1, 3),
    "an add that is there": ({"action": "add", "card_name": "Cultivate", "quantity": 2, "seen": 1}, 3, None),
    "an add beside others": ({"action": "add", "card_name": "Cultivate", "quantity": 2, "seen": 1}, 2, None),
}


@pytest.mark.parametrize("case", SEEN)
async def test_a_change_from_the_page_counts_once_and_only_from_the_count_it_was_made_for(
    stack: Stack, case: str
) -> None:
    change, have, ends = SEEN[case]
    await linked_user(stack)
    next(r for r in stack.ark.decks[42]["cards"] if r["id"] == 1011)["quantity"] = have
    decks = stack.gw.decks
    if ends is None:
        said = (
            "exactly as it is" if "is there" in case else f"has {have} in the deck now; nothing was changed"
        )
        with pytest.raises(DeckError, match=said):
            await decks.propose("user-1", "42", [change], row_flags=True)
        return
    p = await decks.propose("user-1", "42", [change], row_flags=True)
    await decks.apply("user-1", p["proposal_id"], via="browser", version=1)
    assert _cultivates(stack)[0][1] == ends


@pytest.mark.parametrize("zone", ["main", "side"])
@pytest.mark.parametrize(
    ("change", "ends"),
    [
        ({"action": "remove", "quantity": 1}, [1, 2, 2]),
        ({"action": "remove", "quantity": 4}, [1, 1]),
        ({"action": "set_quantity", "quantity": 1}, [1]),
        ({"action": "set_quantity", "quantity": 0}, []),
        ({"action": "remove"}, []),
    ],
    ids=["one", "four", "down to one", "to none", "all"],
)
async def test_copies_taken_off_by_name_come_off_the_last_rows(
    stack: Stack, zone: str, change: dict[str, Any], ends: list[int]
) -> None:
    rows = _second_row(stack, zone)
    rows.append({**next(r for r in rows if r["id"] == 5001), "id": 5002, "quantity": 3, "modifier": "Etched"})
    await linked_user(stack)
    decks, before = stack.gw.decks, _cultivates(stack)
    p = await decks.propose("user-1", "42", [{**change, "card_name": "Cultivate", "zone": zone}])
    done = await decks.apply("user-1", p["proposal_id"], via="browser", version=1)
    assert done["state"] == "applied", done
    assert _cultivates(stack) == [(rel, n, made) for (rel, _, made), n in zip(before, ends, strict=False)]


async def test_copies_taken_off_by_name_leave_a_commanders_row_for_last(stack: Stack) -> None:
    rows = _second_row(stack)
    first = next(r for r in rows if r["card"]["oracleCard"]["name"] == "Cultivate")
    next(r for r in rows if r["id"] == 5001).update(categories=["Commander"], quantity=1)
    first["quantity"] = 2
    await linked_user(stack)
    decks = stack.gw.decks
    p = await decks.propose("user-1", "42", [{"action": "remove", "card_name": "Cultivate", "quantity": 2}])
    await decks.apply("user-1", p["proposal_id"], via="browser", version=1)
    assert _cultivates(stack) == [(5001, 1, "Foil")]


@pytest.mark.parametrize("how", ["draft", "amend", "check"])
async def test_a_waiting_proposal_never_mixes_a_card_and_one_of_its_rows(stack: Stack, how: str) -> None:
    rows = stack.ark.decks[42]["cards"]
    own = next(r for r in rows if r["card"]["oracleCard"]["name"] == "Cultivate")
    rows.append({**own, "id": 5001, "modifier": "Foil"})
    await linked_user(stack)
    decks = stack.gw.decks
    whole = {"action": "set_label", "card_name": "Cultivate", "label": "Alpha"}
    one = {"action": "set_mana_value", "card_name": "Cultivate", "mana_value": 5, "relation_id": 5001}
    if how == "check":
        said = await decks.check_plan("user-1", "42", [whole, one])
        assert "propose them separately" in str(said["problems"])
        return
    first = await decks.propose("user-1", "42", [whole])
    if how == "amend":
        with pytest.raises(DeckError, match="propose them separately"):
            await decks.amend("user-1", first["proposal_id"], [whole, one], version=1)
        return
    token = await linked_user(stack)
    args = {"deck_id": "42", "changes": [whole]}
    first = structured(await call(stack.h, token, "propose_deck_changes", args))
    second = structured(await call(stack.h, token, "propose_deck_changes", {**args, "changes": [one]}))
    assert second["proposal_id"] != first["proposal_id"], second


@pytest.mark.parametrize("name, named", [("Cultivate", False), ("Cultivate", True), ("Swamp", True)])
async def test_an_add_in_a_finish_that_is_not_made_changes_nothing(
    stack: Stack, name: str, named: bool
) -> None:
    await linked_user(stack)
    rows = stack.ark.decks[42]["cards"]
    if name == "Swamp":
        rows[:] = [r for r in rows if r["card"]["oracleCard"]["name"] != name]
    decks, before = stack.gw.decks, copy.deepcopy(rows)
    printings = {"Cultivate": ("cmr", "424"), "Swamp": ("m21", "267")}
    add = {"action": "add", "card_name": name, "finish": "etched"}
    if named:
        add |= dict(zip(("set_code", "collector_number"), printings[name], strict=True))
    p = await decks.propose("user-1", "42", [add])
    with pytest.raises(DeckError, match="does not come in Etched"):
        await decks.apply("user-1", p["proposal_id"], via="browser", version=1)
    assert rows == before


@pytest.mark.parametrize("finish", ["Normal", "Foil"])
async def test_an_add_with_a_printing_grows_the_row_beside_the_commander_as_the_plan_says(
    stack: Stack, finish: str
) -> None:
    rows = _second_row(stack)
    first = next(r for r in rows if r["card"]["oracleCard"]["name"] == "Cultivate")
    first["modifier"] = finish
    next(r for r in rows if r["id"] == 5001).update(categories=["Commander"], quantity=1, modifier=finish)
    await linked_user(stack)
    decks = stack.gw.decks
    add = {"action": "add", "card_name": "Cultivate", "set_code": "cmr", "collector_number": "424"}
    p = await decks.propose("user-1", "42", [{**add, "finish": finish.lower()}])
    assert [r["fold"]["qty"] for r in p["rows"]] == [1], p["rows"]
    await decks.apply("user-1", p["proposal_id"], via="browser", version=1)
    assert _cultivates(stack) == [(first["id"], 2, finish), (5001, 1, finish)]


async def test_only_the_page_brings_a_row_back_as_it_was(stack: Stack) -> None:
    await linked_user(stack)
    add = {"action": "add", "card_name": "Cultivate", "label": "a" * 41, "back": True}
    with pytest.raises(DeckError, match="at most 40"):
        await stack.gw.decks.propose("user-1", "42", [add])
