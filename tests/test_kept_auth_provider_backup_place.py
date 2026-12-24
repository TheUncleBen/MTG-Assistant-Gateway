from __future__ import annotations

import asyncio
import html
import logging
import os
import re
import time
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest

from mtg_gateway import backup, backup_place, binder_hub, cimd
from mtg_gateway.archidekt import ArchidektError
from mtg_gateway.auth_provider import LoginStartLimiter
from mtg_gateway.db import Database

from .conftest import FakeIdP, Harness, Stack, make_settings, running
from .test_alerts_push import _quick, stack_options
from .test_approval_modes import _set_mode
from .test_cimd import CLIENT_URL, REDIRECT, DocHost, start
from .test_decks_and_proxy import Browser, linked_user
from .test_folder_move_delete import _setup
from .test_track_a_batch import _add, _apply, _propose, _qty

__all__ = ["_quick", "stack_options"]


def test_the_sign_in_limiter_stays_small_when_flooded_with_new_networks(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(LoginStartLimiter, "MAX_TRACKED", 20)
    limiter = LoginStartLimiter()
    for i in range(200):
        assert limiter.allow(f"net-{i}", now=100.0)
    assert len(limiter._buckets) <= 21


async def test_counting_browsers_per_address_stays_small_when_flooded_with_addresses(
    tmp_path: Path, idp: FakeIdP
) -> None:
    async with running(Harness(make_settings(tmp_path), idp)) as h:
        provider = h.app.state.gateway.provider
        for i in range(5000):
            provider._note_shared_source(f"address-{i}", "browser")
        assert len(provider._source_browsers) < 2000


@pytest.mark.parametrize("change", ["withdrawn", "invalid"])
async def test_a_withdrawn_document_is_not_used_stale_when_its_host_then_goes_down(
    tmp_path: Path, idp: FakeIdP, monkeypatch: pytest.MonkeyPatch, change: str
) -> None:
    monkeypatch.setattr(cimd, "FAILURE_TTL", 0)
    docs = DocHost()
    docs.serve()
    async with running(Harness(make_settings(tmp_path), idp, cimd=docs.fetcher())) as h:
        provider = h.app.state.gateway.provider
        assert await provider.get_client(CLIENT_URL)
        h.db.mark_cimd_client_signed_in(CLIENT_URL)
        with h.db.tx() as c:
            c.execute("UPDATE cimd_clients SET expires_at = ?", (int(time.time()) - 60,))
        if change == "withdrawn":
            del docs.docs[CLIENT_URL]
        else:
            docs.serve(body={"client_id": "https://other.example/x.json"})
        assert await provider.get_client(CLIENT_URL) is None
        del docs.addresses["client.example"]
        assert await provider.get_client(CLIENT_URL) is None


async def test_a_pair_used_while_the_provider_was_asked_ends_the_refresh_retry(
    tmp_path: Path, idp: FakeIdP, monkeypatch: pytest.MonkeyPatch
) -> None:
    async with running(Harness(make_settings(tmp_path), idp)) as h:
        client = await h.register()
        first = await h.tokens_for(client)
        refresh = {"grant_type": "refresh_token", "refresh_token": first["refresh_token"]}
        second = (await h.token(client, **refresh)).json()
        provider = h.app.state.gateway.provider
        real = provider._require_member

        async def used_meanwhile(sub: str) -> None:
            assert (await h.mcp(second["access_token"], "tools/list")).status_code == 200
            await real(sub)

        monkeypatch.setattr(provider, "_require_member", used_meanwhile)
        again = await h.token(client, **refresh)
        assert again.status_code == 400 and again.json()["error"] == "invalid_grant", again.text


async def test_a_refreshing_client_stays_known_past_the_purge_window(tmp_path: Path, idp: FakeIdP) -> None:
    docs = DocHost()
    docs.serve()
    async with running(Harness(make_settings(tmp_path), idp, cimd=docs.fetcher())) as h:
        r, verifier = await start(h)
        done = await h.callback(await h.idp_leg(r))
        code = parse_qs(urlsplit(done.headers["location"]).query)["code"][0]
        form = {"client_id": CLIENT_URL, "grant_type": "authorization_code", "code": code}
        got = await h.http.post("/token", data={**form, "code_verifier": verifier, "redirect_uri": REDIRECT})
        assert got.status_code == 200, got.text
        with h.db.tx() as c:
            c.execute("UPDATE cimd_clients SET signed_in_at = 1")
        form = {"client_id": CLIENT_URL, "grant_type": "refresh_token"}
        again = await h.http.post("/token", data={**form, "refresh_token": got.json()["refresh_token"]})
        assert again.status_code == 200, again.text
        with h.db.tx() as c:
            c.execute("UPDATE cimd_clients SET expires_at = 1")
        h.db.purge_expired()
        assert h.db.cimd_client_known(CLIENT_URL)


async def test_the_log_says_what_kind_of_picture_arrived_never_its_value(
    stack: Stack, caplog: pytest.LogCaptureFixture
) -> None:
    secret = "https://pictures.example/private-picture-address.png"
    with caplog.at_level(logging.DEBUG, logger="mtg_gateway.avatars"):
        await stack.gw.provider.membership.avatars.update("user-1", {"sub": "user-1", "picture": secret})
    assert "picture claim is" in caplog.text
    assert "private-picture-address" not in "".join(
        r.getMessage() for r in caplog.records if r.name == "mtg_gateway.avatars"
    )


async def test_a_slow_picture_fetch_is_not_started_again_by_the_next_check(stack: Stack) -> None:
    avatars = stack.gw.provider.membership.avatars
    fetching, release = asyncio.Event(), asyncio.Event()
    started: list[int] = []

    async def slow() -> None:
        started.append(1)
        fetching.set()
        await release.wait()

    claims = {"mtg_picture_version": "1"}
    await avatars.update("user-9", claims, slow)
    await asyncio.wait_for(fetching.wait(), 2)
    await avatars.update("user-9", claims, slow)
    await asyncio.sleep(0.01)
    release.set()
    assert started == [1]


def test_a_backup_run_deletes_copies_older_than_the_kept_days(tmp_path: Path) -> None:
    db = Database(tmp_path / "d" / "g.sqlite")
    out = tmp_path / "b"
    out.mkdir()
    old, young = out / "mtg-gateway-old.sqlite", out / "mtg-gateway-young.sqlite"
    for path, days in ((old, 4), (young, 2)):
        path.write_bytes(b"x")
        then = time.time() - days * 86400
        os.utime(path, (then, then))
    made = backup.export_now(db, out, keep_days=3)
    db.close()
    assert not old.exists() and young.exists() and made.exists()


def test_a_link_planted_just_before_the_copy_is_opened_is_never_followed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    src = tmp_path / "mtg-gateway-x.sqlite"
    src.write_bytes(b"new backup")
    victim = tmp_path / "victim"
    victim.write_bytes(b"keep me")
    shared = tmp_path / "shared"
    real = os.open

    def planted(path: object, flags: int, *args: int) -> int:
        if Path(str(path)).parent == shared:
            os.symlink(victim, str(path))
        return real(path, flags, *args)

    monkeypatch.setattr(backup.os, "open", planted)
    with pytest.raises(OSError):
        backup.copy_backup(src, shared, keep_days=14)
    monkeypatch.undo()
    assert victim.read_bytes() == b"keep me"


async def test_a_backup_folder_deep_under_a_folder_is_found_as_being_in_the_way(stack: Stack) -> None:
    await linked_user(stack)
    ids = _setup(stack)
    decks = stack.h.app.state.gateway.decks
    deep = next(f for f in stack.ark.folders["alice"] if f["id"] == ids["backup"])
    deep["parent"] = ids["precons"]
    stack.ark.folders["alice"].sort(key=lambda f: f["id"] != ids["backup"])
    stack.h.db.record_backup_folder("user-1", ids["backup"])
    info = await decks.folders("user-1")
    assert backup_place.in_the_way(decks, "user-1", info, ids["commander"]) == ids["backup"]


async def test_a_backup_folder_rename_whose_answer_is_lost_is_still_a_backup_folder(
    stack: Stack, monkeypatch: pytest.MonkeyPatch
) -> None:
    await linked_user(stack)
    ids = _setup(stack)
    decks = stack.h.app.state.gateway.decks
    real = decks.client.mass_update

    async def lands_unanswered(token: str, items: list) -> None:
        await real(token, items)
        raise ArchidektError("unavailable", "no answer")

    monkeypatch.setattr(decks.client, "mass_update", lands_unanswered)
    with pytest.raises(Exception, match="no answer"):
        await backup_place.rename(decks, "user-1", ids["backup"], "Old copies")
    assert ids["backup"] in stack.h.db.backup_folder_ids("user-1")
    decks.folder_trees.drop("user-1")
    with pytest.raises(Exception, match="renamed on Archidekt"):
        await decks.folder_contents("user-1", ids["backup"])


async def test_a_change_that_failed_after_reaching_archidekt_stops_the_rest_of_that_deck(
    stack: Stack,
) -> None:
    h, ark = stack.h, stack.ark
    token = await linked_user(stack)
    await _set_mode(h, "manual")
    ids = [await _propose(h, token, _add(n)) for n in ("Arcane Signet", "Opt")]
    had = _qty(ark, "Opt")
    real = ark.transport.handler
    broke: list[str] = []

    def accepted_but_not_saved(req: httpx.Request) -> httpx.Response:
        if not broke and req.method == "PATCH" and req.url.path.startswith("/api/decks/42/"):
            broke.append(req.url.path)
            return httpx.Response(200, json={})
        return real(req)

    ark.transport.handler = accepted_but_not_saved
    run = await _apply(h, ids)
    assert broke and [x["proposal_id"] for x in run["failed"]] == ids[:1], run
    assert [x["proposal_id"] for x in run["not_sent"]] == ids[1:], run
    assert _qty(ark, "Opt") == had


async def test_a_lists_rename_and_delete_are_real_links_that_work_without_scripts(stack: Stack) -> None:
    await linked_user(stack)
    stack.gw.prices.create_list("user-1", "Trade binder")
    b = Browser(stack.h)
    try:
        await b.login()
        page = (await b.http.get("/binder")).text
    finally:
        await b.aclose()
    found = [html.unescape(h) for h in re.findall(r"<a href='([^']+)'", page)]
    hrefs = [h for h in found if "box=" in h and "list=" in h]
    assert len(hrefs) == 2, found
    for href, box in zip(hrefs, ("rename", "delete"), strict=True):
        url = urlsplit(href)
        query = {k: v[0] for k, v in parse_qs(url.query).items()}
        assert url.path == binder_hub.PATH and query == {"list": "Trade binder", "box": box}, href
        assert binder_hub.View(query).box == box


async def test_the_binders_sort_box_has_the_same_name_as_the_other_lists(stack: Stack) -> None:
    await linked_user(stack)
    b = Browser(stack.h)
    try:
        await b.login()
        names = {}
        for path, box in (("/binder", "bn-sort"), ("/decks", "f-order"), ("/precons", "pre-sort")):
            page = (await b.http.get(path)).text
            found = re.search(rf"<label[^>]*for='{box}'>([^<]+)</label>", page)
            assert found, path
            names[path] = found[1]
        assert set(names.values()) == {"Sort by"}, names
    finally:
        await b.aclose()
