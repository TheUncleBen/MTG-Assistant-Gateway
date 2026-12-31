from __future__ import annotations

import io
import logging
import signal
import threading
from pathlib import Path
from types import SimpleNamespace

import pytest
import uvicorn
from PIL import Image

from mtg_gateway import account_hub, account_lists, backup
from mtg_gateway import app as app_module
from mtg_gateway import decks as decks_mod
from mtg_gateway.__main__ import main
from mtg_gateway.notify import TopicRedactor

from .conftest import AUTO_PROXY, COLLECTION, FakeIdP, Harness, Stack, make_settings, open_stack, running
from .test_account_lists import _apply, _propose
from .test_admin import _with_admin, admin_browser
from .test_approval_modes import _set_mode
from .test_backup_and_config import _write_secrets
from .test_binder_release3 import _seed
from .test_browse_collection import linked
from .test_decks_and_proxy import Browser, call, linked_user, mcp_token, structured
from .test_navigation_speed import NAV, _linked
from .test_notify_app import OPTIONS, Stream, _member

SUB = "user-1"


@pytest.fixture
def _logging_put_back():
    names = ("httpx", "httpcore")
    before = [logging.getLogger(n).level for n in names]
    yield
    for name, level in zip(names, before, strict=True):
        logging.getLogger(name).setLevel(level)
    log = logging.getLogger("httpx")
    for f in [f for f in log.filters if isinstance(f, TopicRedactor)]:
        log.removeFilter(f)


