from __future__ import annotations

import pytest

from mtg_gateway import modes
from mtg_gateway.archidekt import ArchidektClient, ArchidektError, Pacer
from mtg_gateway.decks import (
    OPEN_TABS_NOTE,
    DeckError,
    category_line,
    deck_categories,
)

from .conftest import Stack
from .fake_archidekt import FakeArchidekt
from .test_deck_categories import RAMP, SUB, _cats, _filed, _give_categories, _ready, _svc
from .test_decks_and_proxy import call, linked_user, structured  # noqa: F401


@pytest.fixture(autouse=True)
def _never_delete_a_full_category(stack: Stack):
    yield
    assert stack.ark.category_deletes_with_cards == []


async def test_create_category_sends_the_forms_body() -> None:
    ark = FakeArchidekt()
    client = ArchidektClient("https://archidekt.com/api", "test", Pacer(0.0), http=ark.client())
    token = (await client.login("alice", "pw-alice"))["access"]
    body = {"name": "Ramp", "includedInDeck": True, "includedInPrice": False, "isPremier": False}
    await client.create_category(token, "42", {**body, "extra": "never sent", "id": 5})
    assert ("POST", "/api/decks/createCategory/") in ark.calls
    assert ark.category_creates == [{**body, "id": None, "deck": 42}]
    assert _cats(ark)["Ramp"]["includedInPrice"] is False


@pytest.mark.parametrize("bad", [{"name": " "}, {"isPremier": "yes"}, {"includedInDeck": None}])
async def test_create_category_refuses_a_bad_body_before_sending(bad: dict) -> None:
    ark = FakeArchidekt()
    client = ArchidektClient("https://archidekt.com/api", "test", Pacer(0.0), http=ark.client())
    token = (await client.login("alice", "pw-alice"))["access"]
    body = {"name": "Ramp", "includedInDeck": True, "includedInPrice": True, "isPremier": False, **bad}
    with pytest.raises(ArchidektError):
        await client.create_category(token, "42", body)
    with pytest.raises(ArchidektError):
        await client.create_category(token, "4x2", {**body, **{"name": "Ok"}})
    assert ark.category_creates == []


async def test_delete_category_sends_a_delete_by_record_id() -> None:
    ark = FakeArchidekt()
    _give_categories(ark)
    ark.decks[42]["categories"].append({"name": "Spare", "isPremier": False, "includedInDeck": True})
    client = ArchidektClient("https://archidekt.com/api", "test", Pacer(0.0), http=ark.client())
    token = (await client.login("alice", "pw-alice"))["access"]
    deck = await client.get_deck(token, "42")
    spare = next(c for c in deck.categories if c["name"] == "Spare")
    await client.delete_category(token, "42", spare["id"])
    assert ("DELETE", f"/api/decks/category/{spare['id']}/") in ark.calls
    assert "Spare" not in _cats(ark)
    for bad in (True, 0, "5"):
        with pytest.raises(ArchidektError):
            await client.delete_category(token, "42", bad)


async def test_a_new_category_reads_as_one_line_and_sends_nothing(stack: Stack) -> None:
    await _ready(stack)
    p = await _svc(stack).propose_categories(
        SUB, "42", [{"action": "create", "category": "Removal", "not_in_price": True}]
    )
    assert p["diff"] == "New category “Removal”: Not in price on. " + OPEN_TABS_NOTE
    assert p["diff"] == category_line(p["rows"][0]) + " " + OPEN_TABS_NOTE
    assert stack.ark.category_creates == [] and stack.ark.category_deletes == []


