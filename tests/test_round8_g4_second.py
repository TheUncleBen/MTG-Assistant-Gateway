from __future__ import annotations

import os
import threading
import time
from pathlib import Path
from typing import Any

import pytest

from mtg_gateway import backup, modes, recheck
from mtg_gateway.approve import rows_summary
from mtg_gateway.db import Database
from mtg_gateway.decks import backup_shared_note
from mtg_gateway.export_formats import pdf_lines
from mtg_gateway.oidc import IdPTokens

from .conftest import COLLECTION, Stack, stack_with
from .test_deck_custom_cards import _seed
from .test_decks_and_proxy import call, linked_user, structured
from .test_round8_g4_rows import apply, own_rows, propose, second_row

stack_options = stack_with(COLLECTION)
STAMP = "mtg-gateway-20270101T040000Z"
DAY = 86400


@pytest.mark.parametrize("zone", [None, "side"])
@pytest.mark.parametrize(
    "change",
    [
        {"action": "set_label", "label": "New", "color": "#00ff00"},
        {"action": "set_category", "category": "Draw"},
        {"action": "set_finish", "finish": "foil"},
        {"action": "set_quantity", "quantity": 3},
        {"action": "set_mana_value", "mana_value": 4},
        {"action": "remove"},
    ],
    ids=lambda ch: ch["action"],
)
async def test_a_change_of_a_maybeboard_row_is_not_called_unchanged(
    stack: Stack, change: dict[str, Any], zone: str | None
) -> None:
    token = await linked_user(stack)
    stack.ark.decks[42]["categories"].append(
        {
            "id": 991,
            "name": "Maybeboard",
            "isPremier": False,
            "includedInDeck": False,
            "includedInPrice": False,
        }
    )
    ids = second_row(stack, categories=["Maybeboard"])
    asked = {"name": "Sol Ring", "relation_id": ids[1], **change, **({"zone": zone} if zone else {})}
    made = await propose(stack, token, [asked, {"action": "add", "name": "Opt"}])
    assert not made.get("unchanged"), made["unchanged"]
    assert "changes nothing" not in str(made)


def tags(stack: Stack) -> list[str]:
    deck = stack.ark.decks[42]
    held = [*deck["cards"], *(deck.get("customCards") or [])]
    return sorted({c["label"] for c in held if "buy" in str(c.get("label")).casefold()})


TAGS = {
    "no color typed": ("Buy,#ff0000", {"label": "buy"}, None, ["Buy,#ff0000"]),
    "the same color typed": ("Buy,#ff0000", {"label": "buy", "color": "#ff0000"}, None, ["Buy,#ff0000"]),
    "another color typed": (
        "Buy,#ff0000",
        {"label": "buy", "color": "#00ff00"},
        None,
        ["Buy,#00ff00", "Buy,#ff0000"],
    ),
    "the color in the label": ("Buy,#ff0000", {"label": "buy,#ff0000"}, None, ["Buy,#ff0000"]),
    "the deck's tag has no color": ("Buy", {"label": "buy"}, None, ["Buy", "Buy,#656565"]),
    "the account spells it otherwise": ("Buy,#ff0000", {"label": "buy"}, "buy", ["Buy,#ff0000"]),
}


@pytest.mark.parametrize("how", ["set_label", "add"])
@pytest.mark.parametrize("what", TAGS)
async def test_a_tag_keeps_the_spelling_of_the_deck(stack: Stack, what: str, how: str) -> None:
    token = await linked_user(stack)
    held, more, account, wanted = TAGS[what]
    own_rows(stack)[0]["label"] = held
    if account:
        stack.ark.account.tags["alice"] = [{"id": 1, "name": account, "color": "#0000ff"}]
    name = "Opt" if how == "add" else "Forest"
    made = await propose(stack, token, [{"action": how, "name": name, **more}])
    await apply(stack, made["proposal_id"])
    assert tags(stack) == wanted


async def test_the_only_card_with_a_tag_can_get_another_spelling(stack: Stack) -> None:
    token = await linked_user(stack)
    own_rows(stack)[0]["label"] = "Buy,#ff0000"
    made = await propose(stack, token, [{"action": "set_label", "name": "Sol Ring", "label": "BUY"}])
    await apply(stack, made["proposal_id"])
    assert tags(stack) == ["BUY,#ff0000"]


async def test_a_wrong_color_in_a_label_is_still_refused(stack: Stack) -> None:
    token = await linked_user(stack)
    own_rows(stack)[0]["label"] = "Buy,#ff0000"
    made = await propose(stack, token, [{"action": "set_label", "name": "Forest", "label": "Buy,blue"}])
    assert "color must be a color like" in str(made)


async def test_a_custom_card_gets_the_tag_of_the_deck(stack: Stack) -> None:
    token = await linked_user(stack)
    _seed(stack.ark)
    own_rows(stack)[0]["label"] = "Buy,#ff0000"
    changes = [{"action": "add", "custom_card_id": 41, "label": "buy"}]
    made = structured(
        await call(stack.h, token, "propose_custom_card_changes", {"deck_id": "42", "changes": changes})
    )
    await apply(stack, made["proposal_id"])
    assert tags(stack) == ["Buy,#ff0000"]
    assert any(c.get("label") == "Buy,#ff0000" for c in stack.ark.decks[42]["customCards"])


