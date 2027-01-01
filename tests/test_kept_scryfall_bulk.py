from __future__ import annotations

import asyncio
import gzip
import json
import threading
import time
import uuid
from io import BytesIO
from pathlib import Path
from typing import Any

import httpx
import pytest
from PIL import Image, ImageFile

from mtg_gateway import dbwait
from mtg_gateway.db import Database
from mtg_gateway.scan import bulk, picture
from mtg_gateway.scan import names as names_mod
from mtg_gateway.scan.art import art_owner
from mtg_gateway.scan.bulk import PrintingsCopy
from mtg_gateway.scan.names import NameCatalog
from mtg_gateway.scan.scryfall import ScryfallClient, ScryfallError, browse_row
from mtg_gateway.scan.service import CardInput, ScanService

from .conftest import FakeIdP, StackOptions, open_stack
from .fake_scryfall import FakeScryfall
from .test_decks_and_proxy import Browser, call, mcp_token
from .test_printings_copy import AESI, FILE, _gz, _offer, _service
from .test_scan_art import ORACLE, _galleries, _gallery, probe_of, tiny
from .test_scan_pictures import TinyEmbedder

__all__ = ["tiny"]

SCAN = StackOptions(settings={}, archidekt=None, scryfall=True)
FILLER = [f"Filler Card {n}" for n in range(1000)]


def _client(handler: Any) -> ScryfallClient:
    return ScryfallClient(
        "https://scryfall.test",
        min_interval=0.0,
        http=httpx.AsyncClient(transport=httpx.MockTransport(handler)),
    )


async def test_every_match_threshold_comes_from_the_gateways_scan_settings(
    tmp_path: Path, idp: FakeIdP
) -> None:
    chosen = {
        "fuzzy_min_similarity": 0.71,
        "fuzzy_confident_similarity": 0.91,
        "ambiguity_margin": 0.07,
        "auto_add_confidence": 66.0,
        "foil_star_ink_ratio": 0.19,
        "glare_ratio": 0.18,
        "min_ocr_confidence": 44.0,
    }
    options = SCAN.but(settings={f"scan_{k}": v for k, v in chosen.items()})
    async with open_stack(tmp_path, idp, options) as st:
        got = {k: getattr(st.gw.scan.t, k) for k in chosen}
    assert got == chosen


async def test_a_gallery_still_being_built_is_never_pruned_however_stale(tiny: Any) -> None:
    sf, _db, client, index = tiny
    current = {"oracle_id": ORACLE, "scryfall_id": "id-a1", "name": "Test Card"}
    out = await index.match(CardInput(name="Test Card", art_hash=probe_of(sf.images["b.jpg"])), current)
    assert out["art"]["status"] == "learning"
    long_ago = int(time.time()) - (index.s.gallery_idle_days + 1) * 86400
    _gallery(index, ORACLE, long_ago)
    _gallery(index, "idle", long_ago)
    assert index.prune() == 1
    assert set(_galleries(index)) == {ORACLE}
    await index.wait_idle()
    await index.aclose()
    await client.aclose()


def _extra(sf: FakeScryfall, name: str, layout: str) -> dict[str, Any]:
    return {**sf.cards[0], "id": str(uuid.uuid4()), "oracle_id": str(uuid.uuid4()), "name": name} | {
        "layout": layout
    }


async def _built(tmp_path: Path) -> PrintingsCopy:
    sf = FakeScryfall()
    extra = [
        _extra(sf, "Zyx Painting // Zyx Painting", "art_series"),
        _extra(sf, "Zyx Goblin Token", "token"),
    ]
    _offer(sf, _gz([*sf.cards, *extra]))
    copy = _service(sf, tmp_path).copy
    assert await copy.refresh() is True
    return copy


async def test_an_art_card_is_no_card_to_look_a_name_up_by(tmp_path: Path) -> None:
    copy = await _built(tmp_path)
    assert await copy.oracle_of("zyx goblin token") is not None
    assert await copy.oracle_of("zyx painting") is None


async def test_the_copys_name_list_leaves_out_what_scryfalls_catalog_leaves_out(tmp_path: Path) -> None:
    copy = await _built(tmp_path)
    names = copy.card_names_now()
    assert "Aesi, Tyrant of Gyre Strait" in names
    assert [n for n in names if n.startswith("Zyx")] == []


class _StopAfterTheLastLine(threading.Event):
    def __init__(self, lines: int) -> None:
        super().__init__()
        self.left = lines

    def is_set(self) -> bool:
        self.left -= 1
        return self.left < 0