@pytest.mark.parametrize(
    ("changes", "says"),
    [
        ([{"action": "create", "category": "ramp"}], "already has a category named “ramp”"),
        ([{"action": "create", "category": "A, B"}], "comma"),
        ([{"action": "create", "category": ""}], "1 to 60 characters"),
        ([{"action": "create", "category": "X", "rename_to": "Y"}], "unknown field rename_to"),
        ([{"action": "delete", "category": "Ramp", "premier": True}], "unknown field premier"),
        ([{"action": "drop", "category": "Ramp"}], "change, create or delete"),
        (
            [{"action": "create", "category": "Mana"}, {"category": "Ramp", "rename_to": "mana"}],
            "already has a category named “mana”",
        ),
        ([{"action": "delete", "category": "Nope"}], "The deck has no category “Nope”."),
        (
            [{"action": "delete", "category": "Ramp"}],
            "“Ramp” still has 2 cards. Archidekt only deletes an empty category",
        ),
        ([{"action": "delete", "category": "Ramp", "move_cards_to": "Ramp"}], "to itself"),
        ([{"action": "delete", "category": "Ramp", "move_cards_to": "Gone"}], "no category “Gone”"),
        (
            [
                {"action": "delete", "category": "Ramp", "move_cards_to": "Maybeboard"},
                {"action": "delete", "category": "Maybeboard"},
            ],
            "deleted by this change too",
        ),
        (
            [{"action": "delete", "category": "Ramp", "move_cards_to": "Maybeboard"}, {"category": "Ramp"}],
            "listed twice",
        ),
    ],
)
async def test_refused_before_anything_is_proposed(stack: Stack, changes: list, says: str) -> None:
    await _ready(stack)
    svc = _svc(stack)
    before = svc.db.count_pending_proposals(SUB)
    with pytest.raises(DeckError) as exc:
        await svc.propose_categories(SUB, "42", changes)
    assert exc.value.kind == "invalid" and says in str(exc.value)
    assert svc.db.count_pending_proposals(SUB) == before


async def test_a_delete_with_cards_names_the_count_for_the_page(stack: Stack) -> None:
    await _ready(stack)
    with pytest.raises(DeckError) as exc:
        await _svc(stack).propose_categories(SUB, "42", [{"action": "delete", "category": "Ramp"}])
    assert exc.value.extra == {"category": "Ramp", "cards": 2}


async def test_a_delete_that_moves_cards_says_where(stack: Stack) -> None:
    await _ready(stack)
    stack.ark.decks[42]["categories"].append({"name": "Lands", "isPremier": False, "includedInDeck": True})
    p = await _svc(stack).propose_categories(
        SUB, "42", [{"action": "delete", "category": "Ramp", "move_cards_to": "Lands"}]
    )
    assert p["diff"] == "Delete category “Ramp”: its 2 cards move to “Lands” first. " + OPEN_TABS_NOTE
    assert modes.category_wait(p["rows"]) is None


@pytest.mark.parametrize(
    ("changes", "why"),
    [
        ([{"action": "create", "category": "Legends", "premier": True}], modes.CATEGORY_COMMANDER_REASON),
        ([{"action": "create", "category": "Maybe", "not_in_deck": True}], modes.CATEGORY_COUNTS_REASON),
        (
            [{"action": "delete", "category": "Commander", "move_cards_to": "Ramp"}],
            modes.CATEGORY_COMMANDER_REASON,
        ),
        (
            [{"action": "delete", "category": "Ramp", "move_cards_to": "Maybeboard"}],
            modes.CATEGORY_COUNTS_REASON,
        ),
        ([{"action": "delete", "category": "Maybeboard"}], modes.CATEGORY_COUNTS_REASON),
        ([{"action": "create", "category": "Removal"}], None),
        ([{"action": "create", "category": "Spare", "not_in_price": True}], None),
    ],
)
async def test_what_waits_for_the_members_press(stack: Stack, changes: list, why: str | None) -> None:
    await _ready(stack)
    p = await _svc(stack).propose_categories(SUB, "42", changes)
    assert modes.category_wait(p["rows"]) == why
    assert modes.risk_of("categories", p["rows"])[0] == "high"


async def test_the_settings_page_asks_before_any_delete(stack: Stack) -> None:
    await _ready(stack)
    stack.ark.decks[42]["categories"].append({"name": "Spare", "isPremier": False, "includedInDeck": True})
    p = await _svc(stack).propose_categories(SUB, "42", [{"action": "delete", "category": "Spare"}])
    assert modes.hand_edit_confirm("categories", p["rows"]) == modes.CATEGORY_DELETE_CONFIRM
    assert modes.auto_waits("categories", p["rows"]) is None


