from __future__ import annotations

import asyncio
import contextlib
import threading
import time
from io import BytesIO
from pathlib import Path
from typing import Any

import httpx
import pytest
from PIL import Image

from mtg_gateway.scan import art
from mtg_gateway.scan import picture as pic
from mtg_gateway.scan.scryfall import ScryfallClient
from mtg_gateway.scan.service import CardInput

from .test_scan_art import IMAGES, ORACLE, TinyScryfall, _gallery, card_image, probe_of, tiny
from .test_scan_pictures import PRINTINGS, FakeCopy, index, jpeg
from .test_scan_pictures import art as picture_art

np = pytest.importorskip("numpy")

__all__ = ["tiny"]

CURRENT = {"oracle_id": ORACLE, "scryfall_id": "id-a1", "name": "Test Card"}


def _scan(sf: TinyScryfall, image: str) -> CardInput:
    return CardInput(name="Test Card", art_hash=probe_of(sf.images[image]))


async def _close(client: ScryfallClient, index_: art.ArtIndex) -> None:
    await index_.aclose()
    await client.aclose()


async def test_one_members_builds_are_held_to_their_own_share(tiny) -> None:
    sf, db, client, idx = tiny
    idx.s.max_galleries = 20

    async def scan(member: str, oracle: str) -> str:
        art.art_owner.set(member)
        out = await idx.match(_scan(sf, "b.jpg"), {"oracle_id": oracle, "name": "x"})
        return out["art"]["status"]

    assert await asyncio.create_task(scan("ann", "card-1")) == "learning"
    assert await asyncio.create_task(scan("ann", "card-2")) == "busy"
    assert await asyncio.create_task(scan("bob", "card-3")) == "learning"
    await idx.wait_idle()
    await _close(client, idx)


async def test_art_too_close_to_another_artwork_is_not_trusted(tiny) -> None:
    sf, db, client, idx = tiny
    sf.images["b.jpg"] = card_image(1, (41, 41, 41))
    await idx.gallery(ORACLE)
    out = await idx.match(_scan(sf, "a1.jpg"), {**CURRENT, "scryfall_id": "id-unknown"})
    assert out["art"]["distance"] <= idx.s.max_distance and out["art"]["margin"] < idx.s.min_margin
    assert out["art"]["status"] == "unsure" and "id" not in out
    await _close(client, idx)


async def test_art_never_swaps_the_printing_a_set_and_number_named(tiny) -> None:
    sf, db, client, idx = tiny
    sf.cards.append({**sf.cards[2], "id": "id-a9", "set": "aaa", "collector_number": "9"})
    await idx.gallery(ORACLE)
    read = _scan(sf, "b.jpg")
    read.set_code, read.collector_number = "aaa", "1"
    out = await idx.match(read, CURRENT)
    assert out["art"]["status"] == "mismatch" and "rather than AAA 1" in out["art"]["note"]
    assert "id" not in out
    await _close(client, idx)


@pytest.mark.parametrize(("ago", "written"), [(60, False), (540, False), (660, True)])
async def test_a_scan_soon_after_another_does_not_write_the_last_use_again(
    tiny, ago: int, written: bool
) -> None:
    sf, db, client, idx = tiny
    before = int(time.time()) - ago
    _gallery(idx, ORACLE, before)
    await idx.match(_scan(sf, "b.jpg"), CURRENT)
    assert (idx._state(ORACLE)["last_used"] != before) is written
    await _close(client, idx)


@pytest.mark.parametrize(("days", "rebuilt"), [(20, False), (32, True)])
async def test_a_gallery_over_a_month_old_is_read_again_for_new_printings(
    tiny, days: int, rebuilt: bool
) -> None:
    sf, db, client, idx = tiny
    await idx.gallery(ORACLE)
    sf.images["new.jpg"] = card_image(5, (40, 40, 40))
    sf.cards.append(
        {**sf.cards[0], "id": "id-new", "illustration_id": "ill-new", "image_uris": {}}
        | {"image_uris": {"small": IMAGES + "new.jpg"}}
    )
    with db.tx() as c:
        c.execute("UPDATE scan_art_galleries SET updated_at = ?", (int(time.time()) - days * 86400,))
    assert ("id-new" in {p.id for p in await idx.gallery(ORACLE)}) is rebuilt
    await _close(client, idx)