def _serve(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> list[uvicorn.Server]:
    _write_secrets(tmp_path, monkeypatch)
    servers: list[uvicorn.Server] = []
    monkeypatch.setattr(uvicorn.Server, "run", lambda self, sockets=None: servers.append(self))
    return servers


@pytest.mark.usefixtures("_logging_put_back")
def test_a_stop_gives_a_running_request_longer_than_it_waits_for_a_deck_apply(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    servers = _serve(monkeypatch, tmp_path)
    app = SimpleNamespace(
        state=SimpleNamespace(
            gateway=SimpleNamespace(settings=SimpleNamespace(log_level="INFO"), notifier=None)
        )
    )
    monkeypatch.setattr(app_module, "create_app", lambda _settings: app)
    assert main([]) == 0
    assert servers[0].config.timeout_graceful_shutdown > decks_mod.APPLY_WAIT_SECONDS


@pytest.mark.parametrize("stack_options", [OPTIONS])
@pytest.mark.usefixtures("_logging_put_back")
async def test_the_stop_signal_ends_the_apps_notification_streams_at_once(
    stack: Stack, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    b, key = await _member(stack)
    try:
        servers = _serve(monkeypatch, tmp_path)
        monkeypatch.setattr(app_module, "create_app", lambda _settings: stack.h.app)
        assert main([]) == 0
        stream = await Stream(stack, key).start()
        assert stack.gw.notifier.streams(key) == 1
        servers[0].handle_exit(signal.SIGTERM, None)
        assert await stream.ended()
        assert servers[0].should_exit and stack.gw.notifier.streams(key) == 0
    finally:
        await b.aclose()


async def test_a_row_only_the_app_can_answer_stays_hidden_until_it_does(
    stack: Stack, monkeypatch: pytest.MonkeyPatch
) -> None:
    row = ("App line", "swap", "", "", "", "lineState", (("on", "Connected"),))
    monkeypatch.setattr(account_hub, "groups", lambda csrf, *, admin, app: [(0, "This app", [row])])
    b = Browser(stack.h)
    await b.login("/account")
    try:
        page = (await b.http.get("/account", headers=NAV)).text
        opened = page.split("<div class='yrow' data-native-state='lineState'", 1)[1].split(">", 1)[0]
        assert " hidden" in opened, opened
    finally:
        await b.aclose()


async def test_a_new_colour_tag_without_a_colour_gets_archidekts_own_default(stack: Stack) -> None:
    token = await linked_user(stack)
    await _set_mode(stack.h, "auto")
    p = await _propose(stack.h, token, "color_tags", [{"op": "create", "name": "Trade soon"}])
    assert (await _apply(stack.h, token, p))["state"] == "applied"
    (tag,) = [t for t in stack.ark.account.tags["alice"] if t["name"] == "Trade soon"]
    assert tag["color"].lower() == "#fa890d", tag


def test_a_second_picture_waits_until_the_first_is_decoded(monkeypatch: pytest.MonkeyPatch) -> None:
    buf = io.BytesIO()
    Image.new("RGB", (50, 70), "white").save(buf, "PNG")
    raw = buf.getvalue()
    inside, release = threading.Event(), threading.Event()
    opened: list[str] = []
    real = Image.open

    def slow_open(*args: object, **kwargs: object):
        opened.append(threading.current_thread().name)
        inside.set()
        release.wait(5)
        return real(*args, **kwargs)

    monkeypatch.setattr(Image, "open", slow_open)
    first = threading.Thread(target=account_lists.redraw_picture, args=(raw,), name="first")
    second = threading.Thread(target=account_lists.redraw_picture, args=(raw,), name="second")
    first.start()
    try:
        assert inside.wait(5)
        second.start()
        second.join(0.1)
        assert set(opened) == {"first"}
    finally:
        release.set()
        first.join(5)
        if second.ident is not None:
            second.join(5)
    assert set(opened) == {"first", "second"}


@pytest.mark.parametrize("stack_options", [COLLECTION])
async def test_a_binder_clear_is_marked_as_destroying_for_whoever_reads_its_rows(stack: Stack) -> None:
    _seed(stack, 2)
    b = await linked(stack)
    await b.aclose()
    token = await mcp_token(stack.h)
    p = structured(await call(stack.h, token, "propose_collection_changes", {"clear": True}))
    assert p["ok"], p
    assert [r.get("destructive") for r in p["rows"]] == [True], p["rows"]


async def test_a_contest_summary_past_the_gateways_own_limit_is_refused(stack: Stack) -> None:
    token = await linked_user(stack)
    out = structured(
        await call(
            stack.h,
            token,
            "propose_account_action",
            {"action": "contest_enter", "deck_id": "42", "contest": "1", "summary": "a" * 20_000},
        )
    )
    assert out["ok"] is False and "summary" in out["message"] and "characters" in out["message"], out


@pytest.mark.parametrize(
    ("cache", "event", "detail"),
    [
        ("deck_lists", "deck_bookmarked", {"deck_id": "42"}),
        ("folder_trees", "folder_created", {"folder_id": 5}),
    ],
)
async def test_a_failed_lookup_made_only_for_words_never_breaks_the_activity_page(
    stack: Stack, monkeypatch: pytest.MonkeyPatch, cache: str, event: str, detail: dict
) -> None:
    b = await _linked(stack)
    try:
        stack.h.db.audit(event, sub=SUB, client_id="__browser__", detail=detail)
        asked: list[str] = []

        def broken(sub: str, *_args: object) -> None:
            asked.append(sub)
            raise RuntimeError("cache")

        monkeypatch.setattr(getattr(stack.gw.decks, cache), "last", broken)
        r = await b.http.get("/activity", headers=NAV)
        assert asked and r.status_code == 200
    finally:
        await b.aclose()


async def test_a_vote_on_another_members_deck_is_never_called_gone(stack: Stack) -> None:
    b = await _linked(stack)
    try:
        assert (await b.http.get("/decks", headers=NAV)).status_code == 200
        stack.h.db.audit("deck_voted", sub=SUB, client_id="__browser__", detail={"deck_id": "1101"})
        theirs = (await b.http.get("/activity", headers=NAV)).text
        assert "/decks/1101" in theirs and "class='gone'" not in theirs
        stack.h.db.audit("snapshot_created", sub=SUB, client_id="__browser__", detail={"deck_id": "1102"})
        assert "class='gone'" in (await b.http.get("/activity", headers=NAV)).text
    finally:
        await b.aclose()


@pytest.fixture
async def admin_gw(tmp_path: Path, idp: FakeIdP, request: pytest.FixtureRequest):
    over = getattr(request, "param", {})
    settings = make_settings(tmp_path, required_group="mtg-users", admin_group="mtg-admins", **over)
    async with running(_with_admin(Harness(settings, idp))) as h:
        yield h


async def _overview(h: Harness) -> str:
    b = await admin_browser(h)
    try:
        r = await b.http.get("/admin", headers=NAV)
        assert r.status_code == 200
        return r.text
    finally:
        await b.aclose()


def _system_row(page: str, label: str) -> str:
    return page.split("id='system'", 1)[1].split(label, 1)[1][:200]


async def test_after_a_restart_the_newest_backup_file_still_dates_the_last_backup(
    admin_gw: Harness, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(backup, "last_run", {})
    assert "No backup yet" in _system_row(await _overview(admin_gw), "Newest backup")
    folder = admin_gw.settings.backup_dir
    backup.export_now(admin_gw.db, folder, 14)
    monkeypatch.setattr(backup, "last_run", {})
    row = _system_row(await _overview(admin_gw), "Newest backup")
    assert "none yet" not in row.split("Newest backup copy")[0], row


@pytest.mark.parametrize("admin_gw", [{"backup_dir": None}], indirect=True)
async def test_backups_switched_off_are_said_without_a_variable_name(admin_gw: Harness) -> None:
    row = _system_row(await _overview(admin_gw), "Newest backup").split("Newest backup copy")[0]
    assert "Off" in row and "MTG_" not in row, row


async def test_a_research_service_never_checked_is_not_reported_as_down(tmp_path: Path, idp: FakeIdP) -> None:
    options = AUTO_PROXY.but(settings={"required_group": "mtg-users", "admin_group": "mtg-admins"})
    async with open_stack(tmp_path, idp, options) as st:
        _with_admin(st.h)
        assert st.gw.mf_proxy.last_health[0] == 0
        row = _system_row(await _overview(st.h), "Research service (Mystic Forge)").split("Test engine")[0]
        assert "not checked yet" in row.lower() and "not answering" not in row.lower(), row


async def test_a_card_model_never_changed_says_so_in_words(admin_gw: Harness) -> None:
    admin_gw.db.put_card_model("opt", "Opt", '{"effects":[]}', "user-9", 100)
    b = await admin_browser(admin_gw)
    try:
        page = (await b.http.get("/admin/models", headers=NAV)).text
        cell = page.split("<span class='sm-hide'>")[-1].split("<span class='md-hide muted'>")[0]
        assert "Not changed" in cell, cell
    finally:
        await b.aclose()


async def test_the_alerts_list_still_shows_when_its_waiting_rows_cannot_be_read(
    stack: Stack, monkeypatch: pytest.MonkeyPatch
) -> None:
    b = await _linked(stack)
    try:
        stack.h.db.add_gateway_alert(SUB, "account", "A title", "Still readable", "/account", keep=50)
        asked: list[str] = []

        def broken(sub: str) -> None:
            asked.append(sub)
            raise RuntimeError("database")

        monkeypatch.setattr(stack.gw.decks, "waiting_by_deck", broken)
        r = await b.http.get("/notifications", headers=NAV)
        assert asked and r.status_code == 200 and "Still readable" in r.text
    finally:
        await b.aclose()