async def test_create_applies_with_backup_snapshot_and_read_back(stack: Stack) -> None:
    await _ready(stack)
    ark, svc = stack.ark, _svc(stack)
    before = set(ark.decks)
    p = await svc.propose_categories(
        SUB, "42", [{"action": "create", "category": "Removal", "not_in_price": True}]
    )
    out = await svc.apply(SUB, p["proposal_id"], via="browser")
    assert out["state"] == "applied" and out["result"]["verified"] is True, out
    assert ark.category_creates == [
        {
            "name": "Removal",
            "includedInDeck": True,
            "includedInPrice": False,
            "isPremier": False,
            "id": None,
            "deck": 42,
        }
    ]
    assert _cats(ark)["Removal"]["includedInPrice"] is False
    assert int(out["result"]["backup_deck_id"]) in set(ark.decks) - before
    assert out["result"]["categories_saved"] == ["Removal"]
    assert ark.patches == [] and ark.category_patches == []


async def test_a_create_the_server_drops_is_reported(stack: Stack) -> None:
    await _ready(stack)
    ark, svc = stack.ark, _svc(stack)
    ark.category_create_ignored = True
    p = await svc.propose_categories(SUB, "42", [{"action": "create", "category": "Removal"}])
    with pytest.raises(DeckError) as exc:
        await svc.apply(SUB, p["proposal_id"], via="browser")
    assert exc.value.kind == "verify_mismatch" and "“Removal” (category not found)" in str(exc.value)


async def test_a_name_taken_on_archidekt_since_is_caught_before_writing(stack: Stack) -> None:
    await _ready(stack)
    ark, svc = stack.ark, _svc(stack)
    p = await svc.propose_categories(SUB, "42", [{"action": "create", "category": "Removal"}])
    real = svc._backup_shared

    async def meanwhile(*args, **kwargs):
        made = await real(*args, **kwargs)
        ark.decks[42]["categories"].append({"name": "removal", "isPremier": False, "includedInDeck": True})
        return made

    svc._backup_shared = meanwhile
    with pytest.raises(DeckError) as exc:
        await svc.apply(SUB, p["proposal_id"], via="browser")
    assert exc.value.kind == "stale" and ark.category_creates == []


async def test_delete_of_an_empty_category(stack: Stack) -> None:
    await _ready(stack)
    ark, svc = stack.ark, _svc(stack)
    ark.decks[42]["categories"].append({"name": "Spare", "isPremier": False, "includedInDeck": True})
    spare = next(c for c in deck_categories(await svc.get_own_deck(SUB, "42")) if c["name"] == "Spare")
    p = await svc.propose_categories(SUB, "42", [{"action": "delete", "id": spare["id"]}])
    assert p["diff"] == "Delete category “Spare”. " + OPEN_TABS_NOTE
    out = await svc.apply(SUB, p["proposal_id"], via="browser")
    assert out["state"] == "applied" and out["result"]["verified"] is True, out
    assert ark.category_deletes == [spare["id"]] and "Spare" not in _cats(ark)
    assert out["result"]["categories_saved"] == ["Spare (deleted)"]


async def test_delete_moves_the_cards_first_then_deletes(stack: Stack) -> None:
    await _ready(stack)
    ark, svc = stack.ark, _svc(stack)
    ark.decks[42]["categories"].append({"name": "Lands", "isPremier": False, "includedInDeck": True})
    for row in ark.decks[42]["cards"]:
        if row["card"]["oracleCard"]["name"] == "Cultivate":
            row["categories"] = ["Ramp", "Lands"]
    p = await svc.propose_categories(
        SUB, "42", [{"action": "delete", "category": "Ramp", "move_cards_to": "lands"}]
    )
    out = await svc.apply(SUB, p["proposal_id"], via="browser")
    assert out["state"] == "applied" and out["result"]["verified"] is True, out
    assert "Ramp" not in _cats(ark) and _filed(ark, "Lands") == sorted(RAMP)
    cultivate = next(r for r in ark.decks[42]["cards"] if r["card"]["oracleCard"]["name"] == "Cultivate")
    assert cultivate["categories"] == ["Lands"]
    assert len(ark.patches) == 2 and len(ark.category_deletes) == 1


