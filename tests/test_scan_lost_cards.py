from __future__ import annotations

from typing import Any

import pytest

from mtg_gateway.scan.service import ScanError, parse_cards
from mtg_gateway.scan.tools import _picker_rows

from .conftest import Stack, StackOptions, stack_with
from .test_cards_browser import _calls, _open
from .test_consent_browser import _chromium_or_skip, _launch
from .test_decks_and_proxy import Browser, call, mcp_token
from .test_scan import api

stack_options = stack_with(StackOptions(settings={}, archidekt=None, scryfall=True))

SID = "scan_0123456789abcdef01"


def _item(name: str, copies: int = 1) -> dict[str, Any]:
    return {"quantity": copies, "name": name, "status": "exact", "card": {"name": name}}


async def test_a_scan_sent_again_under_its_own_id_is_stored_once(stack: Stack) -> None:
    b = Browser(stack.h)
    await b.login("/scan")
    sends: list[str] = []
    for copies, save in ((3, "a"), (3, "b"), (5, "c")):
        sent = {"id": SID, "items": [_item("Sol Ring", copies)], "save": save, "sends": list(sends)}
        r = await api(b, "POST", "/scan/api/sessions", sent)
        assert r.status_code == 201 and r.json()["id"] == SID, r.text
        sends.append(save)
    other = await api(b, "POST", "/scan/api/sessions", {"id": SID, "items": [_item("Sol Ring", 7)]})
    assert (other.status_code, other.json()["error"]) == (409, "changed")
    listed = (await b.http.get("/scan/api/sessions")).json()["sessions"]
    assert [(s["id"], s["card_count"]) for s in listed] == [(SID, 5)]


async def test_the_id_of_another_members_scan_is_never_taken_over(stack: Stack) -> None:
    h = stack.h
    alice = Browser(h)
    await alice.login("/scan")
    await api(alice, "POST", "/scan/api/sessions", {"id": SID, "items": [_item("Sol Ring", 3)]})
    h.idp.user = {**h.idp.user, "sub": "user-2", "preferred_username": "bob", "email": "bob@example.test"}
    bob = Browser(h)
    await bob.login("/scan")
    made = (await api(bob, "POST", "/scan/api/sessions", {"id": SID, "items": [_item("Island")]})).json()
    assert made["ok"] is True and made["id"] != SID
    assert [s["id"] for s in (await bob.http.get("/scan/api/sessions")).json()["sessions"]] == [made["id"]]
    assert (await alice.http.get(f"/scan/api/sessions/{SID}")).json()["card_count"] == 3


@pytest.mark.parametrize("bad", ["scan_1", "x" * 30, "scan_" + "a" * 41, "scan_../../../../etc", 7, None])
async def test_an_id_that_is_not_a_scan_id_is_replaced(stack: Stack, bad: Any) -> None:
    b = Browser(stack.h)
    await b.login("/scan")
    made = (await api(b, "POST", "/scan/api/sessions", {"id": bad, "items": [_item("Island")]})).json()
    assert made["ok"] is True and made["id"] != bad and made["id"].startswith("scan_")


def _etched(stack: Stack) -> None:
    card = dict(stack.sf.by_print("msc", "172"))
    card.update(id="00000000-0000-4000-8000-0000000e7c4e", set="tst", collector_number="1")
    card["finishes"] = ["nonfoil", "etched"]
    stack.sf.extra_cards.append(card)


@pytest.mark.parametrize("given", ["text", "cards"])
async def test_etched_reaches_the_changes_of_a_saved_scan(stack: Stack, given: str) -> None:
    _etched(stack)
    token = await mcp_token(stack.h)
    row = {"name": "Cultivate", "set": "tst", "collector_number": "1", "quantity": 4, "finish": "etched"}
    what = {"text": "4 Cultivate (tst) 1 *E*"} if given == "text" else {"cards": [row]}
    for tool, args in (("resolve_cards", what), ("save_scan_session", {"name": "Etched", **what})):
        out = (await call(stack.h, token, tool, args))["structuredContent"]
        assert [(c["name"], c["quantity"], c.get("finish")) for c in out["changes"]] == [
            ("Cultivate", 4, "etched")
        ], (tool, out["changes"])
        assert "4 Cultivate (tst) 1 *E*" in out["decklist_text"].splitlines()


async def test_a_set_the_card_is_not_in_is_flagged(stack: Stack) -> None:
    token = await mcp_token(stack.h)
    out = (await call(stack.h, token, "resolve_cards", {"text": "1 Sol Ring (xyz)"}))["structuredContent"]
    assert out["cards"][0]["printing_not_found"] is True and out["needs_review"] == [0]


