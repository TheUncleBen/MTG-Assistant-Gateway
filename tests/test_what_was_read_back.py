from __future__ import annotations

import ast
import re
import time
from pathlib import Path

import pytest

import mtg_gateway
from mtg_gateway import account_lists, deck_extras, profile_page
from mtg_gateway.decks import DeckError, DeckList, applied_text

from .conftest import Stack, stack_with
from .test_approval_modes import SHIPPED, _set_mode
from .test_companion import NAV, linked_browser
from .test_decks_and_proxy import call, linked_user, structured
from .test_folder_move_delete import SUB, _setup
from .test_history_page import seed_history

stack_options = stack_with(SHIPPED)

SRC = Path(mtg_gateway.__file__).parent
SURE = {
    ("actions.py", "apply"): "a comment edit, comment delete, deck delete or new folder fails when it reads "
    "back otherwise",
    ("social.py", "add_collaborator"): "fails when the member is not on the deck afterwards",
    ("social.py", "remove_collaborator"): "fails when the member is still on the deck afterwards",
    ("decks.py", "read_back_interrupted"): "set only after the deck was read back and compared",
}
SAID_SURE = 4


def _pages(rows: dict[int, list[dict]], *, last: int):
    calls: list[int] = []

    async def read(decks, sub, kind, *, page=1, search=""):
        calls.append(page)
        return {"items": rows.get(page, []), "more": page < last, "total": last * 100}

    return read, calls


async def _checked(monkeypatch, kind: str, op: dict, rows: dict[int, list[dict]], *, last: int) -> tuple:
    read, calls = _pages(rows, last=last)

    async def not_found(decks, sub, name):
        return []

    monkeypatch.setattr(account_lists, "read", read)
    monkeypatch.setattr(account_lists, "_found_on_archidekt", not_found)
    wrong = await account_lists._check(None, "member", kind, [op], {})
    said = account_lists.applied_text({"list": kind}, {"verified": not wrong, "mismatches": wrong})
    return wrong, said, calls


SET = {"op": "set", "oracle_id": 7, "name": "Sol Ring", "categories": ["Ramp"]}
EDIT = {"op": "edit", "id": 7, "name": "My Card", "fields": {"frontName": "My Card", "frontTypes": "Elf"}}
DELETE = {"op": "delete", "id": 7, "name": "My Card"}
ROW = {"oracle_id": 7, "categories": ["Ramp"]}
CARD = {"id": 7, "frontName": "My Card", "frontTypes": "Elf", "frontText": None}


@pytest.mark.parametrize(
    ("kind", "op"),
    [("default_categories", SET), ("custom_cards", EDIT), ("custom_cards", DELETE)],
    ids=["default categories", "custom card edit", "custom card delete"],
)
async def test_a_list_too_long_to_read_back_is_never_said_to_be_checked(monkeypatch, kind, op) -> None:
    wrong, said, calls = await _checked(monkeypatch, kind, op, {}, last=500)
    assert len(wrong) == 1 and "was not checked" in wrong[0] and "too long to read back" in wrong[0], wrong
    assert said.startswith("Sent to Archidekt, but the read-back didn't confirm"), said
    assert len(calls) == account_lists.CHECK_PAGES


@pytest.mark.parametrize("page", [1, 4])
async def test_a_card_on_any_page_of_the_list_is_found(monkeypatch, page: int) -> None:
    assert (await _checked(monkeypatch, "default_categories", SET, {page: [ROW]}, last=5))[0] == []
    assert (await _checked(monkeypatch, "custom_cards", EDIT, {page: [CARD]}, last=5))[0] == []
    still = await _checked(monkeypatch, "custom_cards", DELETE, {page: [CARD]}, last=5)
    assert still[0] == ["“My Card” is still there"]
    other = {**ROW, "categories": ["Draw"]}
    assert len((await _checked(monkeypatch, "default_categories", SET, {page: [other]}, last=5))[0]) == 1
    assert (await _checked(monkeypatch, "custom_cards", DELETE, {}, last=5))[0] == []


@pytest.mark.parametrize("cut", [False, True], ids=["whole list", "list cut short"])
async def test_a_folder_delete_finds_a_deck_that_stayed(stack: Stack, monkeypatch, cut: bool) -> None:
    await linked_user(stack)
    ids = _setup(stack)
    decks = stack.gw.decks
    deck = stack.ark.decks[201]
    delete = decks.client.delete_folders
    seen = decks.list_decks

    async def leaves_one(token, folders):
        out = await delete(token, folders)
        stack.ark.decks[201] = deck
        return out

    async def listed(sub, *a, **kw):
        rows = await seen(sub, *a, **kw)
        return DeckList([r for r in rows if str(r["id"]) != "201"], complete=False) if cut else rows

    monkeypatch.setattr(decks.client, "delete_folders", leaves_one)
    monkeypatch.setattr(decks, "list_decks", listed)
    with pytest.raises(DeckError) as said:
        await decks.delete_folder(
            SUB, ids["commander"], "Commander", {"decks": 3, "packages": 1, "folders": 2}
        )
    assert said.value.kind == "verify_mismatch" and "Precon deck" in str(said.value), said.value


async def test_a_folder_delete_with_a_list_cut_short_ends_well_when_all_is_gone(
    stack: Stack, monkeypatch
) -> None:
    await linked_user(stack)
    ids = _setup(stack)
    decks = stack.gw.decks
    seen = decks.list_decks

    async def listed(sub, *a, **kw):
        return DeckList(await seen(sub, *a, **kw), complete=False)

    monkeypatch.setattr(decks, "list_decks", listed)
    out = await decks.delete_folder(
        SUB, ids["commander"], "Commander", {"decks": 3, "packages": 1, "folders": 2}
    )
    assert out["counts"]["decks"] == 3


