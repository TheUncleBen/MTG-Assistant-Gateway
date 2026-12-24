from __future__ import annotations

import asyncio
import json
import re
import sqlite3
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest
from mcp.server.mcpserver import Context

from mtg_gateway import approve, card_models, theme, timing, ui, upgrade_backup
from mtg_gateway.archidekt import parse_deck
from mtg_gateway.db import Database
from mtg_gateway.timing import SpeedLog
from mtg_gateway.upgrade_backup import DatabaseUpgradeError
from mtg_gateway.views import cards_by_category

from .conftest import Stack, sse_json
from .test_decks_and_proxy import Browser, call, linked_user, structured
from .test_in_chat_approve import MANUAL
from .test_upgrade_backup import _add_table, _newer, _old_database

STATIC = Path(theme.__file__).parent / "static"


def test_a_name_with_more_digits_than_python_converts_still_sorts() -> None:
    names = ["Deck " + "9" * 5000, "Deck 2"]
    assert sorted(names, key=theme.natural_key) == ["Deck 2", "Deck " + "9" * 5000]


def test_names_sort_without_regard_to_case() -> None:
    assert sorted(["beta", "Gamma", "Alpha"], key=theme.natural_key) == ["Alpha", "beta", "Gamma"]


def _page(monkeypatch: pytest.MonkeyPatch, waiting: int = 0, head_extra: str = "") -> str:
    monkeypatch.setattr(theme, "WAITING_COUNT", lambda _sub: waiting)
    return theme.render(
        "T", "<p>x</p>", site="S", signed_in=True, csrf="c", sub="u", head_extra=head_extra
    ).body.decode()


@pytest.mark.parametrize("nav", ["site", "tabbar"])
def test_every_navigation_counts_the_proposals_waiting_on_assistant(
    monkeypatch: pytest.MonkeyPatch, nav: str
) -> None:
    page = _page(monkeypatch, waiting=3)
    part = re.search(rf"<nav class='{nav}'.*?</nav>", page, re.S).group(0)
    link = re.search(r"<a href='/proposals'.*?</a>", part, re.S).group(0)
    assert ">3</span>" in link and "3 waiting" in link


@pytest.mark.parametrize("shared", ["MtgPrefs", "MtgFetch", "MtgLayers"])
def test_a_shared_script_loads_before_every_script_that_uses_it(
    monkeypatch: pytest.MonkeyPatch, shared: str
) -> None:
    provider = {"MtgPrefs": "prefs", "MtgFetch": "fetchjson", "MtgLayers": "layers"}[shared]
    users = [
        f.stem for f in sorted(STATIC.glob("*.js")) if f.stem != provider and shared in f.read_text("utf-8")
    ]
    assert users
    shell = _page(monkeypatch)
    own = "".join(f"<script src='/static/{u}.js' defer></script>" for u in users if f"/{u}.js" not in shell)
    order = re.findall(r"<script src='/static/([\w-]+)\.js", _page(monkeypatch, head_extra=own))
    for user in users:
        assert order.index(provider) < order.index(user), user


async def test_the_theme_forms_return_address_is_the_path_without_the_query() -> None:
    seen: list[str] = []

    async def app(scope, receive, send) -> None:
        seen.append(theme.current_path())

    scope = {"type": "http", "path": "/account", "query_string": b"ok=saved", "headers": []}
    await theme.ThemeMiddleware(app)(scope, None, None)
    assert seen == ["/account"]


async def test_page_times_keep_the_route_and_never_a_deck_id(
    stack: Stack, monkeypatch: pytest.MonkeyPatch
) -> None:
    await linked_user(stack)
    log = SpeedLog()
    monkeypatch.setattr(timing, "speed_log", log)
    b = Browser(stack.h)
    try:
        await b.login()
        assert (await b.http.get("/decks/42", headers={"Sec-Fetch-Mode": "navigate"})).status_code == 200
    finally:
        await b.aclose()
    routes = [r.route for r in log.rows()]
    assert any(r.startswith("/decks/{") for r in routes), routes
    assert not any("42" in r for r in routes), routes


async def test_the_assistants_pager_never_hands_the_store_a_number_it_cannot_hold(
    stack: Stack, monkeypatch: pytest.MonkeyPatch
) -> None:
    token = await linked_user(stack)
    decks = stack.gw.decks
    real = decks.list_snapshots
    offsets: list[int] = []

    def spy(sub: str, **narrow):
        offsets.append(narrow["offset"])
        return real(sub, **narrow)

    monkeypatch.setattr(decks, "list_snapshots", spy)
    out = structured(await call(stack.h, token, "list_snapshots", {"offset": 10**30}))
    assert out["ok"] is True and out["snapshots"] == []
    assert offsets and offsets[0] < 2**63


