from __future__ import annotations

import re
from typing import Any

import httpx
import pytest

from mtg_gateway import report_page as rp

from .conftest import Stack, StackOptions, stack_with
from .test_approval_modes import SHIPPED
from .test_kept_pages import NAV, SUB, _linked, _save, _set
from .test_report_solo_forge import FORGE_SOLO
from .test_report_view import report
from .test_watchlist import Clock

stack_options = stack_with(
    StackOptions(settings={**SHIPPED.settings, "watchlists_enabled": True}, scryfall=True)
)


async def _main(stack: Stack, path: str) -> str:
    b = await _linked(stack)
    try:
        r = await b.http.get(path, headers=NAV)
        assert r.status_code == 200, r.text
        return r.text.split("<main")[1]
    finally:
        await b.aclose()


def _watch_row(stack: Stack, wid: str, name: str, set_code: str = "") -> None:
    _set(
        stack,
        "INSERT INTO watch_cards (id, sub, name, set_code, collector_number, created_at) "
        "VALUES (?,?,?,?,?,0)",
        wid,
        SUB,
        name,
        set_code,
        "21" if set_code else "",
    )


def _watches(stack: Stack) -> list[dict[str, Any]]:
    return [dict(r) for r in stack.h.db._conn.execute("SELECT * FROM watch_cards").fetchall()]


async def _post(stack: Stack, **data: str) -> httpx.Response:
    b = await _linked(stack)
    try:
        return await b.http.post("/watchlist", data={"csrf": await b.csrf("/watchlist"), **data})
    finally:
        await b.aclose()


async def test_a_card_asked_for_by_its_front_face_name_is_matched_to_the_card_found(
    stack: Stack, monkeypatch: pytest.MonkeyPatch
) -> None:
    Clock(monkeypatch)
    await (await _linked(stack)).aclose()
    _watch_row(stack, "w1", "Fire")
    await stack.gw.prices.run_daily()
    (row,) = _watches(stack)
    found = next(c for c in stack.sf.cards if c["name"] == "Fire // Ice")
    assert row["scryfall_id"] == found["id"], row


async def test_a_new_smallest_move_shows_on_rows_already_worked_out(
    stack: Stack, monkeypatch: pytest.MonkeyPatch
) -> None:
    Clock(monkeypatch)
    r = await _post(stack, action="add_card", name="Sol Ring", set_code="FRC", collector_number="21")
    assert r.status_code == 303, r.text
    _set(stack, "UPDATE watch_cards SET uses_defaults = 0")
    assert stack.gw.prices.card_summaries(SUB)[0]["floor"] == 0.5
    r = await _post(stack, action="defaults", alert_floor="2")
    assert r.status_code == 303, r.text
    assert stack.gw.prices.card_summaries(SUB)[0]["floor"] == 2


async def test_the_same_printing_stored_in_other_letter_case_is_the_same_watch(
    stack: Stack, monkeypatch: pytest.MonkeyPatch
) -> None:
    Clock(monkeypatch)
    await (await _linked(stack)).aclose()
    _watch_row(stack, "w1", "Sol Ring", "FRC")
    r = await _post(stack, action="add_card", name="Sol Ring", set_code="frc", collector_number="21")
    assert r.status_code == 303, r.text
    assert [w["id"] for w in _watches(stack)] == ["w1"]


async def test_the_daily_check_leaves_the_watchlist_rows_worked_out_for_the_first_view(
    stack: Stack, monkeypatch: pytest.MonkeyPatch
) -> None:
    clock = Clock(monkeypatch)
    r = await _post(stack, action="add_card", name="Sol Ring", set_code="FRC", collector_number="21")
    assert r.status_code == 303, r.text
    clock.next_day()
    await stack.gw.prices.run_daily()
    ran: list[str] = []
    stack.h.db._conn.set_trace_callback(ran.append)
    try:
        stack.gw.prices.card_summaries(SUB)
        first = len(ran)
        stack.gw.prices.card_summaries(SUB)
        second = len(ran) - first
    finally:
        stack.h.db._conn.set_trace_callback(None)
    assert first == second, (first, second)


