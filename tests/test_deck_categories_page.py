from __future__ import annotations

import html
import re

from mtg_gateway import decks as decks_mod
from mtg_gateway import modes
from mtg_gateway.decks import CATEGORIES_SAVED, OPEN_TABS_NOTE
from mtg_gateway.theme import esc

from .conftest import Stack, aged_stamp
from .test_companion import NAV, linked_browser
from .test_deck_categories import RAMP, _give_categories

SETTINGS = "/decks/42/settings"
POST = "/decks/42/categories"
DELETED = r"\?ok=category_deleted&undo=[A-Za-z0-9_-]+#categories$"


def _ids(page: str) -> dict[str, int]:
    return {
        m.group(2): int(m.group(1)) for m in re.finditer(r"<li data-cat='(\d+)' data-name='([^']+)'", page)
    }


async def _csrf(b) -> tuple[str, str]:
    page = (await b.http.get(SETTINGS, headers=NAV)).text
    return page, re.search(r"name='csrf' value='([0-9a-f]+)'", page).group(1)


def _form(page: str, ids: dict[str, int], **changes: str | None) -> dict[str, str]:
    data: dict[str, str] = dict(
        re.findall(r"<input type='hidden' name='(was_[a-z_]+_\d+)' value='([^']*)'>", page)
    )
    for name, cid in ids.items():
        data[f"name_{cid}"] = name
        for flag in ("premier", "not_in_deck", "not_in_price"):
            if f"name='{flag}_{cid}' value='1' checked" in page:
                data[f"{flag}_{cid}"] = "1"
    for k, v in changes.items():
        if v is None:
            data.pop(k, None)
        else:
            data[k] = v
    return data


async def test_the_panel_is_editable_with_the_approved_controls(stack: Stack) -> None:
    _give_categories(stack.ark)
    b = await linked_browser(stack)
    try:
        page, _ = await _csrf(b)
        ids = _ids(page)
        assert set(ids) >= {"Commander", "Ramp", "Maybeboard"}, ids
        assert f"<form method='post' action='{POST}#categories' id='catform'" in page
        for name, cid in ids.items():
            assert (
                f"<input id='cat-{cid}-name' type='text' name='name_{cid}' value='{name}' maxlength='60'"
                in page
            )
            for flag, label in (
                ("premier", "Premier"),
                ("not_in_deck", "Not in deck"),
                ("not_in_price", "Not in price"),
            ):
                assert re.search(
                    rf"<input type='checkbox' name='{flag}_{cid}' value='1'( checked)?>", page
                ), flag
                assert f"aria-label='Switches of “{name}”'" in page and label in page
        assert f"name='premier_{ids['Commander']}' value='1' checked" in page
        assert f"name='not_in_deck_{ids['Maybeboard']}' value='1' checked" in page
        assert f"name='not_in_price_{ids['Maybeboard']}' value='1' checked" in page
        assert f"name='premier_{ids['Ramp']}' value='1' checked" not in page
        assert f"<li data-cat='{ids['Commander']}' data-name='Commander' data-commander='1'>" in page
        assert f"<li data-cat='{ids['Ramp']}' data-name='Ramp'>" in page
        assert page.count("class='btn btn-primary'") == 1
        assert (
            "<button class='btn' name='action' value='save'>" in page and "Save categories</button>" in page
        )
        assert "<button type='reset' class='btn'>Undo changes</button>" in page
        assert (
            "Move single cards between categories on the deck page: from a card's menu, or by dragging it."
        ) in page
        assert f"form='catdel' name='delete' value='{ids['Ramp']}' data-name='Ramp' data-cards='2'" in page
        assert "<span class='cnt'>2 cards</span>" in page
        assert (
            f"value='{ids['Maybeboard']}' data-name='Maybeboard' data-cards='0' "
            f"data-also='{esc(modes.CATEGORY_DELETING[modes.CATEGORY_COUNTS_CONFIRM])}'" in page
        )
        assert (
            "data-name='Commander' data-cards='1' "
            f"data-also='{esc(modes.CATEGORY_DELETING[modes.CATEGORY_COMMANDER_CONFIRM])}'" in page
        )
        assert f"value='{ids['Ramp']}' data-name='Ramp' data-cards='2' data-also=''" in page
        assert (
            "<form method='post' action='/decks/42/categories#categories' class='catnew' id='catnew'>" in page
        )
        assert "Create category</button>" in page
        assert "Rename a category or change its flags on Archidekt." not in page
        assert f"data-confirm='{esc(modes.CATEGORY_COMMANDER_CONFIRM)}'" in page
        assert "data-confirm-title='Change the commander category?'" in page
    finally:
        await b.aclose()


