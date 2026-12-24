from __future__ import annotations

import asyncio
import json
import logging
import re
import sqlite3
from pathlib import Path

import httpx
import pytest
from mcp.server.auth.provider import TokenError

from mtg_gateway import assistants, auth_provider, cardquery
from mtg_gateway import db as dbmod
from mtg_gateway.archidekt import ArchidektClient, Pacer, parse_deck
from mtg_gateway.archidekt_csv import CsvError, ExportCard, parse_export, to_deck_json
from mtg_gateway.auth_provider import RETRY_GRACE_SECONDS
from mtg_gateway.bracket_view import stats_bracket_html
from mtg_gateway.cards import CARD_META_KEY, used_rules, with_card

from .conftest import FakeIdP, Harness, Stack, StackOptions, aged_stamp, make_settings, running, stack_with
from .test_approval_modes import _set_mode
from .test_assistant_modes import CLAUDE_CB, browser, connect, linked_member
from .test_decks_and_proxy import Browser, call, linked_user, structured
from .test_interrupted_apply import _crash, _end, _hang
from .test_round4_data import _app_token
from .test_track_a_card_hold import _add, _propose
from .test_track_a_held_since import _apply_theirs, _replacement
from .track_a_helpers import press_approve

SUB = "user-1"

stack_options = stack_with(StackOptions(settings={"writes_enabled": True}, scryfall=True))


async def test_an_edit_sends_the_whole_record_because_the_patch_replaces_it() -> None:
    sent: list[dict] = []

    def handle(request: httpx.Request) -> httpx.Response:
        sent.append(json.loads(request.content))
        return httpx.Response(200, json={"id": 5})

    http = httpx.AsyncClient(transport=httpx.MockTransport(handle))
    client = ArchidektClient("https://ark.test/api", "test-agent", Pacer(0.0), http=http)
    record = {
        "id": 5,
        "game": 1,
        "quantity": 2,
        "card": {"id": 900},
        "modifier": "Foil",
        "purchasePrice": 1.5,
        "tags": [{"id": 3}],
        "language": 2,
        "condition": 3,
    }
    await client.collection_set("t", record, quantity=4)
    await http.aclose()
    assert sent == [
        {
            "game": 1,
            "id": 5,
            "quantity": 4,
            "card": 900,
            "modifier": "Foil",
            "purchasePrice": 1.5,
            "tags": [3],
            "language": 2,
            "condition": 3,
        }
    ]


def _deck_with(oracle: dict, entry: dict | None = None, **deck: object):
    card = {
        "id": 1,
        "quantity": 1,
        "card": {"oracleCard": {"name": "Split Thing", **oracle}},
        **(entry or {}),
    }
    return parse_deck({"id": 1, "cards": [card], **deck})


def test_a_two_faced_card_with_empty_top_level_text_reads_its_faces() -> None:
    faces = [
        {"name": "Front", "manaCost": "{1}", "text": "Draw a card."},
        {"name": "Back", "text": "Gain 1 life."},
    ]
    deck = _deck_with({"text": "", "faces": faces})
    assert deck.cards[0].oracle_text == "Front {1}: Draw a card. // Back: Gain 1 life."


def test_card_notes_are_carried_as_typed_never_interpreted() -> None:
    typed = json.dumps({"ops": [{"insert": "keep <this>\n"}]})
    assert _deck_with({}, {"notes": typed}).cards[0].notes == typed


@pytest.mark.parametrize(
    ("sent", "read"),
    [(1, 1), (2, 2), (3, 3), (None, None), (0, None), (9, None), ("Arena", None), (True, None)],
)
def test_a_game_type_is_only_one_archidekt_has_or_none(sent: object, read: object) -> None:
    got = _deck_with({}, game=sent).game
    assert got == read and type(got) is type(read)


def _csv(header: list[str], row: list[str]) -> str:
    return ",".join(header) + "\n" + ",".join(row) + "\n"


def test_a_header_far_wider_than_an_export_is_refused_and_a_few_dozen_columns_are_read() -> None:
    def export(extra: int) -> str:
        names = ["Quantity", "Name"] + [f"c{i}" for i in range(extra)]
        return _csv(names, ["1", "Opt"] + ["x"] * extra)

    assert parse_export(export(40))[0].name == "Opt"
    with pytest.raises(CsvError, match="columns"):
        parse_export(export(150))


