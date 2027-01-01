from __future__ import annotations

import random
from typing import Any

import httpx
import pytest

from mtg_gateway.collection import parse_collection_import, typed_finish

from .conftest import Stack
from .test_old_pages_keep_newer_values import _form
from .test_one_binder import SUB, _binder, _owned
from .test_round8_g5_lists import WHO, _edit, _press, _said, member, stack_options  # noqa: F401
from .test_round8_g5_watch import _again, _go, _hub, _notice, _own, _row, b  # noqa: F401
from .test_watchlist import _post, _watch

NAMES = ("Opt", "Bolt", "Sol Ring", "Island")


def _kept(stack: Stack) -> list[list[tuple[Any, ...]]]:
    with stack.gw.db.tx() as c:
        return [
            [tuple(r) for r in c.execute(f"SELECT {what} WHERE sub = ? ORDER BY name", (SUB,))]
            for what in (
                "name, list_name, uses_defaults, alert_pct, alert_below FROM watch_cards",
                "name, list_name FROM list_cards",
                "name FROM watch_lists",
            )
        ]


async def test_undo_of_watching_an_owned_card_keeps_its_list(b, stack: Stack) -> None:  # noqa: F811
    _binder(stack, [_owned(1, "s1", "Opt")])
    stack.gw.prices.create_list(SUB, "A")
    await _hub(b, "o:s1:nonfoil", "list", list="A")
    was = _kept(stack)
    page = await _hub(b, "o:s1:nonfoil", "watch")
    made = _kept(stack)
    for _ in range(3):
        page = await _again(b, page)
        assert _kept(stack) == was
        page = await _again(b, page)
        assert _kept(stack) == made


@pytest.mark.parametrize("seed", range(6))
async def test_undo_and_redo_of_any_binder_change_give_back_what_was_there(
    b,  # noqa: F811
    stack: Stack,
    seed: int,
) -> None:
    rng, svc = random.Random(seed), stack.gw.prices
    _binder(stack, [_owned(i, f"s{i}", n) for i, n in enumerate(NAMES, 1)])
    for name in "AB":
        svc.create_list(SUB, name)
    await _post(b, "/binder/settings", {"alert_pct": "15"})
    pressed = 0
    for step in range(9):
        was = _kept(stack)
        ids = {r["name"]: r["id"] for r in svc.watched_cards(SUB)}
        keys = " ".join(
            f"w:{ids[n]}" if n in ids else f"o:s{NAMES.index(n) + 1}:nonfoil"
            for n in rng.sample(NAMES, rng.randint(1, 3))
        )
        action, more = rng.choice(
            [
                ("list", {"list": "A"}),
                ("list", {"list": "B"}),
                ("list", {"list": "-"}),
                ("list", {"new_list": f"N{step}"}),
                ("watch", {}),
                ("unwatch", {}),
                ("alerts", {"mode": "own", "alert_pct": "7", "alert_below": "3"}),
                ("alerts", {"mode": "defaults"}),
            ]
        )
        page = await _hub(b, keys, action, **more)
        made = _kept(stack)
        if "value='undo'" not in page:
            assert made == was
            continue
        for want in (was, made, was, made):
            page = await _again(b, page)
            assert _kept(stack) == want, (step, action, more, keys, _notice(page))
            pressed += 1
    assert pressed > 8


@pytest.mark.parametrize(
    ("given", "finish", "condition"),
    [
        ("Near Mint Non-Foil", "nonfoil", "NM"),
        ("Near Mint Not Foil", "nonfoil", "NM"),
        ("NM Nonfoil", "nonfoil", "NM"),
        ("NM without foil", "nonfoil", "NM"),
        ("Near Mint Foil", "foil", "NM"),
        ("Lightly Played Foil Etched", "etched", "LP"),
    ],
)
def test_a_finish_named_in_the_condition_is_read_whole(given: str, finish: str, condition: str) -> None:
    (item,) = parse_collection_import(f"Name,Condition\nOpt,{given}\n")
    assert (item["finish"], item["condition"]) == (finish, condition)
    assert "condition_given" not in item and "finish_given" not in item


