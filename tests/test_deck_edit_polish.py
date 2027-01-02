from __future__ import annotations

import re
from pathlib import Path

from mtg_gateway import deck_stats, views
from mtg_gateway.archidekt import parse_deck
from mtg_gateway.archidekt_csv import parse_export, to_deck_json
from mtg_gateway.deckpage import banner_html, deck_card_html

from .conftest import Stack
from .test_browse_collection import api, linked
from .test_companion import NAV, linked_browser

FIXTURE = Path(__file__).parent / "fixtures" / "sample_deck.csv"


def _deck_with_side_rows():
    raw = to_deck_json(parse_export(FIXTURE.read_text()), deck_id=42, name="Sample", owner="alice")
    raw["categories"] = [
        {"name": "Commander", "isPremier": True, "includedInDeck": True},
        {"name": "Maybeboard", "isPremier": False, "includedInDeck": False},
        {"name": "Sideboard", "isPremier": False, "includedInDeck": False},
        {"name": "Ramp", "isPremier": False, "includedInDeck": True},
    ]
    rows = raw["cards"]
    for i, row in enumerate(rows):
        name = row["card"]["oracleCard"]["name"]
        if name.startswith("Aesi"):
            row["categories"] = ["Commander"]
        elif name == "Cultivate":
            row["categories"] = ["Ramp"]
        elif i % 7 == 1:
            row["categories"] = ["Maybeboard"]
        elif i % 11 == 2:
            row["categories"] = ["Sideboard"]
        else:
            row["categories"] = []
    return parse_deck(raw)


def test_side_stacks_come_after_every_stack_in_the_deck() -> None:
    deck = _deck_with_side_rows()
    names = [name for name, _cards in views.cards_by_category(deck)]
    assert names[0] == "Commander" and "Sorcery" in names
    side = {i for i, n in enumerate(names) if n in deck.excluded_categories()}
    main = {i for i, n in enumerate(names) if n not in deck.excluded_categories()}
    assert side and max(main) < min(side), names
    assert names[-2:] == ["Sideboard", "Maybeboard"]


async def test_a_name_that_is_no_card_is_refused_in_plain_words(stack: Stack) -> None:
    stack.h.app.state.gateway.scan.names.set_names(["Arcane Signet", "Cultivate"])
    b = await linked(stack)
    try:
        r = await api(
            b, "POST", "/api/v1/decks/42/edit", {"changes": [{"action": "add", "card_name": "Rampant"}]}
        )
        assert r.status_code == 400, r.text
        assert r.json()["error"] == "unknown_cards"
        assert r.json()["message"] == "No card is called “Rampant”."
    finally:
        await b.aclose()


def test_my_decks_tiles_say_nothing_about_missing_tags_or_the_owner() -> None:
    d = {"id": "42", "name": "Sample", "owner": "alice", "format_name": "commander"}
    mine = deck_card_html(d, cover=None, selected=False, own=True)
    assert "No deck tags" not in mine and "class='notags'" not in mine
    assert "class='avatar" not in mine and "class='tags'" not in mine
    tagged = deck_card_html({**d, "tags": ["budget", "fun"]}, cover=None, selected=False, own=True)
    assert (
        "<span class='tags'><span class='pill' title='budget'>budget</span>"
        "<span class='pill' title='fun'>fun</span></span>" in tagged
    )
    theirs = deck_card_html({**d, "owner": "bob"}, cover=None, selected=False, show_owner=True)
    assert "class='avatar sm'" in theirs and "by bob" in theirs and "No deck tags" not in theirs


async def test_new_package_is_the_orange_button_on_the_packages_tab(stack: Stack) -> None:
    b = await linked_browser(stack)
    try:
        decks = (await b.http.get("/decks", headers=NAV)).text
        assert "<a class='btn btn-primary' href='/decks/new' " in decks
        assert "<a class='btn' href='/decks/new-package' " in decks
        packages = (await b.http.get("/decks?show=packages", headers=NAV)).text
        assert "<a class='btn' href='/decks/new' " in packages
        assert "<a class='btn btn-primary' href='/decks/new-package' " in packages
    finally:
        await b.aclose()


def test_the_banner_of_a_deck_still_being_made_is_marked_for_its_menu() -> None:
    deck = _deck_with_side_rows()
    stats = deck_stats.compute(deck)
    made = banner_html(deck, stats, own=True, csrf="abc", writes_enabled=True, making=False)
    making = banner_html(deck, stats, own=True, csrf="abc", writes_enabled=True, making=True)
    assert "data-making='1'" in making and "data-making" not in made