def test_columns_the_reader_does_not_know_are_kept_with_the_card() -> None:
    cards = parse_export(_csv(["Quantity", "Name", "Shelf", "Empty"], ["1", "Opt", "top left", ""]))
    assert cards[0].extra == {"shelf": "top left"}


@pytest.mark.parametrize("cost", ["{2}{W/U}", "{G/P}", "1W,2U", "1U//3R"])
def test_a_cost_glued_to_the_card_text_is_cut_off_with_its_slashes_and_commas(cost: str) -> None:
    cell = f'"Draw a card.{cost}"'
    card = parse_export(_csv(["Quantity", "Name", "Card text"], ["1", "Opt", cell]))[0]
    assert (card.card_text, card.mana_cost) == ("Draw a card.", cost)


def test_a_card_with_no_finish_is_built_with_the_apis_normal_modifier() -> None:
    plain = ExportCard(quantity=1, name="Opt")
    foil = ExportCard(quantity=1, name="Opt", finish="Foil")
    assert [c["modifier"] for c in to_deck_json([plain, foil])["cards"]] == ["Normal", "Foil"]


@pytest.mark.parametrize("tail", ["?", "#", "?#"])
def test_an_empty_query_or_fragment_still_is_not_a_known_callback(tail: str) -> None:
    assert assistants.key_of("c1", [CLAUDE_CB]) == "claude"
    assert assistants.key_of("c1", [CLAUDE_CB + tail]) == "app:c1"


async def test_a_failing_new_assistant_alert_never_stops_the_sign_in(
    stack: Stack, monkeypatch: pytest.MonkeyPatch
) -> None:
    called: list[str] = []

    def broken(sub: str, key: str, family: str) -> None:
        called.append(key)
        raise RuntimeError("alert store is down")

    await linked_member(stack)
    monkeypatch.setattr(stack.h.db, "on_new_assistant", broken, raising=False)
    token, _ = await connect(stack.h, CLAUDE_CB, "Claude")
    assert called == ["claude"]
    assert (await stack.h.mcp(token, "tools/list")).status_code == 200


async def test_another_of_the_companys_hosts_is_shown_as_it_is(stack: Stack) -> None:
    await linked_member(stack)
    await connect(stack.h, CLAUDE_CB.replace("claude.ai", "claude.com"), "Claude")
    b = await browser(stack.h)
    page = (await b.http.get("/account/assistants")).text
    await b.aclose()
    row = page[page.index("href='/account/assistants/claude'") :][:600]
    assert "claude.com" in row and "claude.ai" not in row


def test_a_stored_sign_in_binding_with_non_ascii_text_is_refused_not_an_error(gw: Harness) -> None:
    provider = gw.app.state.gateway.provider
    good = {"binding_hash": provider.binding_hash("key")}
    assert provider.same_browser(good, "key") is True
    assert provider.same_browser({"binding_hash": "é"}, "key") is False


async def test_a_client_saved_before_secrets_were_hashed_still_signs_in(gw: Harness) -> None:
    client = await gw.register()
    info = gw.db.get_client(client["client_id"])
    info = {k: v for k, v in info.items() if k != "client_secret_hash"}
    gw.db.save_client(client["client_id"], {**info, "client_secret": client["client_secret"]})
    assert (await gw.tokens_for(client))["access_token"]


def _proxy_warnings(caplog: pytest.LogCaptureFixture) -> list[str]:
    return [r.getMessage() for r in caplog.records if "MTG_TRUSTED_PROXIES" in r.getMessage()]


@pytest.mark.parametrize(("ip", "warned"), [("100.64.0.9", 0), ("100.64.0.7", 1)])
async def test_the_proxy_warning_is_only_for_an_address_not_already_trusted(
    tmp_path: Path, idp: FakeIdP, caplog: pytest.LogCaptureFixture, ip: str, warned: int
) -> None:
    settings = make_settings(tmp_path, trusted_proxies=["100.64.0.9"])
    async with running(Harness(settings, idp)) as h:
        transport = httpx.ASGITransport(app=h.app, client=(ip, 40000))
        with caplog.at_level(logging.WARNING, logger="mtg_gateway.auth_provider"):
            async with httpx.AsyncClient(transport=transport, base_url="https://mtg.test") as a:
                for _ in range(80):
                    a.cookies.clear()
                    assert (await a.get("/login")).status_code == 302
    assert len(_proxy_warnings(caplog)) == warned