@pytest.mark.parametrize(
    ("foil", "printing", "finish", "said"),
    [
        ("", "Foil", "foil", None),
        ("Normal", "Foil", "foil", ["Normal", "Foil"]),
        ("foil", "Normal", "foil", ["foil", "Normal"]),
        ("foil", "Etched", "etched", None),
        ("foil", "Borderless", "foil", None),
        ("", "", "nonfoil", None),
        ("Non-etched", "", "nonfoil", None),
    ],
)
def test_each_finish_column_of_a_file_is_read(
    foil: str, printing: str, finish: str, said: list[str] | None
) -> None:
    (item,) = parse_collection_import(f"Quantity,Name,Foil,Printing\n1,Sol Ring,{foil},{printing}\n")
    assert (item["finish"], item.get("finishes_given")) == (finish, said)


async def test_two_finish_columns_that_disagree_are_named(stack: Stack) -> None:
    from .test_browse_collection import NAV, import_list, linked
    from .test_round8_g5_collection import _said as said_of

    x = await linked(stack)
    try:
        text = "Quantity,Name,Foil,Printing\n1,Opt,Normal,Foil\n"
        r = await import_list(x, {"csrf": await x.csrf("/collection"), "action": "import", "text": text})
        said = said_of((await x.http.get(r.headers["location"], headers=NAV)).text)
        assert "Added as Foil, because the file gives more than one finish, “Normal” and “Foil”" in said
        assert "line 2 (Opt)" in said, said
    finally:
        await x.aclose()


def test_a_category_that_only_speaks_of_foil_is_no_finish() -> None:
    items = parse_collection_import("1 Opt [Foil payoffs]\n1 Island [Halo Foil]\n1 Swamp [Want in foil]\n")
    assert [i["finish"] for i in items] == ["nonfoil", "foil", "nonfoil"]


@pytest.mark.parametrize(
    "kind",
    [
        "Step-and-Compleat",
        "Oil Slick",
        "Oil Slick Raised",
        "Chocobo Track",
        "Invisible Ink",
        "Silver Scroll",
        "Shattered Glass",
        "First-Place",
        "Cosmic",
        "Embossed",
        "Ampersand",
        "Thick",
        "Cold",
        "Japan Showcase Fracture",
    ],
)
def test_every_printed_kind_of_foil_in_brackets_is_foil(kind: str) -> None:
    (item,) = parse_collection_import(f"1 Opt [{kind} Foil]\n")
    assert (item["name"], item["finish"]) == ("Opt", "foil")


@pytest.mark.parametrize(
    ("line", "finish"),
    [
        ("1 Opt (foil)", "foil"),
        ("1 Opt (Surge Foil)", "foil"),
        ("1 Opt (Foil Etched)", "etched"),
        ("1 Opt (XLN) 65 (foil)", "foil"),
        ("1 Opt (XLN) 65 (Non-Foil)", "nonfoil"),
        ("2x Opt (Surge Foil) [Ramp]", "foil"),
        ("2x Opt (Foil Etched) [Ramp]", "etched"),
        ("1 Opt (Nonfoil)", "nonfoil"),
        ("1 Opt (Nonfoil) [Ramp]", "nonfoil"),
        ("1 Opt (Extended Art Foil)", "foil"),
    ],
)
def test_a_finish_in_round_brackets_is_read_from_a_text_list(line: str, finish: str) -> None:
    items = parse_collection_import(f"{line}\n1 Island\n")
    assert [(i["name"], i["finish"]) for i in items] == [("Opt", finish), ("Island", "nonfoil")]
    assert items[0]["collector_number"] == ("65" if "65" in line else "")


@pytest.mark.parametrize("typed", ["Sol Ring *F* *CMDR*", "Sol Ring *CMDR* *F*"])
def test_a_commander_mark_does_not_hide_the_finish(typed: str) -> None:
    assert typed_finish(typed) == ("Sol Ring", "foil", "")