async def test_delete_and_rename_together_keep_the_new_names(stack: Stack) -> None:
    await _ready(stack)
    ark, svc = stack.ark, _svc(stack)
    ark.decks[42]["categories"].append({"name": "Spare", "isPremier": False, "includedInDeck": True})
    for row in ark.decks[42]["cards"]:
        if row["card"]["oracleCard"]["name"] == "Cultivate":
            row["categories"] = ["Spare", "Ramp"]
    p = await svc.propose_categories(
        SUB,
        "42",
        [
            {"category": "Ramp", "rename_to": "Mana"},
            {"action": "delete", "category": "Spare", "move_cards_to": "Ramp"},
        ],
    )
    out = await svc.apply(SUB, p["proposal_id"], via="browser")
    assert out["state"] == "applied" and out["result"]["verified"] is True, out
    assert "Ramp" not in _cats(ark) and "Spare" not in _cats(ark)
    assert _filed(ark, "Mana") == sorted(RAMP)


async def test_a_card_filed_since_the_moves_stops_the_delete(stack: Stack) -> None:
    await _ready(stack)
    ark, svc = stack.ark, _svc(stack)
    ark.decks[42]["categories"].append({"name": "Lands", "isPremier": False, "includedInDeck": True})
    p = await svc.propose_categories(
        SUB, "42", [{"action": "delete", "category": "Ramp", "move_cards_to": "Lands"}]
    )
    real = svc._send

    async def and_one_more(*args, **kwargs):
        await real(*args, **kwargs)
        ark.decks[42]["cards"][0]["categories"] = ["Ramp"]

    svc._send = and_one_more
    with pytest.raises(DeckError) as exc:
        await svc.apply(SUB, p["proposal_id"], via="browser")
    assert "“Ramp” (still has cards on Archidekt, so it was not deleted)" in str(exc.value)
    assert ark.category_deletes == []


async def test_delete_unused_deletes_every_empty_category_one_at_a_time(stack: Stack) -> None:
    await _ready(stack)
    ark, svc = stack.ark, _svc(stack)
    for name in ("Spare", "Old"):
        ark.decks[42]["categories"].append({"name": name, "isPremier": False, "includedInDeck": True})
    p = await svc.propose_categories(SUB, "42", [], delete_unused=True)
    assert sorted(r["name"] for r in p["rows"]) == ["Maybeboard", "Old", "Spare"]
    out = await svc.apply(SUB, p["proposal_id"], via="browser")
    assert out["state"] == "applied", out
    assert len(ark.category_deletes) == 3 and {"Spare", "Old", "Maybeboard"}.isdisjoint(_cats(ark))
    assert "Ramp" in _cats(ark)
    with pytest.raises(DeckError, match="no unused categories"):
        await svc.propose_categories(SUB, "42", [], delete_unused=True)


async def test_a_category_without_a_record_gets_one_with_the_switches_asked(stack: Stack) -> None:
    await _ready(stack)
    ark, svc = stack.ark, _svc(stack)
    ark.category_no_record.add("Maybeboard")
    cats = {c["name"]: c for c in deck_categories(await svc.get_own_deck(SUB, "42"))}
    assert cats["Maybeboard"]["record"] is False and cats["Maybeboard"]["editable"] is True
    p = await svc.propose_categories(SUB, "42", [{"category": "Maybeboard", "not_in_price": False}])
    assert p["diff"] == "Category “Maybeboard”: Not in price off. " + OPEN_TABS_NOTE
    out = await svc.apply(SUB, p["proposal_id"], via="browser")
    assert out["state"] == "applied" and out["result"]["verified"] is True, out
    assert ark.category_creates[0]["name"] == "Maybeboard" and ark.category_patches == []
    assert (
        isinstance(_cats(ark)["Maybeboard"]["id"], int)
        and _cats(ark)["Maybeboard"]["includedInPrice"] is True
    )


async def test_a_category_without_a_record_has_nothing_to_delete(stack: Stack) -> None:
    await _ready(stack)
    stack.ark.category_no_record.add("Maybeboard")
    with pytest.raises(DeckError, match="no record on Archidekt yet"):
        await _svc(stack).propose_categories(SUB, "42", [{"action": "delete", "category": "Maybeboard"}])