async def test_save_changes_stays_on_deck_settings_with_a_saved_note(stack: Stack) -> None:
    ark = stack.ark
    b = await linked_browser(stack)
    try:
        page = (await b.http.get("/decks/42/settings", headers=NAV)).text
        csrf = re.search(r"name='csrf' value='([0-9a-f]+)'", page).group(1)
        was = dict(re.findall(r"<input type='hidden' name='(was_[a-z_]+)' value='([^']*)'>", page))
        form = {**was, "csrf": csrf, "name": "Renamed deck", "description": "", "game": "any"}
        r = await b.http.post("/decks/42/settings", data=form, headers=NAV)
        assert r.status_code == 303, r.text
        assert r.headers["location"] == "/decks/42/settings?ok=saved#ds-main"
        assert ark.decks[42]["name"] == "Renamed deck"
        again = (await b.http.get(r.headers["location"], headers=NAV)).text
        assert "Saved to Archidekt. A snapshot of the deck as it was before is under History." in again
        assert "value='Renamed deck'" in again
    finally:
        await b.aclose()


async def test_a_write_archidekt_took_but_never_answered_is_saved(stack: Stack) -> None:
    stack.ark.timeout_card_writes = True
    b = await linked(stack)
    try:
        r = await api(
            b,
            "POST",
            "/api/v1/decks/42/edit",
            {"changes": [{"action": "set_quantity", "card_name": "Cultivate", "quantity": 2}]},
        )
        d = r.json()
        assert r.status_code == 201 and d["ok"] and d["applied"], r.text
        assert d["result"]["result"]["answer_lost"] is True
        assert [(x["name"], x["qty"]) for x in d["rows"]] == [("Cultivate", 2)]
        assert len(stack.ark.patches) == 1
    finally:
        await b.aclose()


async def test_a_write_archidekt_never_answered_draws_what_the_deck_shows_now(
    stack: Stack, monkeypatch
) -> None:
    import mtg_gateway.decks as decks_mod

    async def unreadable(read, unanswered):
        if unanswered is None:
            return await read
        read.close()
        raise unanswered

    monkeypatch.setattr(decks_mod, "_read_after", unreadable)
    stack.ark.timeout_card_writes = True
    b = await linked(stack)
    try:
        r = await api(
            b,
            "POST",
            "/api/v1/decks/42/edit",
            {"changes": [{"action": "set_quantity", "card_name": "Cultivate", "quantity": 2}]},
        )
        d = r.json()
        assert r.status_code != 201 and d["ok"] is False, r.text
        assert d["may_have_changed"] is True and d["proposal_id"]
        assert [(x["name"], x["qty"]) for x in d["rows"]] == [("Cultivate", 2)]
        assert d["stats"]["card_count"] and "checks_html" in d
        assert "ReadTimeout" not in d["message"] and "HTTP" not in d["message"], d["message"]
        assert d["message"].startswith("Archidekt didn't answer in time"), d["message"]
    finally:
        await b.aclose()


async def test_a_write_archidekt_refused_shows_the_rows_as_they_are(stack: Stack) -> None:
    stack.ark.fail_card_writes = True
    b = await linked(stack)
    try:
        r = await api(
            b,
            "POST",
            "/api/v1/decks/42/edit",
            {"changes": [{"action": "set_quantity", "card_name": "Cultivate", "quantity": 2}]},
        )
        d = r.json()
        assert r.status_code != 201 and d["ok"] is False, r.text
        assert "may_have_changed" not in d, d
        assert (
            stack.ark.decks[42]
            and sum(
                c["quantity"]
                for c in stack.ark.decks[42]["cards"]
                if c["card"]["oracleCard"]["name"] == "Cultivate"
            )
            == 1
        )
        assert d["message"] == "Archidekt had a problem answering.", d["message"]
        assert "503" not in d["message"] and "HTTP" not in d["message"], d["message"]
    finally:
        await b.aclose()


