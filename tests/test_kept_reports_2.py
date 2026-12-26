from __future__ import annotations

import json
import time
import uuid
from html.parser import HTMLParser
from typing import Any

import pytest

from mtg_gateway import reports as reports_mod
from mtg_gateway.decks import DeckError

from .conftest import Stack, stack_with
from .fake_mystic_forge import SIM_CALLS
from .test_companion import COMPANION, NAV
from .test_decks_and_proxy import Browser, call, linked_user, structured
from .test_history_page import store_report

stack_options = stack_with(COMPANION)

LIST = "Commander\n1 Aesi, Tyrant of Gyre Strait\n\n// Lands\n99 Island\n"


def _sub(stack: Stack) -> str:
    return stack.gw.db._one("SELECT sub FROM users", ())["sub"]


async def _report(stack: Stack, token: str, text: str) -> dict[str, Any]:
    out = structured(await call(stack.h, token, "run_deck_report", {"deck_ref": text, "games": 20}))
    assert out["ok"] and out["stored"], out
    return out


async def test_a_decks_own_report_names_it_over_a_later_proposals_or_comparisons(stack: Stack) -> None:
    await linked_user(stack)
    sub = _sub(stack)
    now = int(time.time())
    store_report(stack.gw.db, sub, "own", deck_name="Its real name", taken_at=now - 500)
    store_report(
        stack.gw.db,
        sub,
        "other",
        deck_name="Real name vs Pasted list",
        taken_at=now - 100,
        stats={"_run": {"source": {"kind": "compare", "label": "Comparison"}}},
    )
    assert stack.gw.reports.decks_seen(sub) == {"42": "Its real name"}


async def test_a_pasted_list_report_links_to_no_archidekt_deck(stack: Stack) -> None:
    token = await linked_user(stack)
    rep = await _report(stack, token, LIST)
    (kept,) = stack.gw.reports.list(_sub(stack), None)
    assert kept["report_id"] == rep["report_id"] and kept["deck_url"] is None, kept


async def test_the_kept_list_tells_sideboard_rows_from_the_main_deck(stack: Stack) -> None:
    token = await linked_user(stack)
    rep = await _report(stack, token, "60 Island\n\nSideboard\n3 Opt\n")
    rows = stack.gw.reports.tested(_sub(stack), rep["report_id"])
    assert {(r["n"], r["q"], r["z"]) for r in rows} == {("Island", 60, "main"), ("Opt", 3, "side")}


async def test_copy_counts_are_kept_by_front_face_as_the_solo_test_names_cards(stack: Stack) -> None:
    token = await linked_user(stack)
    rep = await _report(stack, token, "4 Fire // Ice\n56 Island\n")
    kept = stack.gw.reports.get(_sub(stack), rep["report_id"])
    assert kept["goldfish"]["quantities"] == {"Fire": 4, "Island": 56}


@pytest.mark.parametrize("fmt", [None, "", "custom"])
@pytest.mark.parametrize("count", [99, 100, 101])
def test_about_100_cards_with_no_set_format_are_never_played_as_a_60_card_game(
    fmt: str | None, count: int
) -> None:
    mode = reports_mod.sim_mode({"format": fmt, "card_count": count})
    assert mode != "constructed" and "commander unmarked" in mode, mode


async def test_a_mistyped_test_option_is_refused_and_no_default_test_runs(stack: Stack) -> None:
    await linked_user(stack)
    SIM_CALLS.clear()
    with pytest.raises(DeckError) as refused:
        await stack.gw.reports.run_text(_sub(stack), LIST, games=20, options={"until_trun": 8})
    assert refused.value.kind == "invalid" and "until_trun" in str(refused.value)
    assert SIM_CALLS == [] and stack.gw.reports.list(_sub(stack), None) == []


class _Elements(HTMLParser):
    def __init__(self, wanted: str) -> None:
        super().__init__()
        self.wanted = wanted
        self.found: list[tuple[str, dict[str, str | None]]] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if self.wanted in (dict(attrs).get("class") or "").split():
            self.found.append((tag, dict(attrs)))


async def test_the_form_for_testing_a_pasted_list_is_offered_folded(stack: Stack) -> None:
    await linked_user(stack)
    b = Browser(stack.h)
    await b.login("/account")
    try:
        page = (await b.http.get("/reports", headers=NAV)).text
    finally:
        await b.aclose()
    seen = _Elements("rp-paste")
    seen.feed(page)
    ((tag, attrs),) = seen.found
    assert tag == "details" and "open" not in attrs, attrs


def _row(rid: str, state: str, rate: float, games: int, **more: Any) -> dict[str, Any]:
    result = {"games": games, "seats": [{"win_rate": rate}, {"win_rate": 0.0}], **more}
    return {
        "id": rid,
        "taken_at": 1000,
        "forge_json": json.dumps({"state": state, "games_requested": 40, "result": result}),
    }


def test_a_finished_reports_numbers_follow_more_forge_games_added_to_it() -> None:
    rid = uuid.uuid4().hex
    assert reports_mod.headline_numbers(_row(rid, "done", 0.25, 4))["win"]["games"] == 4
    later = reports_mod.headline_numbers(_row(rid, "done", 0.25, 40, seconds=240))
    assert later["win"]["games"] == 40 and later["forge_done"] == 40, later


def test_no_win_rate_is_shown_before_a_forge_game_has_finished() -> None:
    assert reports_mod.headline_numbers(_row(uuid.uuid4().hex, "running", 0.0, 0))["win"] is None
    assert reports_mod.headline_numbers(_row(uuid.uuid4().hex, "running", 0.5, 2))["win"]["rate"] == 0.5


def test_a_run_still_playing_shows_its_newest_numbers_each_time() -> None:
    rid = uuid.uuid4().hex
    assert reports_mod.headline_numbers(_row(rid, "running", 0.25, 4))["win"]["rate"] == 0.25
    assert reports_mod.headline_numbers(_row(rid, "running", 0.75, 4))["win"]["rate"] == 0.75