async def test_undo_of_an_undo_on_the_watchlist_counts_no_zero_cards(b, stack: Stack) -> None:  # noqa: F811
    was = await _own(b, stack, "Sol Ring", alert_below="2.5", new_list="Mine")
    form = await _form(b, "/watchlist", action="bulk")
    page = await _go(b, await b.http.post("/watchlist", data={**form, "do": "remove", "watch_id": was["id"]}))
    await _watch(b, name="Sol Ring")
    plain = _kept(stack)[0]
    for said in ("“Sol Ring” is watched again.", "Undone."):
        page = await _again(b, page, "/watchlist")
        assert said in page and _row(stack)["alert_below"] == 2.5
        page = await _again(b, page, "/watchlist")
        assert "0 cards" not in page and "Undone." in page and _kept(stack)[0] == plain


def _lose(stack: Stack, monkeypatch: pytest.MonkeyPatch) -> None:
    real, left = stack.ark.transport.handler, [1]

    async def handler(request: httpx.Request) -> Any:
        answer = real(request)
        if hasattr(answer, "__await__"):
            answer = await answer
        if request.method == "POST" and left[0]:
            left[0] -= 1
            raise httpx.ReadTimeout("lost", request=request)
        return answer

    monkeypatch.setattr(stack.ark.transport, "handler", handler)


DELETES = {
    "templates": {"action": "delete", "was_name": "Ramp"},
    "tags": {"action": "delete", "was_name": "Cut"},
    "custom": {"action": "delete", "was_name": "Grizzled Mentor", "understood": "1"},
    "pins": {"action": "unpin", "pin_id": "31"},
}


def _things(stack: Stack, tab: str) -> list[str]:
    mine = stack.ark.account
    rows = {"templates": mine.templates, "tags": mine.tags, "custom": mine.customs, "pins": mine.pins}[tab][
        WHO
    ]
    return sorted(str(r.get("name") or r.get("frontName") or r["card"]["oracleCard"]["name"]) for r in rows)


@pytest.mark.parametrize("tab", list(DELETES))
async def test_an_undo_whose_answer_was_lost_puts_back_once_and_all(
    member,  # noqa: F811
    stack: Stack,
    monkeypatch: pytest.MonkeyPatch,
    tab: str,
) -> None:
    mine = stack.ark.account.defaults[WHO]
    mine[9001] = ["Ramp"]
    was, had = {k: list(v) for k, v in mine.items()}, _things(stack, tab)
    page = await _edit(member, tab, {}, confirmed="1", **DELETES[tab])
    assert _things(stack, tab) != had
    _lose(stack, monkeypatch)
    page = await _press(member, page)
    assert _things(stack, tab) == had and mine == was, _said(page)
    assert "didn't answer" not in _said(page)
    if tab != "pins":
        page = await _press(member, page)
        assert _things(stack, tab) != had, _said(page)


async def test_undo_of_copies_changed_elsewhere_says_how_many_there_are(member, stack: Stack) -> None:  # noqa: F811
    pin = stack.ark.account.pins[WHO][0]
    page = await _edit(member, "pins", {}, action="edit", pin_id="31", quantity="3")
    pin["quantity"] = 6
    page = await _press(member, page)
    assert pin["quantity"] == 4 and "has 4 copies now" in _said(page), _said(page)
    assert "is as it was" not in _said(page)


async def test_a_change_from_an_old_page_speaks_of_the_name_it_has_now(member, stack: Stack) -> None:  # noqa: F811
    form = await _form(member, "/lists/templates?edit=11", action="edit")
    row = next(t for t in stack.ark.account.templates[WHO] if t["name"] == "Ramp")
    row["name"] = "Accel"
    switch = {k: v for k, v in form.items() if k != "in_price"}
    page = await _press(member, await _edit(member, "templates", switch))
    assert "Accel" in _said(page) and "Ramp" not in _said(page), _said(page)


async def test_an_older_undo_finds_a_template_that_was_put_back(member, stack: Stack) -> None:  # noqa: F811
    form = await _form(member, "/lists/templates?edit=11", action="edit")
    switch = {k: v for k, v in form.items() if k != "in_price"}
    older = await _edit(member, "templates", switch)
    page = await _edit(member, "templates", {}, action="delete", was_name="Ramp", confirmed="1")
    await _press(member, page)
    page = await _press(member, older)
    assert "Undone. “Ramp” is as it was." in _said(page), _said(page)