async def test_a_name_stored_before_the_rule_is_cleaned_again_on_the_consent_page(gw: Harness) -> None:
    client = await gw.register()
    info = gw.db.get_client(client["client_id"])
    gw.db.save_client(client["client_id"], {**info, "client_name": "Old\u202e App " + "x" * 200})
    r, _verifier = await gw.start_login(client)
    page = await gw.http.get(r.headers["location"])
    assert page.status_code == 200 and "\u202e" not in page.text
    name = re.search(r"<span class='app'>([^<]*)</span>", page.text).group(1)
    assert name.startswith("Old App") and len(name) <= 60


async def test_a_code_left_over_from_a_deleted_member_mints_no_tokens(gw: Harness) -> None:
    client = await gw.register()
    code, verifier = await gw.full_login(client)
    with gw.db.tx() as c:
        c.execute("DELETE FROM users WHERE sub = ?", (SUB,))
    r = await gw.token(
        client,
        grant_type="authorization_code",
        code=code,
        code_verifier=verifier,
        redirect_uri="https://client.test/cb",
    )
    assert r.status_code == 400 and r.json()["error"] == "invalid_grant", r.text
    assert gw.db._conn.execute("SELECT COUNT(*) FROM tokens").fetchone()[0] == 0


async def test_a_code_is_not_used_up_when_saving_its_tokens_fails(
    gw: Harness, monkeypatch: pytest.MonkeyPatch
) -> None:
    client = await gw.register()
    code, verifier = await gw.full_login(client)
    form = dict(
        grant_type="authorization_code",
        code=code,
        code_verifier=verifier,
        redirect_uri="https://client.test/cb",
    )
    real = dbmod.Database.save_token

    def fails_on_refresh(self: dbmod.Database, token: str, **kw: object) -> None:
        if kw["kind"] == "refresh":
            raise sqlite3.OperationalError("database is locked")
        real(self, token, **kw)

    monkeypatch.setattr(dbmod.Database, "save_token", fails_on_refresh)
    first = await gw.token(client, **form)
    assert first.status_code == 400 and first.json()["error"] == "invalid_request", first.text
    monkeypatch.setattr(dbmod.Database, "save_token", real)
    again = await gw.token(client, **form)
    assert again.status_code == 200, again.text


async def test_a_token_request_waits_for_a_held_lock_while_other_work_goes_on(
    gw: Harness, monkeypatch: pytest.MonkeyPatch
) -> None:
    client = await gw.register()
    tokens = await gw.tokens_for(client)
    monkeypatch.setattr(dbmod, "BUSY_TIMEOUT_MS", 300)
    with gw.db._lock:
        gw.db._conn.execute("PRAGMA busy_timeout=300")
    membership = gw.app.state.gateway.provider.membership
    real = membership.check
    other = sqlite3.connect(gw.settings.db_path, isolation_level=None)

    async def checked_then_locked(sub: str) -> object:
        outcome = await real(sub)
        other.execute("BEGIN IMMEDIATE")
        asyncio.get_running_loop().call_later(0.05, other.execute, "COMMIT")
        return outcome

    monkeypatch.setattr(membership, "check", checked_then_locked)
    try:
        r = await gw.token(client, grant_type="refresh_token", refresh_token=tokens["refresh_token"])
    finally:
        other.close()
    assert r.status_code == 200, r.text


async def test_two_refreshes_sent_at_the_same_moment_get_only_one_answer(gw: Harness) -> None:
    client = await gw.register()
    tokens = await gw.tokens_for(client)
    provider = gw.app.state.gateway.provider
    info = await provider.get_client(client["client_id"])
    one = await provider.load_refresh_token(info, tokens["refresh_token"])
    two = await provider.load_refresh_token(info, tokens["refresh_token"])
    first = await provider.exchange_refresh_token(info, one, one.scopes)
    with pytest.raises(TokenError) as refused:
        await provider.exchange_refresh_token(info, two, two.scopes)
    assert refused.value.error == "invalid_grant"
    assert (await gw.mcp(first.access_token, "tools/list")).status_code == 200


async def test_tokens_from_before_per_app_times_go_by_the_members_last_sign_in(
    tmp_path: Path, idp: FakeIdP
) -> None:
    async with running(Harness(make_settings(tmp_path, refresh_token_ttl=3600), idp)) as h:
        client = await h.register()
        tokens = await h.tokens_for(client)
        with h.db.tx() as c:
            c.execute("UPDATE tokens SET auth_time = NULL, created_at = created_at - 7200")
        r = await h.token(client, grant_type="refresh_token", refresh_token=tokens["refresh_token"])
        assert r.status_code == 200, r.text


