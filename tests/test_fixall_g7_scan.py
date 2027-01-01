from __future__ import annotations

from typing import Any

import pytest

from mtg_gateway.scan import service as scans
from mtg_gateway.scan.scryfall import slim, summarize
from mtg_gateway.scan.service import ScanError, parse_cards, parse_text

from .conftest import Stack, StackOptions, stack_with
from .test_decks_and_proxy import Browser, call, mcp_token
from .test_scan import api

stack_options = stack_with(StackOptions(settings={}, archidekt=None, scryfall=True))

SID = "scan_0123456789abcdef01"
OTHER = "scan_0123456789abcdef02"
EXPORT = ["Commander", "1 Aesi, Tyrant of Gyre Strait", "", "// Lands", "Deck", "2 Sol Ring", "Total: 2"]


def _item(name: str, copies: int = 1, **more: Any) -> dict[str, Any]:
    return {"quantity": copies, "name": name, "status": "exact", "card": {"name": name}, **more}


async def _signed_in(stack: Stack) -> Browser:
    b = Browser(stack.h)
    await b.login("/scan")
    return b


async def test_an_export_with_headings_is_looked_up_and_its_headings_are_named(stack: Stack) -> None:
    b = await _signed_in(stack)
    lines = [line for line in EXPORT if line]
    r = await api(b, "POST", "/scan/api/resolve", {"cards": lines})
    assert r.status_code == 200, r.text
    out = r.json()
    assert [(c["card"]["name"], c["quantity"]) for c in out["cards"]] == [
        ("Aesi, Tyrant of Gyre Strait", 1),
        ("Sol Ring", 2),
    ]
    assert [lines[i] for i in out["skipped"]] == ["Commander", "// Lands", "Deck", "Total: 2"]


async def test_only_headings_are_no_error_and_no_card(stack: Stack) -> None:
    b = await _signed_in(stack)
    r = await api(b, "POST", "/scan/api/resolve", {"cards": ["Commander", "Sideboard"]})
    assert r.status_code == 200, r.text
    assert (r.json()["cards"], r.json()["skipped"]) == ([], [0, 1])


async def test_the_assistant_can_read_the_same_export(stack: Stack) -> None:
    token = await mcp_token(stack.h)
    out = (await call(stack.h, token, "resolve_cards", {"cards": [x for x in EXPORT if x]}))[
        "structuredContent"
    ]
    assert out["ok"] is True, out
    assert [c.quantity for c in parse_text("\n".join(EXPORT))] == [1, 2]


@pytest.mark.parametrize("line", ["Deck of Many Things", "1 Commander's Sphere", "Total Eclipse"])
def test_a_card_whose_name_starts_like_a_heading_stays_a_card(line: str) -> None:
    skipped: list[int] = []
    assert len(parse_cards([line], skipped)) == 1
    assert skipped == []


async def test_the_prices_of_a_saved_scan_can_be_read_again(
    stack: Stack, monkeypatch: pytest.MonkeyPatch
) -> None:
    b = await _signed_in(stack)
    ring = next(c for c in stack.sf.cards if (c["name"], c["set"]) == ("Sol Ring", "c21"))
    monkeypatch.setitem(ring, "prices", {"usd": "1.50", "usd_foil": "2.50", "usd_etched": None})
    looked = (await api(b, "POST", "/scan/api/resolve", {"cards": ["Sol Ring (C21) 263"]})).json()
    card = looked["cards"][0]["card"]
    asked = {"cards": [{"id": card["scryfall_id"], "oracle_id": card["oracle_id"]}, {"id": "../x"}, 7]}
    r = await api(b, "POST", "/scan/api/prices", asked)
    assert r.status_code == 200, r.text
    assert card["prices"]["usd"] == "1.50" and r.json()["prices"] == {card["scryfall_id"]: card["prices"]}


async def test_the_prices_come_from_the_sites_own_copy_when_scryfall_is_away(
    stack: Stack, monkeypatch: pytest.MonkeyPatch
) -> None:
    b = await _signed_in(stack)
    service = stack.h.app.state.gateway.scan
    row = {"id": "aa-1", "prices": {"usd": "1.25", "usd_foil": None, "usd_etched": "9.00"}}

    class Copy:
        def printings_of_now(self, ids: list[str]) -> dict[str, list[dict[str, Any]]]:
            return {ids[0]: [row, {"id": "aa-2", "prices": {"usd": "3"}}]}

    async def away(*_a: Any, **_k: Any) -> None:
        raise scans.ScryfallError("unavailable", "Scryfall is away.")

    monkeypatch.setattr(service.scryfall, "collection", away)
    monkeypatch.setattr(service, "copy", Copy())
    r = await api(b, "POST", "/scan/api/prices", {"cards": [{"id": "aa-1", "oracle_id": "oo"}]})
    got = r.json()["prices"]["aa-1"]
    assert (got["usd"], got["usd_etched"]) == ("1.25", "9.00")
    monkeypatch.setattr(service, "copy", None)
    r = await api(b, "POST", "/scan/api/prices", {"cards": [{"id": "aa-3", "oracle_id": "oo"}]})
    assert r.status_code >= 400 and r.json()["ok"] is False