async def test_a_card_that_is_in_the_list_already_is_not_called_moved(b, stack: Stack) -> None:  # noqa: F811
    _binder(stack, [_owned(1, "s1", "Opt"), _owned(2, "s2", "Bolt")])
    stack.gw.prices.create_list(SUB, "A")
    await _hub(b, "o:s1:nonfoil", "list", list="A")
    assert "1 card is in “A” already." in await _hub(b, "o:s1:nonfoil", "list", list="A")
    assert "Moved 1 card to “A”." in await _hub(b, "o:s1:nonfoil o:s2:nonfoil", "list", list="A")
    assert "Took 2 cards out of their lists." in await _hub(b, "o:s1:nonfoil o:s2:nonfoil", "list", list="-")
    assert "2 cards are not in a list." in await _hub(b, "o:s1:nonfoil o:s2:nonfoil", "list", list="-")


def test_a_finish_column_that_cannot_be_read_is_named_beside_normal() -> None:
    (item,) = parse_collection_import("Quantity,Name,Finish,Printing\n1,Opt,Normal,Holo\n")
    assert (item["finish"], item.get("finish_given")) == ("nonfoil", "Holo")


async def test_undo_of_a_new_name_of_a_custom_card_speaks_of_the_name_it_has(member, stack: Stack) -> None:  # noqa: F811
    form = await _form(member, "/lists/custom?edit=41", action="edit")
    page = await _edit(member, "custom", form, f_n="Newname")
    for name in ("Grizzled Mentor", "Newname", "Grizzled Mentor"):
        page = await _press(member, page)
        assert f"“{name}” is as it was." in _said(page), _said(page)