async def test_a_build_a_restart_interrupted_is_started_again_at_once(tiny) -> None:
    sf, db, client, idx = tiny
    idx._set_state(ORACLE, "building", 3, 0)
    assert len(await idx.gallery(ORACLE)) == 3
    await _close(client, idx)


async def test_only_one_gallery_decodes_pictures_at_a_time(tiny, monkeypatch: pytest.MonkeyPatch) -> None:
    sf, db, client, idx = tiny
    lock = threading.Lock()
    busy: list[int] = []
    most: list[int] = []

    meet = threading.Barrier(2)

    def slow(data: bytes) -> bytes:
        with lock:
            busy.append(1)
            most.append(len(busy))
        with contextlib.suppress(threading.BrokenBarrierError):
            meet.wait(0.2)
        with lock:
            busy.pop()
        return b"\0" * art.ROW_BYTES

    async def printings(oracle_id: str) -> list[dict[str, Any]]:
        return [{**c, "id": f"{oracle_id}-{c['id']}"} for c in sf.cards]

    monkeypatch.setattr(art, "_hash_bytes", slow)
    monkeypatch.setattr(idx, "_printings", printings)
    idx._ensure_gallery("one", None)
    idx._ensure_gallery("two", None)
    await idx.wait_idle()
    assert len(most) == 6 and max(most) == 1
    await _close(client, idx)


async def test_a_slow_down_from_the_image_host_makes_every_art_build_wait(
    tiny, monkeypatch: pytest.MonkeyPatch
) -> None:
    sf, db, client, idx = tiny
    slow_down = httpx.AsyncClient(transport=httpx.MockTransport(lambda r: httpx.Response(429)))
    monkeypatch.setattr(idx, "http", slow_down)
    await idx.gallery(ORACLE)
    assert idx.paused_until - time.monotonic() > 50
    asked = len(sf.api_requests)
    idx._ensure_gallery("another-card", None)
    await asyncio.sleep(0.05)
    assert len(sf.api_requests) == asked
    await _close(client, idx)


async def test_a_picture_far_bigger_than_a_small_card_picture_is_not_learned(
    tiny, monkeypatch: pytest.MonkeyPatch
) -> None:
    sf, db, client, idx = tiny
    plain = sf.image

    def padded(request: httpx.Request) -> httpx.Response:
        res = plain(request)
        if request.url.path.endswith("b.jpg"):
            return httpx.Response(200, content=res.content + b"\0" * 500_000)
        return res

    monkeypatch.setattr(idx, "http", httpx.AsyncClient(transport=httpx.MockTransport(padded)))
    assert sorted(p.id for p in await idx.gallery(ORACLE)) == ["id-a1", "id-a2"]
    await _close(client, idx)


@pytest.mark.parametrize("seed", [1, 2, 3])
def test_a_small_picture_is_not_decoded_so_small_that_its_art_is_lost(seed: int) -> None:
    buf = BytesIO()
    card_image(seed, (40, 40, 40)).save(buf, "JPEG", quality=90)
    full = art.gallery_row(Image.open(BytesIO(buf.getvalue())).convert("RGB"))
    row = art._hash_bytes(buf.getvalue())
    assert row is not None
    assert art.hamming(row[: art.HASH_BYTES], full[: art.HASH_BYTES]) < 40


class _Interpreter:
    def __init__(self) -> None:
        self.given: dict[int, Any] = {}
        self.inside = 0
        self.most = 0
        self.meet = threading.Barrier(2)

    def set_tensor(self, at: int, value: Any) -> None:
        self.inside += 1
        self.most = max(self.most, self.inside)
        self.given[at] = value
        with contextlib.suppress(threading.BrokenBarrierError):
            self.meet.wait(0.2)

    def invoke(self) -> None:
        pass

    def get_tensor(self, at: int) -> Any:
        self.inside -= 1
        return np.ones((1, pic.DIM), dtype=np.float32)