@pytest.mark.parametrize("action", ["profile", "contest_enter", "contest_withdraw", "purge_removed"])
def test_an_unconfirmed_action_never_reads_as_done(action: str) -> None:
    said = applied_text("action", {"action": action}, {"verified": False})
    assert said.startswith("Sent to Archidekt, but"), said


async def test_a_report_says_sent_and_never_checked(stack: Stack) -> None:
    from .test_account_actions import _browser_apply

    token = await linked_user(stack)
    await _set_mode(stack.h, "manual")
    p = structured(
        await call(
            stack.h,
            token,
            "propose_account_action",
            {"action": "report", "deck_id": "42", "report_kind": "deck", "message": "Please look"},
        )
    )
    assert p["ok"], p
    done = await _browser_apply(stack.h, p["proposal_id"])
    assert done["state"] == "applied" and done["result"].get("reported") is True, done
    assert "verified" not in done["result"], done["result"]


def test_an_unconfirmed_lock_or_picture_has_its_own_words() -> None:
    lock = deck_extras.notice_html("locked_unconfirmed", "Sol Ring")
    assert "didn't confirm" in lock.replace("&#x27;", "'") and "warn" in lock
    assert "read-back didn't confirm" in profile_page.PICTURE_UNCONFIRMED
    assert "picture_unconfirmed" in profile_page.CARD_NOTICES


def _said_sure(source: str, name: str) -> list[tuple[str, str]]:
    out = []

    def walk(node: ast.AST, fn: str) -> None:
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
            fn = node.name
        if isinstance(node, ast.Dict):
            for k, v in zip(node.keys, node.values, strict=True):
                if (
                    isinstance(k, ast.Constant)
                    and k.value == "verified"
                    and isinstance(v, ast.Constant)
                    and v.value is True
                ):
                    out.append((name, fn))
        for child in ast.iter_child_nodes(node):
            walk(child, fn)

    walk(ast.parse(source), "")
    return out


def test_only_actions_that_fail_otherwise_are_always_said_to_be_checked() -> None:
    found = [x for p in sorted(SRC.rglob("*.py")) for x in _said_sure(p.read_text("utf-8"), p.name)]
    assert set(found) == set(SURE), set(found) ^ set(SURE)
    assert found.count(("actions.py", "apply")) == SAID_SURE


def test_the_said_sure_check_finds_a_planted_one() -> None:
    planted = "async def send(self):\n    await self.write()\n    return {'sent': 1, 'verified': True}\n"
    assert _said_sure(planted, "planted.py") == [("planted.py", "send")]


@pytest.mark.parametrize("left", [0, 1])
@pytest.mark.parametrize("zone", ["side"])
async def test_a_card_whose_copies_all_go_is_not_said_to_stay(stack: Stack, zone: str, left: int) -> None:
    ark = stack.ark
    ark.add_side_row(42, "Sol Ring")
    ark.add_side_row(42, "Sol Ring")
    rows = [c for c in ark.decks[42]["cards"] if c["categories"] == ["Maybeboard"]]
    rows[1]["categories"] = ["Maybeboard", "Commander"]
    token = await linked_user(stack)
    await _set_mode(stack.h, "manual")
    ways = [{"action": "set_quantity", "card_name": "Sol Ring", "quantity": left, "zone": zone}]
    if left == 0:
        ways.append({"action": "remove", "card_name": "Sol Ring", "zone": zone})
    for change in ways:
        p = structured(
            await call(stack.h, token, "propose_deck_changes", {"deck_id": "42", "changes": [change]})
        )
        assert p["ok"], p
        said = "stays in the commander zone" in p["diff"]
        assert said is (left > 0) and "with 0 copies" not in p["diff"], (change, p["diff"])


POINTS = re.compile(r"[Ss]ee ([A-Z][^.()\"']*?) on the review page")


def _pointed_at(source: str) -> list[str]:
    texts = [
        n.value
        for n in ast.walk(ast.parse(source))
        if isinstance(n, ast.Constant) and isinstance(n.value, str)
    ]
    return [name for text in texts for name in POINTS.findall(text)]


async def test_a_message_names_a_part_that_the_review_page_shows(stack: Stack) -> None:
    named = [name for p in sorted(SRC.glob("*.py")) for name in _pointed_at(p.read_text("utf-8"))]
    assert len(named) == 4
    b = await linked_browser(stack)
    try:
        db = stack.h.app.state.gateway.db
        seed_history(db, db._one("SELECT sub FROM users", ())["sub"], now=int(time.time()))
        db.finish_proposal("p00", state="applied", result={"verified": False, "mismatches": ["Sol Ring"]})
        page = (await b.http.get("/proposals/p00?full=1", headers=NAV)).text.split("<main")[1]
    finally:
        await b.aclose()
    parts = re.findall(r"<(h[1-4]|summary)\b[^>]*>(.*?)</\1>(.*?)(?=<h[1-4]|</details>|$)", page, re.S)
    held = {re.sub(r"<[^>]+>", "", head).strip(): body for _, head, body in parts}
    for name in named:
        assert "mismatches" in held.get(name, "") and "Sol Ring" in held[name], (name, sorted(held))


def test_a_planted_name_is_read_from_a_message() -> None:
    assert _pointed_at('X = "Sent. See Result on the review page."') == ["Result"]