async def test_a_lost_answer_is_told_when_the_list_cannot_be_read_either(
    member,  # noqa: F811
    stack: Stack,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    page = await _edit(member, "templates", {}, confirmed="1", **DELETES["templates"])
    real, lost = stack.ark.transport.handler, []

    async def handler(request: httpx.Request) -> Any:
        if lost:
            raise httpx.ConnectError("down", request=request)
        answer = real(request)
        if hasattr(answer, "__await__"):
            answer = await answer
        if request.method == "POST":
            lost.append(1)
            raise httpx.ReadTimeout("lost", request=request)
        return answer

    monkeypatch.setattr(stack.ark.transport, "handler", handler)
    page = await _press(member, page)
    assert "may have taken this change" in _said(page), _said(page)
    lost.clear()
    monkeypatch.setattr(stack.ark.transport, "handler", real)
    page = await _press(member, page)
    assert "Undone. “Ramp” is as it was." in _said(page), _said(page)
    assert _things(stack, "templates").count("Ramp") == 1


async def test_an_undo_on_the_watchlist_names_the_card_it_changed_too(b, stack: Stack) -> None:  # noqa: F811
    await _own(b, stack, "Sol Ring", alert_below="2.5")
    await _watch(b, name="Command Tower")
    ids = [r["id"] for r in stack.gw.prices.watched_cards(SUB)]
    form = await _form(b, "/watchlist", action="bulk")
    page = await _go(b, await b.http.post("/watchlist", data={**form, "do": "remove", "watch_id": ids}))
    await _watch(b, name="Sol Ring")
    page = await _again(b, page, "/watchlist")
    page = await _again(b, page, "/watchlist")
    assert "“Command Tower” is no longer watched." in page, _notice(page)
    assert "“Sol Ring” has its alert and list from before again." in page, _notice(page)


DRAGON = (
    "Folder Name,Quantity,Trade Quantity,Card Name,Set Code,Set Name,Card Number,Condition,Printing,"
    "Language,Price Bought,Date Bought\n"
    "Box,2,0,Sol Ring,CMR,Commander Legends,472,NearMint,Foil,English,1.20,2026-01-01\n"
)


@pytest.mark.parametrize(
    "first", ["sep=,", '"sep=,"', "sep=;", "SEP=,,,,", "sep = ,", "sep=\t", "sep=tab", "sep=\\t"]
)
def test_a_file_that_names_its_separator_first_is_read_as_a_csv(first: str) -> None:
    mark = ";" if ";" in first else "," if "," in first else "\t"
    text = f"{first}\r\n" + (DRAGON.replace(",", mark))
    (item,) = parse_collection_import(text)
    assert (item["name"], item["quantity"], item["finish"], item["condition"]) == (
        "Sol Ring",
        2,
        "foil",
        "NM",
    )
    assert (item["set"], item["collector_number"], item["line"]) == ("cmr", "472", 3)
    assert item["not_read"] == ["price"]


@pytest.mark.parametrize("watched", [True, False])
async def test_undo_of_a_move_follows_a_list_that_got_a_new_name(b, stack: Stack, watched: bool) -> None:  # noqa: F811
    for name in ("A", "B"):
        stack.gw.prices.create_list(SUB, name)
    _binder(stack, [_owned(1, "s1", "Opt")])
    key = f"w:{(await _own(b, stack, 'Sol Ring'))['id']}" if watched else "o:s1:nonfoil"
    await _hub(b, key, "list", list="A")
    page = await _hub(b, key, "list", list="B")
    stack.gw.prices.rename_list(SUB, "A", "Trades")
    page = await _again(b, page)
    _watches, owned, lists = _kept(stack)
    held = [r[1] for r in (_watches if watched else owned)]
    assert held == ["Trades"] and sorted(lists) == [("B",), ("Trades",)], page
    stack.gw.prices.rename_list(SUB, "B", "Keep")
    await _again(b, page)
    _watches, owned, lists = _kept(stack)
    assert [r[1] for r in (_watches if watched else owned)] == ["Keep"]
    assert sorted(lists) == [("Keep",), ("Trades",)]


async def test_a_foil_kind_in_square_brackets_that_is_no_finish_is_named(stack: Stack) -> None:
    from .test_browse_collection import NAV, import_list, linked
    from .test_round8_g5_collection import _said as said_of

    x = await linked(stack)
    try:
        text = "1 Opt [Extended Art Foil]\n1 Island [Ramp]\n"
        r = await import_list(x, {"csrf": await x.csrf("/collection"), "action": "import", "text": text})
        said = said_of((await x.http.get(r.headers["location"], headers=NAV)).text)
        assert "because “Extended Art Foil” in square brackets was read as a category: " in said, said
        assert "(Opt). For a finish, use round brackets." in said and "Island" not in said, said
    finally:
        await x.aclose()


@pytest.mark.parametrize(
    ("given", "kept"),
    [
        ("NearMint", "NM"),
        ("LightlyPlayed", "LP"),
        ("ModeratelyPlayed", "MP"),
        ("heavilyplayed", "HP"),
        ("Lightly_Played", "LP"),
        ("LightlyPlayed Foil", "LP"),
    ],
)
def test_a_condition_written_as_one_word_is_read(given: str, kept: str) -> None:
    (item,) = parse_collection_import(f"Name,Condition\nOpt,{given}\n")
    assert item["condition"] == kept and "condition_given" not in item


async def test_an_old_undo_does_not_follow_another_list_of_the_same_name(b, stack: Stack) -> None:  # noqa: F811
    for name in ("A", "B"):
        stack.gw.prices.create_list(SUB, name)
    _binder(stack, [_owned(1, "s1", "Opt")])
    await _hub(b, "o:s1:nonfoil", "list", list="A")
    page = await _hub(b, "o:s1:nonfoil", "list", list="B")
    stack.gw.prices.delete_list(SUB, "A")
    stack.gw.prices.create_list(SUB, "Other")
    stack.gw.prices.rename_list(SUB, "Other", "A")
    stack.gw.prices.rename_list(SUB, "A", "C")
    await _again(b, page)
    _watches, owned, lists = _kept(stack)
    assert owned == [("Opt", "A")] and sorted(lists) == [("A",), ("B",), ("C",)]