async def test_a_category_without_a_record_is_edited_like_any_other(stack: Stack) -> None:
    _give_categories(stack.ark)
    stack.ark.decks[42]["categories"].append(
        {"name": "Sideboard", "isPremier": False, "includedInDeck": False, "includedInPrice": False}
    )
    stack.ark.category_no_record.add("Sideboard")
    b = await linked_browser(stack)
    try:
        page, csrf = await _csrf(b)
        assert "Sideboard" not in _ids(page)
        row = page.split("<li data-cat='d1' data-name='Sideboard'>")[1].split("</li>")[0]
        assert "name='name_d1' value='Sideboard'" in row and "name='delete'" not in row
        assert "Can't be changed from here yet." not in page
        data = _form(page, _ids(page), name_d1="Side", not_in_deck_d1="1")
        data.update(re.findall(r"<input type='hidden' name='(was_[a-z_]+_d1)' value='([^']*)'>", page))
        r = await b.http.post(
            POST, data={"csrf": csrf, "action": "save", "confirmed": "1", **data}, headers=NAV
        )
        assert r.status_code == 303, r.text
        assert [c["name"] for c in stack.ark.category_creates] == ["Sideboard"]
        assert [p["name"] for p in stack.ark.category_patches] == ["Side"]
    finally:
        await b.aclose()


async def test_a_new_deck_shows_archidekts_default_maybeboard_and_sideboard(stack: Stack) -> None:
    deck = stack.ark.decks[42]
    deck["categories"] = []
    for row in deck["cards"]:
        row["categories"] = []
    b = await linked_browser(stack)
    try:
        page, csrf = await _csrf(b)
        assert "No categories yet." not in page
        rows = dict(re.findall(r"<li data-cat='(d\d)' data-name='([^']+)'>", page))
        assert sorted(rows.values()) == ["Maybeboard", "Sideboard"], rows
        for cid in rows:
            row = page.split(f"<li data-cat='{cid}'")[1].split("</li>")[0]
            assert f"name='not_in_deck_{cid}' value='1' checked" in row and "name='delete'" not in row
        side = next(k for k, v in rows.items() if v == "Sideboard")
        data = dict(re.findall(r"<input type='hidden' name='(was_[a-z_]+_d\d)' value='([^']*)'>", page))
        for cid, name in rows.items():
            data[f"name_{cid}"] = name
            for flag in ("not_in_deck", "not_in_price"):
                if f"name='{flag}_{cid}' value='1' checked" in page:
                    data[f"{flag}_{cid}"] = "1"
        data[f"name_{side}"] = "Side"
        r = await b.http.post(
            POST, data={"csrf": csrf, "action": "save", "confirmed": "1", **data}, headers=NAV
        )
        assert r.status_code == 303, r.text
        assert [c["name"] for c in stack.ark.category_creates] == ["Sideboard"]
        assert stack.ark.category_creates[0]["includedInDeck"] is False
        assert [p["name"] for p in stack.ark.category_patches] == ["Side"]
    finally:
        await b.aclose()


async def test_a_category_save_costs_a_read_a_write_and_the_read_back(stack: Stack, monkeypatch) -> None:
    monkeypatch.setattr(decks_mod, "ONE_CLICK_REUSE", 60.0)
    _give_categories(stack.ark)
    assert stack.gw.decks.live.get("archidekt_backups")
    b = await linked_browser(stack)
    try:
        _page, csrf = await _csrf(b)
        for name in ("Removal", "Draw"):
            stack.ark.calls.clear()
            r = await b.http.post(
                POST,
                data={"csrf": csrf, "action": "create", "category": name, "json": "1"},
                headers={"Accept": "application/json"},
            )
            assert r.status_code == 200 and r.json()["ok"] is True, r.text
            assert name in r.json()["html"]
            assert [m + " " + p for m, p in stack.ark.calls] == [
                "GET /api/decks/42/",
                "POST /api/decks/createCategory/",
                "GET /api/decks/42/",
            ], stack.ark.calls
        history = (await b.http.get("/api/v1/decks/42/history")).json()
        assert [p["state"] for p in history["proposals"]] == ["applied", "applied"]
        assert history["snapshots"]
    finally:
        await b.aclose()