def test_a_copy_stopped_once_it_was_read_is_never_put_in_place(tmp_path: Path) -> None:
    cards = FakeScryfall().cards
    gz = tmp_path / "cards.gz"
    gz.write_bytes(_gz(cards))
    out = tmp_path / "copy.db"
    out.write_bytes(b"the old copy")
    with pytest.raises(bulk.Stopped):
        bulk.build(gz, out, {}, stop=_StopAfterTheLastLine(len(cards)), min_printings=1)
    assert out.read_bytes() == b"the old copy"
    assert sorted(p.name for p in tmp_path.iterdir()) == ["cards.gz", "copy.db"]


class _Slept(Exception):
    pass


async def _first_wait(monkeypatch: pytest.MonkeyPatch, loop: Any) -> float:
    async def sleep(seconds: float, *args: Any) -> None:
        raise _Slept(seconds)

    with monkeypatch.context() as m:
        m.setattr(asyncio, "sleep", sleep)
        with pytest.raises(_Slept) as slept:
            await loop()
    return slept.value.args[0]


async def test_the_first_look_for_new_printings_waits_until_the_start_is_over(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    sf = FakeScryfall()
    _offer(sf, _gz(sf.cards))
    copy = _service(sf, tmp_path).copy
    assert await _first_wait(monkeypatch, copy.loop) > 0
    assert sf.bulk_requests == []


async def test_picture_indexing_waits_past_the_start_and_past_the_printings_copys_look(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    copy = PrintingsCopy(tmp_path, lambda: None)
    index = picture.PictureIndex(tmp_path, copy, embedder=TinyEmbedder())
    looks = await _first_wait(monkeypatch, copy.loop)
    indexes = await _first_wait(monkeypatch, index.loop)
    assert indexes > looks > 0, (indexes, looks)
    await index.aclose()


async def test_the_printings_file_is_never_fetched_from_a_host_that_is_not_scryfalls(
    tmp_path: Path,
) -> None:
    sf = FakeScryfall()
    _offer(sf, _gz(sf.cards))
    sf.bulk_index[1]["jsonl_download_uri"] = f"https://files.elsewhere.example{FILE}"
    copy = _service(sf, tmp_path).copy
    assert await copy.refresh() is False
    assert [u for u in sf.bulk_requests if "elsewhere" in u] == []
    assert copy.as_of is None


def _sending(sf: FakeScryfall, body: bytes, headers: dict[str, str]) -> ScryfallClient:
    def handle(request: httpx.Request) -> httpx.Response:
        if request.url.path == FILE:

            async def pieces() -> Any:
                yield body

            return httpx.Response(200, content=pieces(), headers=headers)
        return sf.handle(request)

    return _client(handle)


async def test_a_file_sent_with_a_content_encoding_is_not_measured_against_the_bytes_sent(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    sf = FakeScryfall()
    inner = _gz(sf.cards)
    outer = gzip.compress(inner, 0)
    assert len(outer) != len(inner)
    _offer(sf, inner)
    service = _service(sf, tmp_path)
    monkeypatch.setattr(
        service,
        "scryfall",
        _sending(sf, outer, {"content-encoding": "gzip", "content-length": str(len(outer))}),
    )
    assert await service.copy.refresh() is True


async def test_a_transfer_cut_short_is_retried_sooner_than_a_damaged_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    sf = FakeScryfall()
    body = _gz(sf.cards)
    _offer(sf, body)
    service = _service(sf, tmp_path)
    monkeypatch.setattr(
        service, "scryfall", _sending(sf, body[: len(body) // 2], {"content-length": str(len(body))})
    )
    assert await service.copy.refresh() is False
    wait = json.loads(service.copy.next_path.read_text())["next_try"] - time.time()
    assert 0 < wait < bulk.RETRY_AFTER_BAD_FILE / 2, wait


def test_punctuation_does_not_order_the_suggested_names() -> None:
    catalog = NameCatalog(lambda: None)
    catalog.set_names(["Kill Switch", "Kill! Maim! Burn!"])
    assert catalog.suggest("kill") == ["Kill! Maim! Burn!", "Kill Switch"]


async def test_the_name_catalog_asks_the_scryfall_client_the_service_has_now(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    first, second = FakeScryfall(), FakeScryfall()
    second.catalog = ["Zyx Replacement Card", *FILLER]
    service = ScanService(Database(":memory:"), _client(first.handle))
    monkeypatch.setattr(service, "scryfall", _client(second.handle))
    assert await service.names.load() is True
    assert service.names.suggest("zyx") == ["Zyx Replacement Card"]


async def test_a_failed_catalog_download_is_retried_only_after_ten_minutes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    clock = {"now": 5000.0}

    class Clock:
        monotonic = staticmethod(lambda: clock["now"])

    asked: list[float] = []

    class Down:
        async def catalog_card_names(self) -> list[str]:
            asked.append(clock["now"])
            raise ScryfallError("unavailable", "down")

    monkeypatch.setattr(names_mod, "time", Clock)
    catalog = NameCatalog(lambda: Down())
    assert await catalog.ready(1.0) is False
    for later in (60, 9 * 60):
        clock["now"] = 5000.0 + later
        assert await catalog.ready(1.0) is False
    assert asked == [5000.0]
    clock["now"] = 5000.0 + 11 * 60
    await catalog.ready(1.0)
    assert len(asked) == 2


def _png(side: int) -> bytes:
    out = BytesIO()
    Image.new("L", (side, side)).save(out, "PNG")
    return out.getvalue()


def test_an_oversized_picture_is_refused_from_its_header_without_being_decoded(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    decoded: list[tuple[int, int]] = []
    real = ImageFile.ImageFile.load

    def load(self: Any) -> Any:
        decoded.append(self.size)
        return real(self)

    small, huge = _png(64), _png(2500)
    monkeypatch.setattr(ImageFile.ImageFile, "load", load)
    assert picture.decode_picture(huge) is None
    assert decoded == []
    assert picture.decode_picture(small) is not None
    assert (64, 64) in decoded


def test_a_supplied_embedder_is_enabled_where_the_model_cannot_run(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(picture, "runtime_available", lambda: False)
    copy = PrintingsCopy(tmp_path, lambda: None)
    assert picture.PictureIndex(tmp_path, copy).enabled is False
    assert picture.PictureIndex(tmp_path, copy, embedder=TinyEmbedder()).enabled is True


async def test_a_member_name_cannot_close_the_scan_pages_settings_script(
    tmp_path: Path, idp: FakeIdP
) -> None:
    name = "a</script><b>b"
    async with open_stack(tmp_path, idp, SCAN) as st:
        b = Browser(st.h)
        await b.login("/scan")
        try:
            with st.gw.db.tx() as c:
                c.execute("UPDATE users SET preferred_username = ?", (name,))
            page = (await b.http.get("/scan")).text
        finally:
            await b.aclose()
    block = page.split("<script id='scan-config' type='application/json'>", 1)[1].split("</script>", 1)[0]
    assert json.loads(block)["user"] == name


def test_a_two_faced_card_carries_the_picture_id_of_its_front_face() -> None:
    card = {
        "id": "p1",
        "name": "Front // Back",
        "card_faces": [{"name": "Front", "illustration_id": "ill-front"}, {"name": "Back"}],
    }
    assert browse_row(card)["illustration_id"] == "ill-front"


def _searching(asked: list[str]) -> ScryfallClient:
    def handle(request: httpx.Request) -> httpx.Response:
        asked.append(request.url.params["q"])
        return httpx.Response(200, json={"object": "list", "has_more": False, "data": []})

    return _client(handle)


async def _browse_and_return(client_method: Any, keys: list[str], asked: list[str]) -> tuple[int, int]:
    for key in keys:
        await client_method(key)
    before = len(asked)
    await client_method(keys[-1])
    newest = len(asked) - before
    await client_method(keys[0])
    return newest, len(asked) - before - newest


async def test_browsing_a_hundred_cards_printings_does_not_keep_them_all_in_memory() -> None:
    asked: list[str] = []
    client = _searching(asked)
    keys = [str(uuid.UUID(int=n + 1)) for n in range(100)]
    assert await _browse_and_return(client.prints, keys, asked) == (0, 1)


async def test_paging_through_sixty_searches_does_not_keep_them_all_in_memory() -> None:
    asked: list[str] = []
    client = _searching(asked)
    keys = [f"set:s{n}" for n in range(60)]
    assert await _browse_and_return(client.search, keys, asked) == (0, 1)


class _LockedDb:
    def __init__(self) -> None:
        self.free = False
        self.waited_in: list[int] = []

    def write_free(self) -> bool:
        return self.free

    def wait_write_free(self, limit: float) -> bool:
        self.waited_in.append(threading.get_ident())
        self.free = True
        return True


async def test_a_background_jobs_lookup_waits_for_a_locked_database_off_the_event_loop() -> None:
    sf = FakeScryfall()
    client = _client(sf.handle)
    db = _LockedDb()
    with dbwait.job(db):
        await client.named("Sol Ring")
    assert db.free and len(db.waited_in) == 1
    assert db.waited_in[0] != threading.get_ident()


@pytest.mark.parametrize("kind", [None, "ambiguous"])
async def test_an_unknown_name_is_told_in_the_gateways_words_not_scryfalls(kind: str | None) -> None:
    def handle(request: httpx.Request) -> httpx.Response:
        body = {"object": "error", "type": kind, "details": "No cards found matching that, says upstream"}
        return httpx.Response(404, json=body)

    with pytest.raises(ScryfallError) as refused:
        await _client(handle).named("Blorth")
    assert "Blorth" in str(refused.value) and "upstream" not in str(refused.value)


async def test_an_answer_that_is_not_a_404_is_never_remembered_as_an_unknown_name() -> None:
    sf = FakeScryfall()
    broken = [True]

    def handle(request: httpx.Request) -> httpx.Response:
        if broken.pop() if broken else False:
            return httpx.Response(400, json={"object": "error", "details": "bad"})
        return sf.handle(request)

    client = _client(handle)
    with pytest.raises(ScryfallError) as failed:
        await client.named("Sol Ring")
    assert failed.value.kind == "unavailable"
    assert (await client.named("Sol Ring"))["name"] == "Sol Ring"


async def test_the_cheapest_printing_is_looked_for_on_every_page_of_the_search() -> None:
    pages = {"1": ("dear", True), "2": ("cheap", False)}

    def handle(request: httpx.Request) -> httpx.Response:
        pid, more = pages[request.url.params.get("page", "1")]
        card = {"object": "card", "id": pid, "oracle_id": AESI, "name": "Aesi"}
        return httpx.Response(200, json={"object": "list", "has_more": more, "data": [card]})

    out = await _client(handle).printings_of([AESI])
    assert [c["id"] for c in out[AESI]] == ["dear", "cheap"]


async def test_a_card_is_never_cached_under_another_cards_name() -> None:
    sf = FakeScryfall()
    ring = next(c for c in sf.cards if c["name"] == "Sol Ring")
    sent: list[list[dict[str, str]]] = []

    def handle(request: httpx.Request) -> httpx.Response:
        sent.append(json.loads(request.content)["identifiers"])
        return httpx.Response(200, json={"object": "list", "not_found": [], "data": [ring]})

    client = _client(handle)
    await client.collection([{"name": "Arcane Signet"}, {"name": "Sol Ring"}], cached=True)
    await client.collection([{"name": "Arcane Signet"}], cached=True)
    assert sent[-1] == [{"name": "Arcane Signet"}] and len(sent) == 2, sent


async def test_a_line_with_no_card_name_is_named_back_not_dropped(tmp_path: Path, idp: FakeIdP) -> None:
    async with open_stack(tmp_path, idp, SCAN) as st:
        token = await mcp_token(st.h)
        out = await call(st.h, token, "resolve_cards", {"text": "1 Sol Ring\n[Ramp pieces]\n"})
    assert out["structuredContent"]["unread_lines"] == ["[Ramp pieces]"], out


async def _extra_lookups_for_garbage(count: int) -> int:
    sf = FakeScryfall()
    sf.catalog = [*(f"Zxqv{i} Blorth" for i in range(count)), *FILLER]
    service = ScanService(Database(":memory:"), _client(sf.handle))
    await service.resolve([CardInput(name=f"Zxqv{i} Bl0rth") for i in range(count)])
    return sum(1 for _method, url in sf.requests if "/cards/named" in url) - count


async def test_recovery_lookups_stop_at_a_cap_however_many_names_are_garbage() -> None:
    fewer = await _extra_lookups_for_garbage(70)
    more = await _extra_lookups_for_garbage(100)
    assert 0 < fewer and more == fewer, (fewer, more)


async def test_gallery_builds_a_lookup_starts_count_against_the_member_who_asked() -> None:
    owners: list[str | None] = []

    async def matcher(inp: CardInput, card: dict[str, Any]) -> None:
        owners.append(art_owner.get())

    sf = FakeScryfall()
    service = ScanService(Database(":memory:"), _client(sf.handle), art_matcher=matcher)
    await service.resolve([CardInput(name="Sol Ring", art_hash="0" * 256)], owner="member-7")
    assert owners == ["member-7"] and art_owner.get() is None


async def test_waiting_for_the_name_catalog_never_outlasts_the_calls_time() -> None:
    release = asyncio.Event()
    sf = FakeScryfall()

    async def handle(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/catalog/card-names":
            await release.wait()
        return sf.handle(request)

    service = ScanService(Database(":memory:"), _client(handle), call_seconds=0.05)
    try:
        out = await asyncio.wait_for(service.resolve([CardInput(name="Zxqv Blorth")]), 3)
    finally:
        release.set()
        service.names.close()
    assert [r.status for r in out] == ["deferred"]