async def test_restore_makes_a_deleted_category_again_with_its_cards(stack: Stack) -> None:
    await _ready(stack)
    ark, svc = stack.ark, _svc(stack)
    ark.decks[42]["categories"].append({"name": "Lands", "isPremier": False, "includedInDeck": True})
    _cats(ark)["Ramp"]["includedInPrice"] = False
    p = await svc.propose_categories(
        SUB, "42", [{"action": "delete", "category": "Ramp", "move_cards_to": "Lands"}]
    )
    done = await svc.apply(SUB, p["proposal_id"], via="browser")
    assert done["state"] == "applied"
    r = await svc.propose_restore(SUB, done["result"]["snapshot_id"])
    assert (
        "New category “Ramp” (deleted since the snapshot): Not in price on. " + OPEN_TABS_NOTE
        in r["diff"].splitlines()
    )
    back = await svc.apply(SUB, r["proposal_id"], via="browser")
    assert back["state"] == "applied" and back["result"]["verified"] is True, back
    assert _cats(ark)["Ramp"]["includedInPrice"] is False and _filed(ark, "Ramp") == sorted(RAMP)


async def test_restore_deletes_a_category_added_since_once_it_is_empty(stack: Stack) -> None:
    await _ready(stack)
    ark, svc = stack.ark, _svc(stack)
    p = await svc.propose_categories(SUB, "42", [{"action": "create", "category": "Removal"}])
    done = await svc.apply(SUB, p["proposal_id"], via="browser")
    assert done["state"] == "applied"
    r = await svc.propose_restore(SUB, done["result"]["snapshot_id"])
    assert "Delete category “Removal” (added since the snapshot). " + OPEN_TABS_NOTE in r["diff"].splitlines()
    back = await svc.apply(SUB, r["proposal_id"], via="browser")
    assert back["state"] == "applied" and back["result"]["verified"] is True, back
    assert "Removal" not in _cats(ark)


async def test_restore_makes_a_deleted_maybeboard_record_again(stack: Stack) -> None:
    await _ready(stack)
    ark, svc = stack.ark, _svc(stack)
    for row in ark.decks[42]["cards"]:
        if row["categories"] == ["Maybeboard"]:
            row["categories"] = ["Ramp"]
    p = await svc.propose_categories(SUB, "42", [{"action": "delete", "category": "Maybeboard"}])
    done = await svc.apply(SUB, p["proposal_id"], via="browser")
    assert done["state"] == "applied" and "Maybeboard" not in _cats(ark)
    r = await svc.propose_restore(SUB, done["result"]["snapshot_id"])
    assert "Category “Maybeboard” is kept on the deck again, as it was in the snapshot." in r["diff"], r
    back = await svc.apply(SUB, r["proposal_id"], via="browser")
    assert back["state"] == "applied" and back["result"]["verified"] is True, back
    made = _cats(ark)["Maybeboard"]
    assert isinstance(made["id"], int)
    assert made["includedInDeck"] is False and made["includedInPrice"] is False


async def test_the_assistant_creates_deletes_and_deletes_unused_with_the_same_tool(stack: Stack) -> None:
    from .test_approval_modes import _set_mode

    h, ark = stack.h, stack.ark
    token = await _ready(stack, own=False)
    await _set_mode(h, "auto")
    ark.decks[42]["categories"].append({"name": "Spare", "isPremier": False, "includedInDeck": True})
    p = structured(
        await call(
            h,
            token,
            "propose_deck_categories",
            {
                "deck_id": "42",
                "changes": [
                    {"action": "create", "category": "Removal"},
                    {"action": "delete", "category": "Ramp", "move_cards_to": "Removal"},
                ],
            },
        )
    )
    assert p["ok"] and p["kind"] == "categories" and p["assistant_may_apply"] is True, p
    out = structured(await call(h, token, "apply_proposal", {"proposal_id": p["proposal_id"]}))
    assert out["ok"] and out["state"] == "applied", out
    assert [c["name"] for c in ark.category_creates] == ["Removal"]
    assert "Ramp" not in {c["name"] for c in ark.decks[42]["categories"]}
    p = structured(await call(h, token, "propose_deck_categories", {"deck_id": "42", "delete_unused": True}))
    assert p["ok"] and p["assistant_may_apply"] is False, p
    assert "Delete category “Spare”" in p["diff"] and "Delete category “Maybeboard”" in p["diff"]
    assert p["warnings"] == [
        "“Maybeboard” is Archidekt's default board, deleted here because it is empty. Tell the user, "
        "or leave it out by naming the categories to delete instead."
    ], p
    p = structured(
        await call(
            h,
            token,
            "propose_deck_categories",
            {"deck_id": "42", "changes": [{"action": "delete", "category": "Removal"}]},
        )
    )
    assert p["ok"] is False and "only deletes an empty category" in p["message"], p