async def test_a_retry_never_stretches_the_window_counted_from_the_first_rotation(
    gw: Harness, monkeypatch: pytest.MonkeyPatch
) -> None:
    client = await gw.register()
    tokens = await gw.tokens_for(client)

    async def refresh() -> httpx.Response:
        return await gw.token(client, grant_type="refresh_token", refresh_token=tokens["refresh_token"])

    start = auth_provider.time.time()
    clock = [start]
    monkeypatch.setattr(auth_provider.time, "time", lambda: clock[0])
    assert (await refresh()).status_code == 200
    clock[0] = start + RETRY_GRACE_SECONDS * 0.75
    assert (await refresh()).status_code == 200
    clock[0] = start + RETRY_GRACE_SECONDS * 1.5
    late = await refresh()
    assert late.status_code == 400 and late.json()["error"] == "invalid_grant"


async def test_a_token_of_a_vanished_member_is_refused_with_no_group_required(gw: Harness) -> None:
    assert gw.settings.required_group is None
    tokens = await gw.tokens_for(await gw.register())
    assert (await gw.mcp(tokens["access_token"], "tools/list")).status_code == 200
    with gw.db.tx() as c:
        c.execute("DELETE FROM users WHERE sub = ?", (SUB,))
    assert (await gw.mcp(tokens["access_token"], "tools/list")).status_code == 401


async def test_the_proposals_confirm_records_a_hold_it_showed_so_its_press_applies(stack: Stack) -> None:
    h, _a, b, theirs, pid, other = await _replacement(stack)
    await _apply_theirs(h, b, theirs, pid)
    br = Browser(h)
    try:
        await br.login()
        csrf = await br.csrf("/proposals")
        r = await br.http.post(
            "/proposals/select",
            content=f"csrf={csrf}&action=apply&pick={pid}&pick={other}&v_{pid}=1&v_{other}=1&back=/proposals",
            headers={"Content-Type": "application/x-www-form-urlencoded"},
        )
        assert r.status_code == 200, r.text
        hidden = dict(re.findall(r"name='((?:picks|[vst]_[A-Za-z0-9_-]+))' value='([^']*)'", r.text))
        assert hidden[f"s_{pid}"] == "held"
        r = await br.http.post(
            "/proposals/apply",
            data={
                **hidden,
                "csrf": csrf,
                "action": "apply",
                "shown": aged_stamp(h.settings, f"select:{SUB}"),
                "back": "/proposals",
            },
        )
        assert r.status_code == 303, r.text
        await br.http.get(r.headers["location"])
        await h.app.state.gateway.decks.batches.wait(r.headers["location"].split("/")[-1].split("?")[0], 60)
        assert h.db.get_proposal(pid, SUB)["state"] == "applied"
    finally:
        await br.aclose()


async def test_a_note_found_applied_by_a_read_back_holds_its_waiting_replacement(stack: Stack) -> None:
    h = stack.h
    await linked_user(stack)
    await _set_mode(h, "manual")
    a, _ = await _app_token(h, "Claude")
    b, _ = await _app_token(h, "ChatGPT")
    theirs = (await _propose(h, b, _add("Arcane Signet")))["proposal_id"]
    new = (await _propose(h, a, _add("Delver of Secrets"), replaces=[theirs]))["proposal_id"]
    out, release = _hang(stack.ark, method="PATCH", path="/decks/42/modifyCards")
    task = asyncio.ensure_future(press_approve(h, b, theirs))
    await asyncio.wait_for(out.wait(), 30)
    gone = _crash(stack)
    try:
        assert h.db.fail_interrupted_applies() == 1
        assert await stack.gw.decks.read_back_interrupted() == 1
        assert h.db.get_proposal(theirs, SUB)["state"] == "applied"
        assert h.db.get_proposal(new, SUB)["status"] == "held"
    finally:
        await _end(stack, task, release, gone)