async def test_create_a_category_from_the_panel(stack: Stack) -> None:
    _give_categories(stack.ark)
    b = await linked_browser(stack)
    try:
        _page, csrf = await _csrf(b)
        r = await b.http.post(
            POST, data={"csrf": csrf, "action": "create", "category": "  Removal "}, headers=NAV
        )
        assert r.status_code == 303 and r.headers["location"] == f"{SETTINGS}?ok=category_created#categories"
        assert stack.ark.category_creates == [
            {
                "deck": 42,
                "name": "Removal",
                "includedInDeck": True,
                "includedInPrice": True,
                "isPremier": False,
                "id": None,
            }
        ]
        r = await b.http.post(
            POST,
            data={"csrf": csrf, "action": "create", "category": "Big", "premier": "1"},
            headers=NAV,
        )
        assert r.status_code == 200 and len(stack.ark.category_creates) == 1, r.text
        assert "name='confirmed' value='1'" in r.text and "Create category</button>" in r.text
        assert "<h2>Create “Big” as a Premier category?</h2>" in r.text
        assert esc(modes.CATEGORY_WORDS["create_commander"]) in r.text
        assert "Changing it" not in r.text and "Cancel</a>" in r.text and "btn-primary" in r.text
        r = await b.http.post(
            POST,
            data={"csrf": csrf, "action": "create", "category": "Spare", "not_in_deck": "1"},
            headers=NAV,
        )
        assert r.status_code == 200
        assert f"<h2>{esc(modes.category_words('create_counts_title', name='Spare'))}</h2>" in r.text
        assert "doesn&#x27;t count?</h2>" in r.text
        assert esc(modes.CATEGORY_WORDS["create_counts"]) in r.text
        r = await b.http.post(
            POST, data={"csrf": csrf, "action": "create", "category": "Sideboard"}, headers=NAV
        )
        assert r.status_code == 200
        assert f"<h2>{esc(modes.category_words('create_counts_title', name='Sideboard'))}</h2>" in r.text
        r = await b.http.post(
            POST,
            data={
                "csrf": csrf,
                "action": "create",
                "category": "Sideboard",
                "premier": "1",
                "not_in_deck": "1",
            },
            headers=NAV,
        )
        assert r.status_code == 200 and "<h2>Create “Sideboard” as a Premier category?</h2>" in r.text
        r = await b.http.post(POST, data={"csrf": csrf, "action": "create", "category": "ramp"}, headers=NAV)
        assert r.status_code == 400 and len(stack.ark.category_creates) == 1
        assert "already has a category named" in r.text
    finally:
        await b.aclose()


async def test_delete_asks_first_and_a_category_with_cards_moves_them(stack: Stack) -> None:
    _give_categories(stack.ark)
    b = await linked_browser(stack)
    try:
        page, csrf = await _csrf(b)
        ids = _ids(page)
        r = await b.http.post(
            POST, data={"csrf": csrf, "action": "delete", "delete": str(ids["Maybeboard"])}, headers=NAV
        )
        assert r.status_code == 200 and stack.ark.category_deletes == []
        assert "<h2>Delete “Maybeboard”?</h2>" in r.text and "move_cards_to" not in r.text
        assert f"<div class='actions'><a class='btn' href='{SETTINGS}#categories'>Keep it</a>" in r.text
        assert (
            "<button class='btn btn-danger'>" in r.text
            and "btn-outline-danger" not in r.text.split("<form")[1]
        )
        assert "Delete category</button>" in r.text
        r = await b.http.post(
            POST,
            data={"csrf": csrf, "action": "delete", "delete": str(ids["Maybeboard"]), "confirmed": "1"},
            headers=NAV,
        )
        assert r.status_code == 303 and re.search(DELETED, r.headers["location"]), r.headers
        assert stack.ark.category_deletes == [ids["Maybeboard"]]
        r = await b.http.post(
            POST, data={"csrf": csrf, "action": "delete", "delete": str(ids["Ramp"])}, headers=NAV
        )
        assert r.status_code == 200, r.text
        assert "<h2>Delete “Ramp”?</h2>" in r.text
        form = r.text.split("<form", 1)[1]
        assert f"<p>{modes.CATEGORY_DELETE_CONFIRM}</p><p>“Ramp” still has 2 cards." in form
        assert "muted small" not in form.split("</form>")[0]
        assert (
            "<select id='move_to' name='move_to' required>"
            "<option value='' disabled selected hidden>Pick a category…</option>"
            "<option value=' '>Stay, without a category</option><option value='Commander'>"
        ) in r.text
        assert "<option value='Ramp'>" not in r.text
        r = await b.http.post(
            POST,
            data={"csrf": csrf, "action": "delete", "delete": str(ids["Ramp"]), "move_ok": "1"},
            headers=NAV,
        )
        assert r.status_code == 400 and stack.ark.category_deletes == [ids["Maybeboard"]], r.text
        assert "<p class='notice error' role='alert'>Pick the category its cards move to.</p>" in r.text
        assert "<select id='move_to' name='move_to' required>" in r.text
        r = await b.http.post(
            POST,
            data={"csrf": csrf, "action": "delete", "delete": str(ids["Ramp"]), "confirmed": "1"},
            headers=NAV,
        )
        assert r.status_code == 400 and stack.ark.category_deletes == [ids["Maybeboard"]], r.text
        assert "<p class='notice error' role='alert'>Pick the category its cards move to.</p>" in r.text
        assert "<select id='move_to' name='move_to' required>" in r.text
        r = await b.http.post(
            POST,
            data={
                "csrf": csrf,
                "action": "delete",
                "delete": str(ids["Ramp"]),
                "move_cards_to": "Commander",
                "confirmed": "1",
            },
            headers=NAV,
        )
        assert r.status_code == 303 and re.search(DELETED, r.headers["location"]), r.headers
        assert ids["Ramp"] in stack.ark.category_deletes
        assert "Ramp" not in [c["name"] for c in stack.ark.decks[42]["categories"]]
        assert all(
            "Commander" in (row.get("categories") or [])
            for row in stack.ark.decks[42]["cards"]
            if row["card"]["oracleCard"]["name"] in RAMP
        )
    finally:
        await b.aclose()