@pytest.mark.parametrize("target", ["Commander", "Legends"])
async def test_cards_moved_into_a_commander_category_wait_for_the_press(stack: Stack, target: str) -> None:
    await _ready(stack)
    stack.ark.decks[42]["categories"].append(
        {"name": "Legends", "isPremier": True, "includedInDeck": True, "includedInPrice": True}
    )
    p = await _svc(stack).propose_categories(
        SUB, "42", [{"action": "delete", "category": "Ramp", "move_cards_to": target}]
    )
    assert modes.category_wait(p["rows"]) == modes.CATEGORY_COMMANDER_REASON
    assert modes.auto_waits("categories", p["rows"]) == modes.CATEGORY_COMMANDER_REASON
    assert modes.hand_edit_confirm("categories", p["rows"]) == modes.CATEGORY_COMMANDER_CONFIRM


async def test_each_delete_reads_the_deck_again_just_before(stack: Stack) -> None:
    await _ready(stack)
    ark, svc = stack.ark, _svc(stack)
    for name in ("Old", "Spare"):
        ark.decks[42]["categories"].append({"name": name, "isPremier": False, "includedInDeck": True})
    p = await svc.propose_categories(SUB, "42", [], delete_unused=True)
    real = svc.client.delete_category
    sent: list[int] = []

    async def delete_then_someone_files(token, deck_id, cid):
        await real(token, deck_id, cid)
        sent.append(cid)
        if len(sent) == 1:
            ark.decks[42]["cards"][0]["categories"] = ["Spare"]

    svc.client.delete_category = delete_then_someone_files
    try:
        await svc.apply(SUB, p["proposal_id"], via="browser")
    except Exception:
        pass
    assert ark.category_deletes_with_cards == [], ark.category_deletes_with_cards
    assert "Spare" in _cats(ark) and "Old" not in _cats(ark), list(_cats(ark))
    assert len(sent) == len(p["rows"]) - 1, sent


async def test_a_restore_deletes_only_the_categories_its_review_listed(stack: Stack) -> None:
    await _ready(stack)
    ark, svc = stack.ark, _svc(stack)
    p = await svc.propose_categories(SUB, "42", [{"category": "Ramp", "rename_to": "Mana"}])
    done = await svc.apply(SUB, p["proposal_id"], via="browser")
    r = await svc.propose_restore(SUB, done["result"]["snapshot_id"])
    assert "Removal" not in r["diff"]
    ark.decks[42]["categories"].append(
        {"id": 79999, "name": "Removal", "isPremier": False, "includedInDeck": True, "includedInPrice": False}
    )
    await svc.apply(SUB, r["proposal_id"], via="browser")
    assert 79999 not in ark.category_deletes and "Removal" in _cats(ark)
    assert "Ramp" in _cats(ark) and "Mana" not in _cats(ark)


async def test_a_record_that_arrives_as_a_second_category_is_not_reported_verified(stack: Stack) -> None:
    await _ready(stack)
    ark, svc = stack.ark, _svc(stack)
    ark.category_no_record.add("Maybeboard")
    ark.category_create_duplicates = True
    p = await svc.propose_categories(SUB, "42", [{"category": "Maybeboard", "not_in_price": False}])
    with pytest.raises(DeckError) as err:
        await svc.apply(SUB, p["proposal_id"], via="browser")
    assert "“Maybeboard” (on the deck twice)" in str(err.value), err.value


async def test_the_shared_category_fixture_gives_one_maybeboard(stack: Stack) -> None:
    stack.ark.add_side_row(42, "Sol Ring")
    _give_categories(stack.ark)
    names = [c["name"] for c in stack.ark.decks[42]["categories"]]
    assert names.count("Maybeboard") == 1, names