async def test_prices_need_a_sign_in(stack: Stack) -> None:
    b = Browser(stack.h)
    r = await b.http.post("/scan/api/prices", json={"cards": []}, headers={"X-CSRF-Token": "x"})
    assert r.status_code == 401


async def test_too_many_cards_are_refused_in_a_whole_sentence(stack: Stack) -> None:
    b = await _signed_in(stack)
    r = await api(b, "POST", "/scan/api/resolve", {"cards": ["Sol Ring"] * 251})
    assert r.json()["message"] == (
        "This list has 251 cards, and at most 250 can be looked up at a time. Send it in smaller parts."
    )
    token = await mcp_token(stack.h)
    out = (await call(stack.h, token, "resolve_cards", {"cards": ["Sol Ring"] * 251}))["structuredContent"]
    assert "per call" not in out["message"] and "at most 250 can be looked up" in out["message"]
    r = await api(b, "POST", "/scan/api/sessions", {"items": [_item("Sol Ring")] * 501})
    assert r.json()["message"] == (
        "A scan holds at most 500 rows, and this one has 501. Save them as two scans."
    )


def test_a_line_that_is_no_card_is_named_by_its_place_and_words() -> None:
    with pytest.raises(ScanError, match=r"^Line 2 is too long to be a card: “x{40}…”\. A line has at most"):
        parse_cards(["Sol Ring", "x" * 5000])


async def test_what_a_saved_scan_says_about_its_printing_and_its_binder_copies_is_kept(stack: Stack) -> None:
    b = await _signed_in(stack)
    mark = {"of": "id-1|nonfoil", "n": 2}
    kept = [_item("Sol Ring", 3, printing_not_found=True, in_binder=mark), _item("Island", 1)]
    odd = [_item("Opt", in_binder=m) for m in (7, {"of": 1, "n": 1}, {"of": "x", "n": 0}, {"of": "x"})]
    made = (await api(b, "POST", "/scan/api/sessions", {"items": [*kept, *odd]})).json()
    items = (await b.http.get(f"/scan/api/sessions/{made['id']}")).json()["items"]
    assert (items[0]["printing_not_found"], items[0]["in_binder"]) == (True, mark)
    assert not any("printing_not_found" in it or "in_binder" in it for it in items[1:])


async def test_one_members_saves_never_push_out_what_another_saved(
    stack: Stack, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(scans, "MAX_NOTED_SAVES", 3)
    service = stack.h.app.state.gateway.scan
    for sub in ("anna", "bert"):
        stack.h.db.upsert_user(sub, email=None, name=None, preferred_username=sub, groups=[])
    made = service.new_session("anna", "Box", [_item("Sol Ring", 1)], source="browser", sid=SID, save="a0")
    service.update_session(
        "anna", SID, items=[_item("Sol Ring", 2)], rev=made["rev"], save="a1", sends=["a0"]
    )
    service.new_session("bert", "Pile", [_item("Island", 1)], source="browser", sid=OTHER, save="b0")
    sends = ["b0"]
    for n in range(2, 8):
        service.new_session(
            "bert", "Pile", [_item("Island", n)], source="browser", sid=OTHER, save=f"b{n}", sends=list(sends)
        )
        sends.append(f"b{n}")
    again = service.update_session(
        "anna", SID, items=[_item("Sol Ring", 5)], rev=made["rev"], save="a2", sends=["a0", "a1"]
    )
    assert again["card_count"] == 5


def test_the_first_card_is_card_1() -> None:
    with pytest.raises(ScanError, match="^Card 1: give a name"):
        parse_cards([{"quantity": 1}])


def test_a_card_whose_faces_alone_have_a_type_shows_it() -> None:
    faces = [{"name": "Opt", "type_line": "Instant"}, {"name": "Opt", "type_line": "Instant"}]
    card = {"name": "Opt // Opt", "id": "x", "card_faces": faces}
    assert summarize(card)["type_line"] == "Instant"
    assert summarize(slim(card))["type_line"] == "Instant"
    assert summarize({**card, "type_line": "Instant // Instant"})["type_line"] == "Instant // Instant"