async def test_only_the_members_own_deck_is_noted_for_pricing_never_someone_elses(
    stack: Stack, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(stack.ark, "private", set())
    b = await _linked(stack)
    try:
        for deck in ("42", "43"):
            r = await b.http.get(f"/decks/{deck}", headers=NAV)
            assert r.status_code == 200, r.text
    finally:
        await b.aclose()
    held = stack.h.db._conn.execute("SELECT deck_id FROM owned_decks").fetchall()
    assert [h[0] for h in held] == ["42"]


async def test_a_watched_deck_never_read_is_read_before_one_read_yesterday(
    stack: Stack, monkeypatch: pytest.MonkeyPatch
) -> None:
    clock = Clock(monkeypatch)
    await (await _linked(stack)).aclose()
    for deck, read_at in (("42", int(clock.t) - 86400), ("45", None)):
        _set(
            stack,
            "INSERT INTO watch_decks (sub, deck_id, deck_name, cards_json, created_at, refreshed_at) "
            "VALUES (?, ?, 'x', '[]', 0, ?)",
            SUB,
            deck,
            read_at,
        )
    asked: list[str] = []

    async def get_any_deck(sub: str, deck_id: str) -> None:
        asked.append(deck_id)
        raise RuntimeError("not read in this test")

    monkeypatch.setattr(stack.gw.prices.decks, "get_any_deck", get_any_deck)
    await stack.gw.prices.run_daily()
    assert asked == ["45", "42"]


async def test_a_watch_by_name_is_priced_from_its_printings_and_never_asked_for_as_one_card(
    stack: Stack, monkeypatch: pytest.MonkeyPatch
) -> None:
    clock = Clock(monkeypatch)
    r = await _post(stack, action="add_card", name="Sol Ring")
    assert r.status_code == 303, r.text
    clock.next_day()
    batches, requests = len(stack.sf.collection_bodies), len(stack.sf.requests)
    await stack.gw.prices.run_daily()
    assert len(stack.sf.requests) > requests
    assert stack.sf.collection_bodies[batches:] == []


async def test_a_bulk_form_that_sends_a_card_name_selects_nothing_and_says_so(
    stack: Stack, monkeypatch: pytest.MonkeyPatch
) -> None:
    Clock(monkeypatch)
    r = await _post(stack, action="add_card", name="Sol Ring", set_code="FRC", collector_number="21")
    assert r.status_code == 303, r.text
    r = await _post(stack, action="bulk", do="remove", watch_id="Sol Ring")
    assert r.status_code == 400 and "Select at least one card first." in r.text, r.status_code
    assert [w["name"] for w in _watches(stack)] == ["Sol Ring"]


async def test_a_change_with_no_app_recorded_shows_no_maker_name(stack: Stack) -> None:
    await (await _linked(stack)).aclose()
    _save(stack, "gone", created_by_client="app-gone")
    _save(stack, "none", created_by_client=None, deck_id="43", deck_name="Other")
    body = await _main(stack, "/proposals")
    rows = {p: body.split(f"id='pk-{p}'")[1].split("</label>", 2)[1] for p in ("gone", "none")}
    assert "class='ui-app'" in rows["gone"], rows["gone"]
    assert "class='ui-app'" not in rows["none"], rows["none"]


async def test_a_change_the_waiting_read_has_just_held_shows_as_held_on_that_same_view(
    stack: Stack,
) -> None:
    await (await _linked(stack)).aclose()
    _save(stack, "first")
    _save(stack, "after")
    assert stack.h.db.link_proposals("after", SUB, "depends_on", "first")
    _set(stack, "UPDATE proposals SET state = 'rejected' WHERE id = 'first'")
    body = await _main(stack, "/proposals")
    row = body.split("id='pk-after'")[1].split("</label>", 2)[1]
    assert "Held" in row, row


async def test_a_rows_words_from_a_change_are_escaped(stack: Stack) -> None:
    await (await _linked(stack)).aclose()
    _save(stack, "evil", diff_text="+1 <img src=x onerror=alert(1)>")
    body = await _main(stack, "/proposals")
    assert "&lt;img src=x" in body and "<img src=x" not in body


@pytest.mark.parametrize("show", ["waiting", "all"])
async def test_a_rows_line_may_break_between_the_number_and_the_words(stack: Stack, show: str) -> None:
    await (await _linked(stack)).aclose()
    _save(stack, "one")
    body = await _main(stack, f"/proposals?show={show}")
    number = re.search(r"<span class='no'>#\d+[^<]*</span>(.{0,6})", body)
    assert number and number.group(1).startswith(("<wbr>", " ")), number


async def test_the_deck_with_the_oldest_waiting_change_leads_the_list(stack: Stack) -> None:
    await (await _linked(stack)).aclose()
    _save(stack, "older", deck_id="43", deck_name="Older")
    _save(stack, "newer", deck_id="42", deck_name="Newer")
    _set(stack, "UPDATE proposals SET created_at = created_at - 500 WHERE id = 'older'")
    body = await _main(stack, "/proposals")
    assert body.index("id='pk-older'") < body.index("id='pk-newer'")


async def test_the_click_guard_loads_before_the_list_script_that_uses_it(stack: Stack) -> None:
    await (await _linked(stack)).aclose()
    _save(stack, "one")
    body = await _main(stack, "/proposals")
    scripts = re.findall(r"<script src='([^']*)' defer>", body)
    guard = next(i for i, s in enumerate(scripts) if "guard" in s)
    uses = next(i for i, s in enumerate(scripts) if s.startswith("/static/proposals.js"))
    assert guard < uses, scripts


def _page(stats: str = "<div>stats</div>", **over: Any) -> str:
    r = report(status="complete", **over)
    r["stats"] = {**r["stats"], "price_total": 344.0, "game_changers": []}
    return rp.report_page_html(r, stats_html=stats)


def test_a_flat_section_is_not_a_panel_so_no_panel_sits_inside_a_panel() -> None:
    sections = re.findall(r"<section class='([^']*)' id='rv-[^']*'", _page(forge_solo=FORGE_SOLO))
    flat = [s.split() for s in sections if "rv-flat" in s or "solo-forge" in s]
    assert flat and not [s for s in flat if "ui-card" in s], sections


def test_a_report_without_the_forge_solo_block_has_no_such_section() -> None:
    assert "id='rv-solo-forge'" in _page(forge_solo=FORGE_SOLO)
    assert "id='rv-solo-forge'" not in _page()
    assert rp.forge_solo_section_html(None) == "" == rp.forge_solo_section_html({})


def test_the_deck_widget_links_to_statistics_only_when_the_page_has_that_section() -> None:
    assert "href='#rv-stats'" in _page() and "id='rv-stats'" in _page()
    bare = _page(stats="")
    assert "id='rv-stats'" not in bare and "href='#rv-stats'" not in bare
    assert "$344.00" in bare


@pytest.mark.parametrize("source", [None, "list", "proposal", "comparison"])
def test_run_again_is_offered_only_for_a_report_of_the_deck_as_it_is(source: str | None) -> None:
    r = {"deck_id": "42", "source": source}
    assert ("Run again" in rp.run_again_html(r, "token")) is (source is None)