@pytest.mark.parametrize("category, warned", [("Ramp", True), ("Commander", False)])
async def test_a_commander_deck_with_nothing_under_commander_is_warned_about(
    stack: Stack, category: str, warned: bool
) -> None:
    token = await linked_user(stack)
    args = {
        "name": "Wyrm Parade",
        "deck_format": "commander",
        "cards": [{"name": "Sol Ring", "quantity": 1, "category": category}],
    }
    out = structured(await call(stack.h, token, "propose_new_deck", args))
    assert out["ok"] is True, out
    assert ("has no commander" in json.dumps(out)) is warned


@pytest.mark.parametrize("stack_options", [MANUAL])
async def test_an_elicitation_client_is_sent_to_the_review_page_and_waited_for(
    stack: Stack, monkeypatch: pytest.MonkeyPatch
) -> None:
    token = await linked_user(stack)
    changes = [{"action": "add", "name": "Counterspell", "quantity": 1}]
    p = structured(await call(stack.h, token, "propose_deck_changes", {"deck_id": "42", "changes": changes}))
    url = f"/proposals/{p['proposal_id']}"
    b = Browser(stack.h)
    await b.login()
    asked: list[str] = []
    presses: list[asyncio.Task] = []

    async def press() -> None:
        form = {**await b.review_form(url), "action": "apply"}
        await b.http.post(url, data=form)

    async def elicit_url(self, message, link, elicitation_id):
        asked.append(link)
        presses.append(asyncio.create_task(press()))
        return SimpleNamespace(action="accept")

    monkeypatch.setattr(approve, "client_elicits_urls", lambda _ctx: True)
    monkeypatch.setattr(Context, "elicit_url", elicit_url)
    try:
        out = structured(await call(stack.h, token, "apply_proposal", {"proposal_id": p["proposal_id"]}))
        await asyncio.gather(*presses)
    finally:
        await b.aclose()
    assert asked == [p["review_url"]]
    assert out["ok"] is True and out["state"] == "applied", out


async def test_a_number_always_means_a_deck_and_never_a_snapshot(stack: Stack) -> None:
    token = await linked_user(stack)
    stack.gw.db.save_snapshot(
        "7001",
        owner_sub="user-1",
        deck_id=42,
        proposal_id=None,
        fingerprint="f",
        deck={"id": 42, "name": "Stored Old Copy", "cards": [], "categories": []},
    )
    out = await call(stack.h, token, "compare_decks", {"a": "7001", "b_list": "1 Sol Ring"})
    assert "Stored Old Copy" not in json.dumps(out)
    kept = await call(stack.h, token, "compare_decks", {"a": "42", "b_list": "1 Sol Ring"})
    assert structured(kept)["ok"] is True


async def test_a_pasted_lists_sideboard_is_left_out_of_the_comparison(stack: Stack) -> None:
    token = await linked_user(stack)
    args = {"a_list": "1 Sol Ring", "b_list": "1 Sol Ring\nSideboard\n1 Counterspell"}
    out = structured(await call(stack.h, token, "compare_decks", args))
    assert out["ok"] is True, out
    assert "Counterspell" not in json.dumps(out)


@pytest.fixture
def kept_models(request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch) -> bool:
    monkeypatch.setattr(card_models, "SWITCHED_ON", request.param)
    return request.param


@pytest.mark.parametrize("kept_models", [True, False], indirect=True)
async def test_remove_card_model_exists_only_while_kept_models_are_on(
    kept_models: bool, stack: Stack
) -> None:
    token = await linked_user(stack)
    listed = sse_json(await stack.h.mcp(token, "tools/list", rid=3))["result"]["tools"]
    assert ("remove_card_model" in {t["name"] for t in listed}) is kept_models


async def _deck(stack: Stack, view: str) -> dict:
    token = await linked_user(stack)
    out = structured(await call(stack.h, token, "get_deck", {"deck_ref": "42", "view": view}))
    assert out["ok"] is True, out
    return out


async def test_a_card_row_leaves_out_the_fields_that_are_empty(stack: Stack) -> None:
    stack.ark.decks[42]["cards"][0]["card"]["oracleCard"]["salt"] = 1.5
    rows = (await _deck(stack, "full"))["cards"]
    keys = ("notes", "companion", "game_changer", "label", "salt")
    assert rows and any("salt" in row for row in rows)
    for row in rows:
        for key in keys:
            assert row.get(key, "absent") not in (None, [], "", False), (row["name"], key)


async def test_the_description_is_its_text_and_not_the_editors_json(stack: Stack) -> None:
    stack.ark.decks[42]["description"] = json.dumps({"ops": [{"insert": "Wyrms go wide\n"}]})
    assert (await _deck(stack, "summary"))["description"] == "Wyrms go wide"


async def test_a_category_holding_only_a_maybeboard_card_is_not_empty(stack: Stack) -> None:
    stack.ark.add_side_row(42, "Counterspell")
    out = await _deck(stack, "summary")
    assert "Maybeboard" in out["categories"]
    assert "Maybeboard" not in out["empty_categories"]