async def test_a_held_change_shows_why_it_is_held_and_no_second_waiting_note(stack: Stack) -> None:
    h = stack.h
    await linked_user(stack)
    await _set_mode(h, "manual")
    a, _ = await _app_token(h, "Claude")
    base = await _propose(h, a, _add("Opt"))
    top = await _propose(h, a, _add("Delver of Secrets"), depends_on=[base["proposal_id"]])

    async def line() -> dict:
        data = structured(await call(h, a, "show_waiting_changes", {"deck_id": "42"}))
        return next(x for x in data["waiting"] if x["proposal_id"] == top["proposal_id"])

    assert (await line())["link_note"] == f"Waits for #{base['board_no']}, which is not applied."
    await call(h, a, "withdraw_proposal", {"proposal_id": base["proposal_id"], "reason": "no"})
    held = await line()
    assert held["status"] == "held" and "which was withdrawn" in held["status_reason"]
    assert not held.get("link_note"), held


def test_the_bracket_reasons_start_their_sentence_with_a_capital() -> None:
    html = stats_bracket_html({"bracket_estimate": {"bracket": 2, "basis": ["no game changers"]}})
    assert "No game changers. " in html


async def test_a_long_user_name_may_break_only_after_its_underscores(stack: Stack) -> None:
    stack.ark.users["amber_lantern_keeper"] = {"password": "pw", "id": 91, "decks": []}
    await linked_user(stack)
    b = Browser(stack.h)
    await b.login("/users/amber_lantern_keeper")
    try:
        page = (await b.http.get("/users/amber_lantern_keeper")).text
    finally:
        await b.aclose()
    h1 = re.search(r"<h1 class='uname'>(.*?)</h1>", page).group(1)
    assert h1 == "<span class='brk'>amber_<wbr>lantern_<wbr>keeper</span>"


@pytest.mark.parametrize("games", [["paper"], ["arena"], ["mtgo", "paper"], []])
def test_picking_games_alone_is_not_yet_a_search(games: list[str]) -> None:
    assert cardquery.Filters(games=games).chosen() is False
    assert cardquery.Filters(games=games, name="opt").chosen() is True


def test_every_at_rule_of_the_card_styles_is_kept_whole() -> None:
    rule = "@supports not selector(.elsewhere) { .shown { color: red } }"
    assert used_rules(rule + " .elsewhere { color: blue }", "shown") == rule


def test_card_data_travels_only_in_meta_out_of_the_models_context() -> None:
    res = with_card({"ok": True}, {"rows": ["secret-link"]})
    assert res.meta == {CARD_META_KEY: {"rows": ["secret-link"]}}
    assert res.structured_content == {"ok": True}
    assert "secret-link" not in res.content[0].text


async def test_fetched_rulings_are_held_by_the_running_app(stack: Stack) -> None:
    await linked_user(stack)
    sol = stack.sf.by_name("Sol Ring")
    stack.sf.rulings[sol["id"]] = [
        {"object": "ruling", "source": "wotc", "published_at": "2004-10-04", "comment": "Adds mana."}
    ]
    b = Browser(stack.h)
    await b.login()
    try:
        r = await b.http.get("/cards/api/rulings", params={"name": "Sol Ring"})
        assert r.status_code == 200, r.text
    finally:
        await b.aclose()
    kept = stack.gw.card_rulings.get(sol["id"])
    assert kept and kept[0]["text"] == "Adds mana."


async def _cards_page(stack: Stack, query: str = "") -> str:
    b = Browser(stack.h)
    await b.login("/cards")
    try:
        r = await b.http.get(f"/cards{query}")
        assert r.status_code == 200, r.text
        return r.text
    finally:
        await b.aclose()


async def test_without_scripts_the_card_search_is_a_plain_get_form_that_sends_everything(
    stack: Stack,
) -> None:
    page = await _cards_page(stack)
    form = next(f for f in re.findall(r"<form\b.*?</form>", page, re.S) if "cs-pick" in f)
    assert "method='get'" in form[: form.index(">")]
    assert re.search(r"<noscript><button type='submit'[^>]*>Search</button></noscript>", form)
    pickers = re.findall(r"<div class='field cs-pick' data-picker='([^']+)'.*?</div>", form, re.S)
    assert len(pickers) >= 3
    for key in pickers:
        box = re.search(rf"<input id='p-{key}'[^>]*>", form).group(0)
        assert f"name='{key}'" in box


async def test_more_filters_is_reached_through_filters_only_not_a_second_button(stack: Stack) -> None:
    page = await _cards_page(stack)
    bar = page[page.index("id='cs-count'") :]
    bar = bar[: bar.index("</form>")]
    assert "Clear filters" in bar and "More filters" not in bar
    assert "More filters" in page[: page.index("id='cs-count'")]