def test_a_given_finish_is_read_and_a_wrong_one_refused() -> None:
    read = [parse_cards([{"name": "Opt", "finish": f}])[0] for f in ("etched", "foil", "nonfoil", None)]
    assert [(c.etched, c.foil) for c in read] == [(True, None), (False, True), (False, False), (False, None)]
    with pytest.raises(ScanError, match="finish must be"):
        parse_cards([{"name": "Opt", "finish": "shiny"}])


def test_the_card_in_the_chat_says_etched_and_passes_it_on() -> None:
    from playwright.sync_api import sync_playwright

    card = {"name": "Cultivate", "set": "tst", "collector_number": "1", "finishes": ["nonfoil", "etched"]}
    row = {"input": {"name": "Cultivate"}, "quantity": 4, "status": "printing", "card": card}
    rows = _picker_rows([{**row, "foil": None, "finish": "etched"}, {**row, "foil": True}, row])
    exe = _chromium_or_skip()
    with sync_playwright() as p:
        browser = _launch(p, exe)
        page = browser.new_page()
        result = {"structuredContent": {"ok": True}, "_meta": {"mtg/card": {"rows": rows}}}
        frame = _open(page, "picker-card", result)
        shown = frame.locator("#rows .sub").all_inner_texts()
        assert ["etched" in s for s in shown] == [True, False, False] and "foil" in shown[1]
        frame.locator("#use").click()
        frame.locator("#status.ok").wait_for()
        told = _calls(page, "ui/update-model-context")[-1]["params"]["content"][0]["text"]
        browser.close()
    lines = [line for line in told.splitlines() if line.startswith("4 ")]
    assert [line.rsplit(" ", 1)[1] for line in lines] == ["etched", "foil", lines[2].rsplit(" ", 1)[1]]
    assert "foil" not in lines[2] and "etched" not in lines[2]


async def test_a_save_or_delete_from_an_older_list_does_not_replace_a_newer_one(stack: Stack) -> None:
    b = Browser(stack.h)
    await b.login("/scan")
    old = (await api(b, "POST", "/scan/api/sessions", {"id": SID, "items": [_item("Sol Ring", 3)]})).json()
    path = f"/scan/api/sessions/{SID}"
    new = {"rev": old["rev"], "items": [_item("Sol Ring", 8)]}
    for _ in range(2):
        assert (await api(b, "PUT", path, new)).status_code == 200
    late = await api(b, "PUT", path, {"rev": old["rev"], "items": [_item("Sol Ring", 4)]})
    gone = await api(b, "DELETE", path, {"rev": old["rev"]})
    assert [(r.status_code, r.json()["error"]) for r in (late, gone)] == [(409, "changed")] * 2
    assert (await api(b, "PUT", path, {"name": "Box"})).status_code == 200
    now = (await b.http.get(path)).json()
    assert (now["name"], now["card_count"]) == ("Box", 8)
    assert (await api(b, "DELETE", path, {"rev": now["rev"]})).status_code == 200


async def test_a_printing_that_is_only_foil_is_saved_as_foil(stack: Stack) -> None:
    card = dict(stack.sf.by_print("msc", "172"))
    card.update(id="00000000-0000-4000-8000-0000000f011a", set="tsf", collector_number="1")
    card["finishes"] = ["foil"]
    stack.sf.extra_cards.append(card)
    token = await mcp_token(stack.h)
    args = {"name": "Foil", "text": "1 Cultivate (tsf) 1"}
    out = (await call(stack.h, token, "save_scan_session", args))["structuredContent"]
    assert [c.get("finish") for c in out["changes"]] == ["foil"], out["changes"]


@pytest.mark.parametrize("line", ["0 Sol Ring", "000x Sol Ring (c21) 263", "-3 Sol Ring", "1.5 Sol Ring"])
async def test_copies_that_are_no_count_are_refused_everywhere(stack: Stack, line: str) -> None:
    said = f"Copies must be a whole number from 1 to 999: “{line}”."
    b = Browser(stack.h)
    await b.login("/scan")
    page = await api(b, "POST", "/scan/api/resolve", {"cards": ["2 Island", line]})
    assert page.status_code == 400 and page.json()["message"] == said
    token = await mcp_token(stack.h)
    for tool, args in (
        ("resolve_cards", {"text": f"2 Island\n{line}"}),
        ("resolve_cards", {"cards": [line]}),
        ("save_scan_session", {"name": "Box", "text": f"2 Island\n{line}"}),
    ):
        out = (await call(stack.h, token, tool, args))["structuredContent"]
        assert out["ok"] is False and said in out["message"], out
    assert (await b.http.get("/scan/api/sessions")).json()["sessions"] == []