async def test_delete_unused_lists_them_and_asks_first(stack: Stack) -> None:
    _give_categories(stack.ark)
    stack.ark.decks[42]["categories"].append(
        {"name": "Empty", "isPremier": False, "includedInDeck": True, "includedInPrice": True}
    )
    b = await linked_browser(stack)
    try:
        page, csrf = await _csrf(b)
        assert "form='catunused' name='action' value='unused'" in page
        r = await b.http.post(POST, data={"csrf": csrf, "action": "unused"}, headers=NAV)
        assert r.status_code == 200 and stack.ark.category_deletes == []
        assert (
            "<h2>Delete 2 unused categories?</h2>" in r.text and "Deletes “Empty” and “Maybeboard”." in r.text
        )
        assert (
            f"<p>{esc(modes.CATEGORY_DELETE_CONFIRM)}</p><p>{esc(modes.CATEGORY_DELETING[modes.CATEGORY_COUNTS_CONFIRM])}</p>"
            "<p>Deletes “Empty” and “Maybeboard”.</p>" in r.text
        )
        assert "Delete 2 categories</button>" in r.text and "Keep it</a>" in r.text
        assert "Delete category “Empty”." not in r.text
        r = await b.http.post(POST, data={"csrf": csrf, "action": "unused", "confirmed": "1"}, headers=NAV)
        assert r.status_code == 303 and r.headers["location"].endswith("?ok=categories_unused#categories")
        assert _ids(page)["Empty"] in stack.ark.category_deletes
        assert stack.ark.category_deletes_with_cards == []
    finally:
        await b.aclose()


async def test_save_applies_at_once_and_the_panel_says_so(stack: Stack) -> None:
    _give_categories(stack.ark)
    b = await linked_browser(stack)
    try:
        page, csrf = await _csrf(b)
        ids = _ids(page)
        data = _form(page, ids, **{f"name_{ids['Ramp']}": "Mana", f"not_in_price_{ids['Maybeboard']}": None})
        r = await b.http.post(POST, data={"csrf": csrf, "action": "save", **data}, headers=NAV)
        assert r.status_code == 303 and r.headers["location"] == f"{SETTINGS}?ok=categories#categories", (
            r.text
        )
        assert sorted(p["name"] for p in stack.ark.category_patches) == ["Mana", "Maybeboard"]
        after = (await b.http.get(r.headers["location"], headers=NAV)).text
        panel = after.split("id='categories'")[1].split("</section>")[0]
        assert CATEGORIES_SAVED in panel and "value='Mana'" in panel
        pid = stack.h.app.state.gateway.db.list_proposals("user-1")[0]["id"]
        review = (await b.http.get(f"/proposals/{pid}", headers=NAV)).text
        line = "Category “Ramp”: rename to “Mana” (its 2 cards go with it). " + OPEN_TABS_NOTE
        assert line in review and "Category “Maybeboard”: Not in price off" in review
        assert "2 category changes; no cards change" in review
        assert "Net " not in review and ">2 changes<" not in review
        assert "Undo this change</button>" in review
        history = (await b.http.get("/history", headers=NAV)).text
        assert f" data-review='/proposals/{pid}'" in history
        assert f"<a class='ui-cap' href='/proposals/{pid}'>The change it was taken before</a>" not in history
        snap_id = re.search(r"name='snapshot_id' value='([^']+)'", history).group(1)
        opened = (await b.http.get(f"/history?open=s-{snap_id}", headers=NAV)).text
        assert f"<a class='ui-cap' href='/proposals/{pid}'>The change it was taken before</a>" in opened
    finally:
        await b.aclose()