async def test_the_deck_page_says_saving_while_an_apply_runs(stack: Stack) -> None:
    import asyncio
    import threading

    held = threading.Event()
    stack.ark.hold_card_writes = held
    b = await linked(stack)
    try:
        before = (await b.http.get("/decks/42", headers=NAV)).text
        assert "class='notice saving'" not in before
        assert (await b.http.get("/decks/42/busy")).json() == {"busy": False, "changes": 0}
        task = asyncio.create_task(
            api(
                b,
                "POST",
                "/api/v1/decks/42/edit",
                {"changes": [{"action": "set_quantity", "card_name": "Cultivate", "quantity": 2}]},
            )
        )
        for _ in range(200):
            await asyncio.sleep(0.05)
            if ("PATCH", "/api/decks/42/modifyCards/v2/") in stack.ark.calls:
                break
        assert (await b.http.get("/decks/42/busy")).json() == {"busy": True, "changes": 1}
        page = (await b.http.get("/decks/42", headers=NAV)).text
        assert "data-busy='/decks/42/busy'" in page and "Saving 1 change…" in page
        held.set()
        r = await task
        assert r.status_code == 201, r.text
        assert (await b.http.get("/decks/42/busy")).json() == {"busy": False, "changes": 0}
        after = (await b.http.get("/decks/42", headers=NAV)).text
        assert "class='notice saving'" not in after
    finally:
        held.set()
        await b.aclose()


from mtg_gateway import modes  # noqa: E402
from mtg_gateway.decks import CATEGORIES_SAVED  # noqa: E402

from .test_deck_categories import _give_categories  # noqa: E402
from .test_deck_categories_page import _csrf as _settings_page  # noqa: E402
from .test_deck_categories_page import _form, _ids  # noqa: E402


async def test_main_settings_save_one_change_at_once_as_json(stack: Stack) -> None:
    ark = stack.ark
    b = await linked_browser(stack)
    try:
        page = (await b.http.get("/decks/42/settings", headers=NAV)).text
        assert "<div class='acts ds-save'><button class='btn btn-primary'>" in page
        assert "<span class='ds-save'><button class='btn' name='action' value='save'>" in page
        assert "data-instant='Each change is saved to Archidekt as you make it;" in page
        csrf = re.search(r"name='csrf' value='([0-9a-f]+)'", page).group(1)
        was = dict(re.findall(r"<input type='hidden' name='(was_[a-z_]+)' value='([^']*)'>", page))
        form = {**was, "csrf": csrf, "json": "1", "name": ark.decks[42]["name"], "description": ""}
        form["game"] = "any"
        r = await b.http.post("/decks/42/settings", data={**form, "private": "1"})
        assert r.status_code == 200, r.text
        d = r.json()
        assert d["ok"] is True
        assert d["message"] == "Saved to Archidekt. A snapshot of the deck as it was before is under History."
        assert d["was"]["private"] == "1" and d["was"]["name"] == ark.decks[42]["name"]
        assert ark.decks[42]["private"] is True
        again = {**form, **{f"was_{k}": v for k, v in d["was"].items()}, "private": "1"}
        r = await b.http.post("/decks/42/settings", data=again)
        nothing = "Nothing to save: nothing on the form was changed."
        assert r.status_code == 400
        assert r.json() == {"ok": False, "message": nothing, "was": d["was"], "description": ""}
        r = await b.http.post("/decks/42/settings", data={**form, "csrf": "0" * 32, "private": ""})
        assert r.status_code == 403 and r.json()["ok"] is False and "expired" in r.json()["message"]
    finally:
        await b.aclose()


async def test_category_switches_save_at_once_and_ask_first_when_they_must(stack: Stack) -> None:
    _give_categories(stack.ark)
    b = await linked_browser(stack)
    try:
        page, csrf = await _settings_page(b)
        ids = _ids(page)
        ramp = ids["Ramp"]
        data = {**_form(page, ids, **{f"not_in_price_{ramp}": "1"}), "csrf": csrf, "json": "1"}
        r = await b.http.post("/decks/42/categories", data=data)
        assert r.status_code == 200, r.text
        d = r.json()
        assert d["ok"] is True and d["message"] == CATEGORIES_SAVED
        assert f"name='not_in_price_{ramp}' value='1' checked" in d["html"]
        assert "<ul class='ui-lines ds-list ds-cats'>" in d["html"] and "data-names=" in d["html"]
        page, csrf = await _settings_page(b)
        sent = len(stack.ark.category_writes) if hasattr(stack.ark, "category_writes") else None
        data = {**_form(page, ids, **{f"premier_{ramp}": "1"}), "csrf": csrf, "json": "1"}
        r = await b.http.post("/decks/42/categories", data=data)
        assert r.status_code == 200, r.text
        assert r.json() == {
            "ok": False,
            "needs_confirm": True,
            "title": "Change the commander category?",
            "text": modes.CATEGORY_COMMANDER_CONFIRM,
        }
        if sent is not None:
            assert len(stack.ark.category_writes) == sent
        r = await b.http.post("/decks/42/categories", data={**data, "confirmed": "1"})
        assert r.status_code == 200 and r.json()["ok"] is True, r.text
        assert f"name='premier_{ramp}' value='1' checked" in r.json()["html"]
        r = await b.http.post("/decks/42/categories", data={**data, f"was_premier_{ramp}": "0"})
        assert r.status_code == 400 and r.json()["fresh"] is True
        assert r.json()["message"].startswith("Nothing to save")
        next(c for c in stack.ark.decks[42]["categories"] if c["name"] == "Ramp")["name"] = "Rocks"
        r = await b.http.post("/decks/42/categories", data={**data, f"name_{ramp}": "Mana"})
        assert r.status_code == 400 and r.json()["fresh"] is True and "Not saved" in r.json()["message"]
        assert "value='Rocks'" in r.json()["html"]
    finally:
        await b.aclose()