@pytest.mark.parametrize("view", ["text", "cards"])
async def test_the_text_and_cards_views_carry_only_the_headline_numbers(stack: Stack, view: str) -> None:
    out = await _deck(stack, view)
    assert out["stats_brief"] and "stats" not in out


def test_categories_sort_their_numbers_as_numbers_and_ignore_case() -> None:
    names = ["Tier 10", "tier 2", "Burn"]
    cards = [
        {"id": i, "quantity": 1, "categories": [n], "card": {"oracleCard": {"name": f"Wyrm {i}"}}}
        for i, n in enumerate(names)
    ]
    cats = [{"name": n, "isPremier": False, "includedInDeck": True} for n in names]
    deck = parse_deck({"id": 5, "name": "Parade", "cards": cards, "categories": cats})
    assert [name for name, _ in cards_by_category(deck)] == ["Burn", "tier 2", "Tier 10"]


async def test_the_decks_proposals_box_stays_closed_until_asked_for(stack: Stack) -> None:
    token = await linked_user(stack)
    changes = [{"action": "add", "name": "Counterspell", "quantity": 1}]
    await call(stack.h, token, "propose_deck_changes", {"deck_id": "42", "changes": changes})
    b = Browser(stack.h)
    try:
        await b.login()
        page = (await b.http.get("/decks/42")).text
    finally:
        await b.aclose()
    box = re.search(r"<div class='[^']*\bpropbox\b[^>]*>", page).group(0)
    assert "data-box-open='proposals'" in page
    assert " hidden" in box and "data-open" not in box, box


def test_a_copy_gets_its_real_name_only_after_it_passes_the_check(tmp_path: Path) -> None:
    path, folder = tmp_path / "g.sqlite", tmp_path / "before-upgrade"
    _old_database(path, 24)
    conn = sqlite3.connect(path)
    try:
        with pytest.raises(DatabaseUpgradeError):
            upgrade_backup.save_before_upgrade(conn, path, folder, 23, 25)
        assert upgrade_backup.copies(folder) == []
        assert upgrade_backup.save_before_upgrade(conn, path, folder, 24, 25).exists()
    finally:
        conn.close()


def test_a_new_empty_database_is_not_copied_before_it_is_set_up(tmp_path: Path) -> None:
    folder = tmp_path / "before-upgrade"
    Database(tmp_path / "new.sqlite", upgrade_dir=folder).close()
    assert upgrade_backup.copies(folder) == []


def test_starts_that_keep_failing_never_push_out_an_older_versions_copy(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path, folder = tmp_path / "g.sqlite", tmp_path / "before-upgrade"
    _old_database(path, 23)
    ticks = iter(range(1000))

    class Later(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime(2030, 1, 1, tzinfo=UTC) + timedelta(seconds=next(ticks))

    monkeypatch.setattr(upgrade_backup, "datetime", Later)
    Database(path, upgrade_dir=folder).close()
    assert [s for _, s in upgrade_backup.copies(folder)] == [23]

    def broken(conn: sqlite3.Connection) -> None:
        raise sqlite3.OperationalError("step failed")

    _newer(monkeypatch, _add_table, broken)
    for _ in range(5):
        with pytest.raises(sqlite3.OperationalError):
            Database(path, upgrade_dir=folder)
    assert 23 in [s for _, s in upgrade_backup.copies(folder)]


def test_an_app_logo_needs_an_https_address_of_the_company() -> None:
    def brand(scheme: str) -> str | None:
        return ui.client_brand("reg-1", {"redirect_uris": [f"{scheme}://claude.ai/api/mcp/auth_callback"]})

    assert brand("https") == "claude"
    assert brand("http") is None


def test_a_failing_client_lookup_leaves_the_chip_without_a_logo(monkeypatch: pytest.MonkeyPatch) -> None:
    def locked(_client_id: str) -> None:
        raise sqlite3.OperationalError("database is locked")

    monkeypatch.setattr(ui, "_client_info", ui._client_info)
    ui.use_client_info(locked)
    assert ui.client_brand("reg-1") is None


def test_without_watchlists_the_binder_head_is_the_switch_and_has_no_way_back(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(theme, "WATCHLISTS", False)
    off = ui.binder_head("/collection", "Binder: Cards")
    assert "class='hubseg'" in off and "href='/binder'" not in off
    monkeypatch.setattr(theme, "WATCHLISTS", True)
    on = ui.binder_head("/collection", "Binder: Cards")
    assert "href='/binder'" in on and "class='hubseg'" not in on


def test_a_chips_words_are_shown_as_text_and_never_as_markup() -> None:
    out = ui.chips([ui.Chip("<img src=x>", 2, "/x")])
    assert "<img" not in out and "&lt;img src=x&gt;" in out


def test_the_keyboard_reaches_a_search_box_before_its_button() -> None:
    out = ui.search_field("q", label="Find", submit_label="Search")
    assert out.index("<input") < out.index("<button")