async def test_touching_the_commander_asks_first_then_saves(stack: Stack) -> None:
    _give_categories(stack.ark)
    b = await linked_browser(stack)
    try:
        page, csrf = await _csrf(b)
        ids = _ids(page)
        data = _form(page, ids, **{f"premier_{ids['Commander']}": None})
        r = await b.http.post(POST, data={"csrf": csrf, "action": "save", **data}, headers=NAV)
        assert r.status_code == 200 and stack.ark.category_patches == []
        assert "<h2>Change the commander category?</h2>" in r.text
        assert esc(modes.CATEGORY_COMMANDER_CONFIRM) in r.text
        assert "name='confirmed' value='1'" in r.text and "Save categories</button>" in r.text
        assert f"href='{SETTINGS}#categories'>Cancel</a>" in r.text
        assert stack.h.app.state.gateway.db.list_proposals("user-1") == []
        r = await b.http.post(
            POST, data={"csrf": csrf, "action": "save", "confirmed": "1", **data}, headers=NAV
        )
        assert r.status_code == 303 and r.headers["location"].endswith("?ok=categories#categories")
        assert [p["isPremier"] for p in stack.ark.category_patches] == [False]
    finally:
        await b.aclose()


async def test_a_refusal_shows_in_the_panel_with_the_typed_values(stack: Stack) -> None:
    _give_categories(stack.ark)
    b = await linked_browser(stack)
    try:
        page, csrf = await _csrf(b)
        ids = _ids(page)
        data = _form(page, ids, **{f"name_{ids['Ramp']}": "commander"})
        r = await b.http.post(POST, data={"csrf": csrf, "action": "save", **data}, headers=NAV)
        assert r.status_code == 400 and stack.ark.category_patches == []
        panel = r.text.split("id='categories'")[1].split("</section>")[0]
        assert "id='categories-msg' role='alert'" in panel
        assert "The deck already has a category named “commander”. Pick another name." in panel
        assert f"name='name_{ids['Ramp']}' value='commander'" in panel
        r = await b.http.post(POST, data={"csrf": csrf, "action": "save", **_form(page, ids)}, headers=NAV)
        assert r.status_code == 400 and "Nothing to save: no name or switch was changed." in r.text
        assert stack.h.app.state.gateway.db.list_proposals("user-1") == []
    finally:
        await b.aclose()


async def test_a_change_to_which_cards_count_asks_first_then_saves(stack: Stack) -> None:
    _give_categories(stack.ark)
    b = await linked_browser(stack)
    try:
        page, csrf = await _csrf(b)
        ids = _ids(page)
        data = _form(page, ids, **{f"name_{ids['Ramp']}": "Sideboard"})
        r = await b.http.post(POST, data={"csrf": csrf, "action": "save", **data}, headers=NAV)
        assert r.status_code == 400 and "already has a category named" in html.unescape(r.text)
        for change in (
            {f"not_in_deck_{ids['Maybeboard']}": None},
            {f"name_{ids['Maybeboard']}": "Maybe"},
        ):
            data = _form(page, ids, **change)
            r = await b.http.post(POST, data={"csrf": csrf, "action": "save", **data}, headers=NAV)
            assert r.status_code == 200 and stack.ark.category_patches == []
            assert "<h2>Change which cards count in the deck?</h2>" in r.text
            assert esc(modes.CATEGORY_COUNTS_CONFIRM) in r.text
            assert "name='confirmed' value='1'" in r.text
            assert stack.h.app.state.gateway.db.list_proposals("user-1") == []
        data = _form(page, ids, **{f"not_in_deck_{ids['Maybeboard']}": None})
        r = await b.http.post(
            POST, data={"csrf": csrf, "action": "save", "confirmed": "1", **data}, headers=NAV
        )
        assert r.status_code == 303 and r.headers["location"].endswith("?ok=categories#categories")
        assert [p["includedInDeck"] for p in stack.ark.category_patches] == [True]
    finally:
        await b.aclose()