async def test_the_page_save_draws_a_new_card_for_the_view_it_names(stack: Stack) -> None:
    b = await linked(stack)
    try:
        csrf = await b.csrf("/account/details")
        stack.ark.calls.clear()
        r = await api(
            b,
            "POST",
            "/api/v1/decks/42/edit",
            {
                "changes": [{"action": "add", "card_name": "Arcane Signet", "quantity": 1}],
                "view": "text",
                "group": "category",
                "sort": "name",
            },
            csrf=csrf,
        )
        assert r.status_code == 201 and r.json()["applied"] is True, r.text
        (row,) = r.json()["rows"]
        assert row["name"] == "Arcane Signet" and row["qty"] == 1
        assert row["html"].startswith("<li class='row'") and "data-card='Arcane Signet'" in row["html"]
        assert isinstance(row["stack"], str) and row["stack"]
        deck_calls = [(m, p) for m, p in stack.ark.calls if p.startswith("/api/decks/42/")]
        assert [m for m, _p in deck_calls] == ["GET", "PATCH", "GET"], deck_calls
        r = await api(
            b,
            "POST",
            "/api/v1/decks/42/edit",
            {
                "changes": [{"action": "set_quantity", "card_name": "Arcane Signet", "quantity": 2}],
                "view": "stacks",
            },
            csrf=csrf,
        )
        assert r.status_code == 201, r.text
        assert r.json()["rows"][0]["html"].startswith("<div class='c'")
        r = await api(
            b,
            "POST",
            "/api/v1/decks/42/edit",
            {"changes": [{"action": "set_quantity", "card_name": "Arcane Signet", "quantity": 3}]},
            csrf=csrf,
        )
        assert r.status_code == 201 and "html" not in r.json()["rows"][0], r.text
    finally:
        await b.aclose()


def test_stacks_sort_as_archidekts_deck_page_sorts_them() -> None:
    import json
    from pathlib import Path

    fixture = Path(__file__).parent / "fixtures" / "live" / "archidekt_deck_blink_sample.json"
    raw = json.loads(fixture.read_text())
    assert [c["name"] for c in raw["categories"]][:3] == ["Haste", "Lifegain", "Fetches"]
    deck = parse_deck(raw)
    names = [name for name, _cards in views.cards_by_category(deck)]
    filed = {c.categories[0] for c in deck.cards if c.categories}
    boards = ("Commander", "Sideboard", "Maybeboard")
    in_deck = sorted((n for n in filed if n not in boards), key=views.category_sort_key)
    side = ["Sideboard"] if "Sideboard" in filed else []
    assert names == ["Commander", *in_deck, *side, "Maybeboard"], names


def test_the_category_sort_key_is_numeric_aware_and_ignores_case() -> None:
    names = ["Ramp 10", "ramp 2", "Draw", "Boardwipe", "ramp 1", "Zombies"]
    want = ["Boardwipe", "Draw", "ramp 1", "ramp 2", "Ramp 10", "Zombies"]
    assert sorted(names, key=views.category_sort_key) == want


async def test_the_commander_bracket_is_off_unless_the_deck_is_commander(stack: Stack) -> None:
    b = await linked_browser(stack)
    try:
        page = (await b.http.get("/decks/42/settings", headers=NAV)).text
        assert (
            "<select id='edh_bracket' name='edh_bracket' aria-describedby='edh_bracket-why' disabled>" in page
        )
        assert "Commander only." in page
        assert "<select id='deck_format' name='deck_format'>" in page
    finally:
        await b.aclose()


async def test_a_commander_decks_bracket_stays_on(stack: Stack) -> None:
    stack.ark.decks[42]["deckFormat"] = 3
    b = await linked_browser(stack)
    try:
        page = (await b.http.get("/decks/42/settings", headers=NAV)).text
        assert "<select id='edh_bracket' name='edh_bracket' aria-describedby='edh_bracket-why'>" in page
    finally:
        await b.aclose()