@pytest.mark.parametrize("what", ["premier", "note"])
async def test_a_changed_deck_is_not_called_an_updated_gateway(stack: Stack, what: str) -> None:
    token = await linked_user(stack)
    sub, decks = stack.h.idp.user["sub"], stack.gw.decks
    row = own_rows(stack)[0]
    row["categories"] = ["Draw"]
    draw = {"id": 992, "name": "Draw", "isPremier": False, "includedInDeck": True, "includedInPrice": True}
    stack.ark.decks[42]["categories"].append(draw)
    made = await propose(
        stack, token, [{"action": "remove", "name": "Sol Ring"}, {"action": "add", "name": "Opt"}]
    )
    if what == "note":
        row["notes"] = "my note"
    else:
        draw["isPremier"] = True
    deck = await decks.get_own_deck(sub, "42")
    status, reason = recheck.check(decks, sub, stack.h.db.get_proposal(made["proposal_id"], sub), deck)
    said = recheck.reason_text(reason)
    assert status == "needs_look"
    assert said.startswith("The deck or the gateway changed since this was made.")
    assert ".." not in said


async def test_a_sign_in_renewed_after_the_delete_is_not_kept(stack: Stack) -> None:
    await linked_user(stack)
    sub, db, members = stack.h.idp.user["sub"], stack.h.db, stack.gw.membership

    class Late:
        async def refresh(self, _refresh: str) -> IdPTokens:
            db.delete_member_data(sub)
            return IdPTokens(access_token="A", refresh_token="R", access_expires_at=int(time.time()) + 300)

    real, members.oidc = members.oidc, Late()
    try:
        await members._renew("ai:x", sub, "old")
    finally:
        members.oidc = real
    assert db.get_idp_grant("ai:x") is None


async def test_a_call_that_ends_after_the_delete_is_not_counted(stack: Stack) -> None:
    token = await linked_user(stack)
    sub, db = stack.h.idp.user["sub"], stack.h.db
    usual = stack.ark.transport.handler

    def late(request: Any) -> Any:
        answer = usual(request)
        if "/decks/42" in request.url.path and db.get_user(sub):
            db.delete_member_data(sub)
            stack.gw.decks.forget_member(sub)
        return answer

    stack.ark.transport.handler = late
    await call(
        stack.h,
        token,
        "propose_deck_changes",
        {"deck_id": "42", "changes": [{"action": "add", "name": "Opt"}]},
    )
    assert db.get_user(sub) is None
    assert db._conn.execute("SELECT COUNT(*) FROM metrics WHERE sub = ?", (sub,)).fetchone()[0] == 0


def old(path: Path, days: int) -> None:
    os.utime(path, (time.time() - days * DAY,) * 2)


def test_two_copies_at_once_leave_a_whole_one(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    source = tmp_path / f"{STAMP}.sqlite"
    source.write_bytes(b"x" * 100000)
    second = tmp_path / "second"
    real = backup.shutil.copyfileobj
    first_in, other_in, first_done = threading.Event(), threading.Event(), threading.Event()

    def slow(data: Any, out: Any) -> None:
        if threading.current_thread().name == "first":
            first_in.set()
            other_in.wait(5)
        else:
            other_in.set()
            first_done.wait(5)
        real(data, out)

    monkeypatch.setattr(backup.shutil, "copyfileobj", slow)
    failed: list[BaseException] = []

    def run() -> None:
        try:
            backup.copy_backup(source, second, 14)
        except OSError as exc:
            failed.append(exc)

    one, two = (threading.Thread(target=run, name=name) for name in ("first", "other"))
    one.start()
    assert first_in.wait(5)
    two.start()
    one.join(10)
    first_done.set()
    two.join(10)
    assert failed == []
    assert [f.name for f in second.iterdir()] == [source.name]
    assert (second / source.name).read_bytes() == source.read_bytes()


def test_a_full_second_place_gets_free_and_keeps_its_newest_copy(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    source = tmp_path / f"{STAMP}.sqlite"
    source.write_bytes(b"x")
    second = tmp_path / "second"
    second.mkdir()
    for name, days in (
        ("mtg-gateway-20261001T040000Z.sqlite", 90),
        ("mtg-gateway-20261101T040000Z.sqlite", 60),
        ("mtg-gateway-20261101T040000Z.tmp", 60),
        ("mtg-gateway-20261101T040000Z.0a1b2c3d.tmp", 60),
        ("mtg-gateway-notes.tmp", 60),
    ):
        (second / name).write_bytes(b"1")
        old(second / name, days)

    def full(*_: Any) -> None:
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(backup.shutil, "copyfileobj", full)
    with pytest.raises(OSError):
        backup.copy_backup(source, second, 14)
    assert sorted(f.name for f in second.iterdir()) == [
        "mtg-gateway-20261101T040000Z.sqlite",
        "mtg-gateway-notes.tmp",
    ]


async def test_one_card_is_one_card(stack: Stack) -> None:
    await linked_user(stack)
    own_rows(stack)[:] = own_rows(stack)[:1]
    deck = stack.ark.decks[42]
    deck["cards"] = deck["cards"][:1]
    deck["cards"][0]["quantity"] = 1
    read = await stack.gw.decks.get_own_deck(stack.h.idp.user["sub"], "42")
    assert "1 card ·" in pdf_lines(read)[1][1]


def test_the_time_of_a_shared_backup_is_short() -> None:
    made = int(time.time())
    assert time.strftime("%Y-%m-%d", time.gmtime(made)) not in backup_shared_note(made, recent=True)


def test_a_card_that_moves_into_the_deck_counts_as_added() -> None:
    assert rows_summary([{"kind": "category", "name": "Opt", "enters": 2}])["groups"] == {"add": 1}


def test_the_title_of_a_delete_names_the_category_alone() -> None:
    assert modes.category_words("delete_title", name="Ramp") == "Delete “Ramp”?"


def test_a_snapshot_is_not_kept_for_a_deleted_member(tmp_path: Path) -> None:
    db = Database(tmp_path / "t.sqlite")
    assert not db.save_snapshot(
        "s", owner_sub="gone", deck_id="42", proposal_id=None, fingerprint="", deck={}, only_member=True
    )