async def test_the_panel_carries_both_confirm_sentences_for_the_box(stack: Stack) -> None:
    _give_categories(stack.ark)
    b = await linked_browser(stack)
    try:
        page, _ = await _csrf(b)
        assert "data-counts-confirm-title='Change which cards count in the deck?'" in page
        assert f"data-counts-confirm='{esc(modes.CATEGORY_COUNTS_CONFIRM)}'" in page
    finally:
        await b.aclose()


def _rename_on_archidekt(ark, old: str, new: str) -> None:
    deck = ark.decks[42]
    next(c for c in deck["categories"] if c["name"] == old)["name"] = new
    for row in deck["cards"]:
        if row.get("categories"):
            row["categories"] = [new if x == old else x for x in row["categories"]]


async def test_a_stale_form_never_undoes_a_change_made_since_the_page_loaded(stack: Stack) -> None:
    from mtg_gateway import recheck

    _give_categories(stack.ark)
    b = await linked_browser(stack)
    try:
        page, csrf = await _csrf(b)
        ids = _ids(page)
        data = _form(page, ids, **{f"not_in_price_{ids['Maybeboard']}": None})
        _rename_on_archidekt(stack.ark, "Ramp", "Mana rocks")
        data[f"name_{ids['Ramp']}"] = "Mana"
        r = await b.http.post(POST, data={"csrf": csrf, "action": "save", **data}, headers=NAV)
        assert r.status_code == 400, r.text
        assert stack.ark.category_patches == []
        assert stack.h.app.state.gateway.db.list_proposals("user-1") == []
        panel = r.text.split("id='categories'")[1].split("</section>")[0]
        assert "id='categories-msg' role='alert'" in panel
        assert esc(recheck.reason_text(recheck.REASON_CHANGED)) in panel
        assert "Nothing was sent to Archidekt." in panel
        assert "value='Mana rocks'" in panel and f"name='name_{ids['Ramp']}' value='Ramp'" not in panel
        page = r.text
        data = _form(page, _ids(page), **{f"not_in_price_{ids['Maybeboard']}": None})
        r = await b.http.post(POST, data={"csrf": csrf, "action": "save", **data}, headers=NAV)
        assert r.status_code == 303, r.text
        assert [p["name"] for p in stack.ark.category_patches] == ["Maybeboard"]
        assert any(c["name"] == "Mana rocks" for c in stack.ark.decks[42]["categories"])
    finally:
        await b.aclose()


async def test_only_the_fields_changed_on_the_page_become_changes(stack: Stack) -> None:
    _give_categories(stack.ark)
    b = await linked_browser(stack)
    try:
        page, csrf = await _csrf(b)
        ids = _ids(page)
        bare = {k: v for k, v in _form(page, ids, **{f"name_{ids['Ramp']}": "Mana"}).items()}
        bare = {k: v for k, v in bare.items() if not k.startswith("was_")}
        r = await b.http.post(POST, data={"csrf": csrf, "action": "save", **bare}, headers=NAV)
        assert r.status_code == 400 and stack.ark.category_patches == []
        data = _form(page, ids, **{f"name_{ids['Ramp']}": "Mana"})
        r = await b.http.post(POST, data={"csrf": csrf, "action": "save", **data}, headers=NAV)
        assert r.status_code == 303, r.text
        assert stack.ark.category_patches == [
            {
                "deck_id": 42,
                "name": "Mana",
                "includedInDeck": True,
                "includedInPrice": True,
                "isPremier": False,
                "id": ids["Ramp"],
            }
        ]
    finally:
        await b.aclose()


async def test_the_review_and_lists_know_a_category_change(stack: Stack) -> None:
    from mtg_gateway import batch, proposals_view

    assert "categories" in proposals_view.UNDO_KINDS and "categories" in batch.ALONE_KINDS
    assert "categories" in batch.ALONE_REASONS


async def test_a_category_name_cannot_break_the_odds_data_block(stack: Stack) -> None:
    import json

    _give_categories(stack.ark)
    name = "<!--<script>"
    for c in stack.ark.decks[42]["categories"]:
        if c["name"] == "Ramp":
            c["name"] = name
    for row in stack.ark.decks[42]["cards"]:
        row["categories"] = [name if x == "Ramp" else x for x in row.get("categories") or []]
    b = await linked_browser(stack)
    try:
        page = (await b.http.get("/decks/42", headers=NAV)).text
        block = page.split("<script type='application/json' id='odds-data'>")[1].split("</script>")[0]
        assert "<" not in block
        assert name in json.dumps(json.loads(block), ensure_ascii=False)
    finally:
        await b.aclose()