async def test_a_new_category_from_a_template_takes_its_switches(stack: Stack) -> None:
    token = await _ready(stack)
    stack.ark.account.templates["alice"] = [
        {"id": 1, "name": "Lands", "includedInDeck": True, "includedInPrice": False, "isPremier": False},
    ]

    def propose(change: dict) -> dict:
        return {"deck_id": "42", "changes": [change]}

    p = structured(
        await call(
            stack.h, token, "propose_deck_categories", propose({"action": "create", "from_template": "lands"})
        )
    )
    assert p["ok"] is True, p
    assert p["diff"].startswith("New category “Lands”: Not in price on."), p["diff"]
    named = structured(
        await call(
            stack.h,
            token,
            "propose_deck_categories",
            propose({"action": "create", "from_template": "Lands", "category": "Basics"}),
        )
    )
    assert named["diff"].startswith("New category “Basics”: Not in price on."), named["diff"]
    for bad, says in (
        ({"action": "create", "from_template": "Nope"}, "category template"),
        ({"action": "delete", "category": "Ramp", "from_template": "Lands"}, "goes with action create"),
        ({"action": "create", "from_template": "Lands", "premier": True}, "leave out premier"),
    ):
        out = structured(await call(stack.h, token, "propose_deck_categories", propose(bad)))
        assert out["ok"] is False and says in out["message"], out
    assert stack.ark.category_creates == []


async def test_deleting_a_board_out_of_the_deck_says_its_cards_join_the_deck(stack: Stack) -> None:
    from mtg_gateway.decks import category_line

    await _ready(stack)
    ark, svc = stack.ark, _svc(stack)
    ark.add_side_row(42, "Sol Ring")
    p = await svc.propose_categories(
        SUB, "42", [{"action": "delete", "category": "Maybeboard", "no_category": True}]
    )
    assert p["diff"].startswith(
        "Delete category “Maybeboard”: its 1 card joins the deck without this category."
    )
    assert p["rows"][0]["joins_deck"] is True and p["rows"][0]["counts"] is True
    p = await svc.propose_categories(
        SUB, "42", [{"action": "delete", "category": "Maybeboard", "move_cards_to": "Ramp"}]
    )
    assert p["diff"].startswith(
        "Delete category “Maybeboard”: its 1 card moves to “Ramp” first and joins the deck."
    )
    ark.decks[42]["categories"].append({"name": "Sideboard", "isPremier": False, "includedInDeck": False})
    p = await svc.propose_categories(
        SUB, "42", [{"action": "delete", "category": "Maybeboard", "move_cards_to": "Sideboard"}]
    )
    assert p["diff"].startswith("Delete category “Maybeboard”: its 1 card moves to “Sideboard” first.")
    assert "joins_deck" not in p["rows"][0]
    p = await svc.propose_categories(
        SUB, "42", [{"action": "delete", "category": "Ramp", "no_category": True}]
    )
    assert p["diff"].startswith("Delete category “Ramp”: its 2 cards stay in the deck without this category.")
    row = {"name": "M", "delete": True, "cards": 2, "no_category": True, "joins_deck": True}
    assert category_line(row) == "Delete category “M”: its 2 cards join the deck without this category."
    assert category_line({"name": "M", "delete": True, "cards": 2, "move_to": "X", "joins_deck": True}) == (
        "Delete category “M”: its 2 cards move to “X” first and join the deck."
    )


async def test_delete_with_no_category_clears_the_cards_then_deletes(stack: Stack) -> None:
    await _ready(stack)
    ark, svc = stack.ark, _svc(stack)
    for row in ark.decks[42]["cards"]:
        if row["card"]["oracleCard"]["name"] == "Cultivate":
            row["categories"] = ["Ramp", "Lands"]
    p = await svc.propose_categories(
        SUB, "42", [{"action": "delete", "category": "Ramp", "no_category": True}]
    )
    assert p["diff"].startswith("Delete category “Ramp”: its 2 cards stay in the deck without this category")
    out = await svc.apply(SUB, p["proposal_id"], via="browser")
    assert out["state"] == "applied" and out["result"]["verified"] is True, out
    assert "Ramp" not in _cats(ark) and _filed(ark, "Ramp") == []
    rows = {r["card"]["oracleCard"]["name"]: r.get("categories") or [] for r in ark.decks[42]["cards"]}
    assert rows["Cultivate"] == ["Lands"] and rows["Coiling Oracle"] == []
    assert len(ark.patches) == 2 and len(ark.category_deletes) == 1 and ark.category_deletes_with_cards == []
    with pytest.raises(DeckError, match="no_category and move_cards_to together"):
        await svc.propose_categories(
            SUB,
            "42",
            [{"action": "delete", "category": "Maybeboard", "no_category": True, "move_cards_to": "Lands"}],
        )