def _embedder() -> tuple[pic.Embedder, _Interpreter]:
    model = pic.Embedder()
    fake = _Interpreter()
    model._it, model._in, model._out = fake, 0, 1
    return model, fake


def test_the_image_model_is_given_values_from_0_to_1() -> None:
    model, fake = _embedder()
    picture = Image.new("RGB", (40, 40), (255, 255, 255))
    picture.paste((0, 0, 0), (0, 0, 40, 20))
    model.embed(picture)
    assert fake.given[0].min() == 0.0 and fake.given[0].max() == 1.0


def test_two_threads_never_use_the_one_interpreter_at_once() -> None:
    model, fake = _embedder()
    picture = Image.new("RGB", (40, 40))
    threads = [threading.Thread(target=model.embed, args=(picture,)) for _ in range(3)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert fake.most == 1


def test_a_noisy_picture_saved_again_is_still_within_the_upload_limit() -> None:
    noise = np.random.default_rng(1).integers(0, 256, (1000, 1000, 3), dtype=np.uint8)
    assert len(pic.as_plain_jpeg(Image.fromarray(noise))) <= pic.MAX_UPLOAD


def test_an_index_one_printing_short_of_its_first_summary_is_still_searched(tmp_path: Path) -> None:
    idx = index(tmp_path)
    rng = np.random.default_rng(2)
    vectors = rng.standard_normal((pic.FIT_MIN - 1, pic.DIM)).astype(np.float32)
    idx.add_rows(
        [(f"p{i}", f"o{i}", "", "set", str(i), pic.to_int8(v)) for i, v in enumerate(vectors)],
    )
    wanted = vectors[7] / np.linalg.norm(vectors[7])
    assert [hit["id"] for hit in idx.search(wanted, k=1)] == ["p7"]
    idx.close()


async def test_the_index_takes_the_printings_a_pass_at_a_time(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(pic, "PASS", 2)
    fetched: list[int] = [0]

    class Read(FakeCopy):
        def picture_rows(self, page: int = 2000) -> Any:
            fetched.append(0)
            return super().picture_rows(page)

    def handle(req: httpx.Request) -> httpx.Response:
        fetched[-1] += 1
        return httpx.Response(200, content=jpeg(picture_art(1)))

    http = httpx.AsyncClient(transport=httpx.MockTransport(handle))
    idx = index(tmp_path, Read(), image_http=http)
    assert await idx.sync() == len(PRINTINGS)
    assert max(fetched) == 2 and sum(fetched) == len(PRINTINGS), fetched
    idx.close()


async def test_turning_the_artwork_setting_off_stops_the_fetching_at_once(tmp_path: Path) -> None:
    rows = [(f"p{i}", f"o{i}", "", "tst", str(i), 1) for i in range(20)]
    on = [True]
    asked: list[str] = []

    def handle(req: httpx.Request) -> httpx.Response:
        asked.append(str(req.url))
        on[0] = False
        return httpx.Response(200, content=jpeg(picture_art(1)))

    http = httpx.AsyncClient(transport=httpx.MockTransport(handle))
    idx = index(tmp_path, FakeCopy(rows), image_http=http, enabled=lambda: on[0])
    await idx.sync()
    assert 1 <= len(asked) <= pic.WORKERS
    idx.close()


@pytest.mark.parametrize(("padding", "learned"), [(0, 1), (600_000, 0)])
async def test_a_download_bigger_than_a_small_card_picture_is_not_one(
    tmp_path: Path, padding: int, learned: int
) -> None:
    body = jpeg(picture_art(1)) + b"\0" * padding
    http = httpx.AsyncClient(transport=httpx.MockTransport(lambda r: httpx.Response(200, content=body)))
    idx = index(tmp_path, FakeCopy(PRINTINGS[:1]), image_http=http)
    assert await idx.sync() == learned and idx.count() == learned
    idx.close()