async def test_moving_cards_into_the_commander_category_asks_with_the_commander_sentence(
    stack: Stack,
) -> None:
    _give_categories(stack.ark)
    b = await linked_browser(stack)
    try:
        page, csrf = await _csrf(b)
        ids = _ids(page)
        r = await b.http.post(
            POST,
            data={
                "csrf": csrf,
                "action": "delete",
                "delete": str(ids["Ramp"]),
                "move_cards_to": "Commander",
                "move_ok": "1",
            },
            headers=NAV,
        )
        assert r.status_code == 200 and stack.ark.category_deletes == [], r.text
        assert "<h2>Delete “Ramp”?</h2>" in r.text
        assert esc(modes.category_words("move_commander", n=2)) in r.text
        assert "Moving these 2 cards there makes them commanders" in r.text
        assert esc(modes.CATEGORY_COMMANDER_CONFIRM) not in r.text
        assert "name='move_cards_to' value='Commander'" in r.text and "name='confirmed' value='1'" in r.text
        r = await b.http.post(
            POST,
            data={
                "csrf": csrf,
                "action": "delete",
                "delete": str(ids["Ramp"]),
                "move_cards_to": "Maybeboard",
                "move_ok": "1",
            },
            headers=NAV,
        )
        assert r.status_code == 200 and stack.ark.category_deletes == [], r.text
        assert "Moving these 2 cards there changes whether they count in the deck" in r.text
        stack.ark.decks[42]["categories"].append(
            {"name": "Removal", "isPremier": False, "includedInDeck": True, "includedInPrice": True}
        )
        r = await b.http.post(
            POST,
            data={
                "csrf": csrf,
                "action": "delete",
                "delete": str(ids["Ramp"]),
                "move_cards_to": "Removal",
                "move_ok": "1",
            },
            headers=NAV,
        )
        assert r.status_code == 303, r.text
    finally:
        await b.aclose()


async def test_a_refused_create_or_delete_keeps_the_switches_as_they_are(stack: Stack) -> None:
    _give_categories(stack.ark)
    b = await linked_browser(stack)
    try:
        page, csrf = await _csrf(b)
        ids = _ids(page)
        r = await b.http.post(POST, data={"csrf": csrf, "action": "create", "category": "ramp"}, headers=NAV)
        assert r.status_code == 400
        assert f"name='premier_{ids['Commander']}' value='1' checked" in r.text
        assert f"name='not_in_deck_{ids['Maybeboard']}' value='1' checked" in r.text
    finally:
        await b.aclose()


async def test_delete_unused_over_30_deletes_the_first_30(stack: Stack) -> None:
    _give_categories(stack.ark)
    for i in range(31):
        stack.ark.decks[42]["categories"].append(
            {"name": f"E{i}", "isPremier": False, "includedInDeck": True}
        )
    b = await linked_browser(stack)
    try:
        page, csrf = await _csrf(b)
        assert "Delete unused categories (30 at a time)" in page
        r = await b.http.post(POST, data={"csrf": csrf, "action": "unused", "confirmed": "1"}, headers=NAV)
        assert r.status_code == 303, r.text[-500:]
        assert len(stack.ark.category_deletes) == 30
        page, _csrf2 = await _csrf(b)
        assert "Delete unused categories (2)" in page
    finally:
        await b.aclose()


async def test_the_panel_carries_the_boxes_words_and_lays_delete_unused_on_its_own_line(stack: Stack) -> None:
    import json

    _give_categories(stack.ark)
    stack.ark.decks[42]["categories"].append(
        {"name": "Empty", "isPremier": False, "includedInDeck": True, "includedInPrice": True}
    )
    b = await linked_browser(stack)
    try:
        page, _ = await _csrf(b)
        assert f"data-words='{esc(json.dumps(modes.CATEGORY_WORDS))}'" in page
        acts = page.split("id='catform'")[1].split("<div class='acts'>")[1].split("</div>")[0]
        assert "Save categories" in acts and "Undo changes" in acts and "unused" not in acts
        assert (
            "<div class='acts ds-unused'><button class='btn btn-outline-danger' form='catunused' "
            f"name='action' value='unused' data-names='{esc(json.dumps(['Empty', 'Maybeboard']))}'" in page
        )
    finally:
        await b.aclose()


def test_the_category_words_fill_in_names_and_counts() -> None:
    assert modes.category_words("delete_title", name="Ramp") == "Delete “Ramp”?"
    assert modes.category_words("unused_title", n=3) == "Delete 3 unused categories?"
    assert modes.category_words("unused_title", name="Spare", n=1) == "Delete the unused category “Spare”?"
    assert modes.category_words("unused_ok", n=3) == "Delete 3 categories"
    assert modes.category_words("unused_ok", name="Spare", n=1) == "Delete “Spare”"
    assert (
        modes.category_names_line(["Maybeboard", "Old ideas", "Spare"])
        == "Deletes “Maybeboard”, “Old ideas” and “Spare”."
    )
    assert modes.category_names_line(["A", "B"]) == "Deletes “A” and “B”."
    assert modes.category_names_line(["A"]) == "Deletes “A”."
    assert modes.category_words("move_commander", n=1) == (
        "Cards in a Premier category are the deck's commanders. Moving this card there makes it a "
        "commander, which can change the deck's legality and its colors."
    )
    assert modes.category_words("move_counts", n=1).startswith(
        "Moving this card there changes whether it counts"
    )
    assert modes.category_words("move_counts", n=3).startswith(
        "Moving these 3 cards there changes whether they count"
    )
    for text in modes.CATEGORY_WORDS.values():
        assert "—" not in text and "verify" not in text.lower() and '"' not in text


async def test_a_category_delete_has_its_own_snapshot_and_an_undo_that_puts_it_back(stack: Stack) -> None:
    _give_categories(stack.ark)
    stack.ark.decks[42]["categories"].append(
        {"name": "Removal", "isPremier": False, "includedInDeck": True, "includedInPrice": True}
    )
    b = await linked_browser(stack)
    try:
        page, csrf = await _csrf(b)
        ids = _ids(page)
        r = await b.http.post(POST, data={"csrf": csrf, "action": "create", "category": "Draw"}, headers=NAV)
        assert r.status_code == 303, r.text
        r = await b.http.post(
            POST,
            data={
                "csrf": csrf,
                "action": "delete",
                "delete": str(ids["Ramp"]),
                "move_cards_to": "Removal",
                "move_ok": "1",
            },
            headers=NAV,
        )
        assert r.status_code == 303, r.text
        assert "Ramp" not in [c["name"] for c in stack.ark.decks[42]["categories"]]
        history = (await b.http.get("/api/v1/decks/42/history")).json()
        rows = [stack.gw.decks.db.get_proposal(p["id"], "user-1") for p in history["proposals"]]
        (delete,) = [p for p in rows if any(c.get("op") == "delete" for c in p["changes"]["categories"])]
        (create,) = [p for p in rows if p is not delete]
        assert create["snapshot_id"] != delete["snapshot_id"]
        page = (await b.http.get(r.headers["location"], headers=NAV)).text
        m = re.search(
            r"<form method='post' action='/proposals/undo' class='undo' data-undo-box>(.*?)</form>", page
        )
        assert m and ">Undo</button>" in m.group(1), page
        fields = dict(re.findall(r"name='([a-z_]+)' value='([^']*)'", m.group(1)))
        assert fields["snapshot"] == delete["snapshot_id"] and fields["applied"] == delete["id"]
        r = await b.http.post("/proposals/undo", data=fields)
        assert r.status_code == 200 and "name='action' value='undo'" in r.text, r.text
        confirm = dict(re.findall(r"name='([a-z_]+)' value='([^']*)'", r.text))
        confirm["shown"] = aged_stamp(stack.h.settings, f"undo:user-1:{fields['snapshot']}")
        r = await b.http.post("/proposals/undo", data=confirm)
        assert r.status_code == 303 and r.headers["location"] == "/decks/42/settings?ok=undone#categories", (
            r.text
        )
        back = (await b.http.get(r.headers["location"], headers=NAV)).text
        assert "Undone. The deck is back as it was before that change." in back
        names = [c["name"] for c in stack.ark.decks[42]["categories"]]
        assert "Ramp" in names and "Draw" in names
        filed = {
            c["card"]["oracleCard"]["name"]
            for c in stack.ark.decks[42]["cards"]
            if c["categories"] == ["Ramp"]
        }
        assert filed == set(RAMP)
    finally:
        await b.aclose()
