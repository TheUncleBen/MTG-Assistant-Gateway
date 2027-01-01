from __future__ import annotations

import asyncio
import base64
import logging
import random
import re
import uuid
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import httpx
import pytest

from mtg_gateway import card_models, report_page, report_view, running_view
from mtg_gateway.db import Database
from mtg_gateway.decks import DeckError
from mtg_gateway.mf_proxy import BUSY_PREFIX
from mtg_gateway.reports import ReportService
from mtg_gateway.scan import art, picture
from mtg_gateway.scan.bulk import PrintingsCopy
from mtg_gateway.scan.scryfall import ScryfallClient, summarize
from mtg_gateway.scan.service import CardInput

from .fake_scryfall import FakeScryfall
from .test_card_models import FakeMF
from .test_forge import FakeArchidekt, FakeForge, _Decks, _ran, parse_deck
from .test_printings_copy import _gz, _many, _offer, _service
from .test_report_page import forge_enough_games
from .test_report_view import report
from .test_scan_art import ORACLE, tiny
from .test_scan_pictures import index


def _db(tmp_path: Path, *subs: str) -> Database:
    db = Database(tmp_path / "t.sqlite")
    for sub in subs or ("alice",):
        db.upsert_user(sub, email=None, name=None, preferred_username=None, groups=[])
    return db


def test_play_more_games_is_the_only_orange_button_on_a_report_whose_deck_changed() -> None:
    r = report(forge={**forge_enough_games(), "more_games": 4}, status="complete")
    r["stats"] = {**r["stats"], "price_total": 1.0, "game_changers": []}
    changes = report_page.deck_changes_html(
        r,
        [{"name": "Old Card", "quantity": 1}],
        None,
        csrf="c",
        diff={"added": [{"name": "Opt", "quantity": 1}], "removed": []},
    )
    assert "<button type='submit'" in changes
    page = report_page.report_page_html(r, stats_html="", csrf="c", changes_html=changes)
    orange = re.findall(
        r"<(?:button|a)\b[^>]*class=['\"][^'\"]*btn[- ]primary[^'\"]*['\"][^>]*>(.*?)</(?:button|a)>",
        page,
        re.S,
    )
    assert len(orange) == 1 and "more games" in orange[0], orange


def test_the_report_read_most_recently_is_not_parsed_again_however_many_came_before(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    parsed: list[str] = []
    real = report_view.plain_words

    def counting(text: str) -> str:
        parsed.append(text)
        return real(text)

    monkeypatch.setattr(report_view, "plain_words", counting)
    blocks = [{"ok": True, "text": f"# Kept server cache block {i}\n"} for i in range(200)]
    for block in blocks:
        report_view.parse_goldfish(block)
    before = len(parsed)
    report_view.parse_goldfish(blocks[-1])
    assert len(parsed) == before
    report_view.parse_goldfish(blocks[0])
    assert len(parsed) > before


def test_the_copied_request_asks_for_models_from_the_exact_card_text_only() -> None:
    asked = report_view.ask_prompt("Deck", "https://decks.test/1", [{"name": "Opt"}])
    assert "only from the card's exact Oracle text" in asked and "never from memory" in asked, asked


def test_no_forge_report_or_export_promises_that_a_seed_replays_its_games() -> None:
    r = report(forge=forge_enough_games(), status="complete")
    r["stats"] = {**r["stats"], "price_total": 1.0, "game_changers": []}
    shown = [report_page.report_page_html(r, stats_html=""), report_view.report_markdown(r)]
    for text in shown:
        said = [s for s in re.split(r"(?<=[.!?])\s+|<[^>]+>|\n", text) if re.search(r"replay|same games", s)]
        assert said and all("does not always replay" in s for s in said), said


async def test_a_report_still_running_when_its_member_deletes_their_data_is_not_written_back(
    tmp_path: Path,
) -> None:
    db = _db(tmp_path)

    class DeletedMidRun(_Decks):
        async def get_any_deck(self, sub: str | None, ref: str) -> Any:
            deck = await super().get_any_deck(sub, ref)
            db.delete_member_data("alice")
            return deck

    reports = ReportService(db, DeletedMidRun(), None)
    with pytest.raises(DeckError, match="nothing was kept"):
        await reports.run("alice", "42")
    with db.tx() as c:
        assert c.execute("SELECT COUNT(*) FROM reports").fetchone()[0] == 0


async def test_a_report_is_still_made_when_the_settings_store_cannot_be_read(tmp_path: Path) -> None:
    class Unreadable:
        def get(self, key: str) -> int:
            raise RuntimeError("settings store is unreadable")

    decks = _Decks()
    decks.live = Unreadable()
    fake = FakeForge()
    reports = ReportService(_db(tmp_path), decks, None, forge=fake.client(), forge_games=4)
    out = await _ran(reports, "alice", "42", games=300, options={"seed": 7})
    assert out["forge"]["state"] == "running" and fake.started[0]["games"] == 4, out["forge"]
    reports.delete("alice", out["report_id"])
    await asyncio.gather(*reports._forge_cancels)


class GarbledStarts(FakeForge):
    def handler(self, request: httpx.Request) -> httpx.Response:
        if request.url.path == "/jobs" and request.method == "POST":
            return httpx.Response(200, json=["not", "a", "job"])
        return super().handler(request)


@pytest.mark.parametrize("section", ["forge", "forge_solo"])
async def test_a_garbled_forge_reply_to_a_start_leaves_the_report_saying_the_run_failed(
    tmp_path: Path, section: str
) -> None:
    fake = GarbledStarts()
    fake.solo = True
    reports = ReportService(_db(tmp_path), _Decks(), None, forge=fake.client(), forge_games=4)
    out = await _ran(reports, "alice", "42", games=300, options={"seed": 7})
    assert out[section]["state"] == "failed", out[section]
    assert out[section]["error"] == "Forge gave an unexpected answer."


class CancelAnswersGarbage(FakeForge):
    def handler(self, request: httpx.Request) -> httpx.Response:
        if request.method == "DELETE":
            return httpx.Response(400, json=["already", "gone"])
        return super().handler(request)


async def test_a_cancel_that_fails_for_a_job_already_gone_is_only_logged(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    fake = CancelAnswersGarbage()
    reports = ReportService(_db(tmp_path), _Decks(), None, forge=fake.client(), forge_games=4)
    out = await _ran(reports, "alice", "42", games=300, options={"seed": 1})
    job = out["forge"]["job_id"]
    with caplog.at_level(logging.INFO):
        reports.delete("alice", out["report_id"])
        ended = await asyncio.gather(*reports._forge_cancels, return_exceptions=True)
    assert ended == [None]
    assert f"cancelling Forge job {job}" in caplog.text
    fake.finish(job, [1])


async def test_one_run_that_cannot_be_refreshed_does_not_stop_the_others(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    asked_bad: list[int] = []
    second_round = asyncio.Event()
    broken: list[str] = []

    class OneBadJob(FakeForge):
        def handler(self, request: httpx.Request) -> httpx.Response:
            if broken and request.method == "GET" and request.url.path == f"/jobs/{broken[0]}":
                asked_bad.append(1)
                if len(asked_bad) > 1:
                    second_round.set()
                return httpx.Response(200, json={"state": "running", "results": 5})
            return super().handler(request)

    fake = OneBadJob()
    reports = ReportService(_db(tmp_path, "alice", "bob"), _Decks(), None, forge=fake.client(), forge_games=1)
    reports.forge_interval = 0.01
    bad = await _ran(reports, "alice", "42", games=300, options={"seed": 1})
    good = await _ran(reports, "bob", "42", games=300, options={"seed": 2})
    fake.finish(good["forge"]["job_id"], [1])
    broken.append(bad["forge"]["job_id"])
    task = reports._forge_task
    assert task is not None
    waiting = asyncio.ensure_future(second_round.wait())
    try:
        with caplog.at_level(logging.CRITICAL):
            await asyncio.wait({task, waiting}, timeout=30, return_when=asyncio.FIRST_COMPLETED)
        assert second_round.is_set()
        assert reports.get("bob", good["report_id"])["forge"]["state"] == "done"
    finally:
        task.cancel()
        waiting.cancel()
        await asyncio.gather(task, waiting, return_exceptions=True)


class ResearchCapAtPreflight(FakeMF):
    async def call(self, tool: str, args: dict[str, Any], **kw: Any) -> Any:
        if tool != "goldfish_annotate":
            return await super().call(tool, args, **kw)
        busy = SimpleNamespace(type="text", text=f"{BUSY_PREFIX} research cap reached")
        return SimpleNamespace(is_error=True, content=[busy], structured_content=None, meta=None)


async def test_a_research_cap_hit_while_checking_models_does_not_fail_the_finished_run(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(card_models, "SWITCHED_ON", True)
    deck = parse_deck(FakeArchidekt().decks[42])
    name = next(c.name for c in deck.cards if c.name != "Plains")
    reports = ReportService(_db(tmp_path), _Decks(), ResearchCapAtPreflight())
    out = await reports.run("alice", "42", options={"annotations": [{"name": name, "inert": True}]})
    assert out["goldfish"]["ok"] is True, out["goldfish"]
    assert out["report_id"] and reports.get("alice", out["report_id"])["goldfish"]["ok"] is True


def _running(number: int, text: str) -> dict[str, Any]:
    return {"report_id": f"rep_{number}", "step": {"text": text, "elapsed_text": "2 minutes so far"}}


def test_the_live_mark_names_every_report_it_speaks_for() -> None:
    both = running_view.deck_notice_html([_running(1, "Playing game 2 of 4"), _running(2, "Waiting")], "42")
    ids = re.search(r"data-ids='([^']*)'", both)
    assert ids and ids.group(1).split() == ["rep_1", "rep_2"], both


@pytest.mark.parametrize(
    ("step", "said"),
    [
        ("Playing game 2 of 4.", "Test running: playing game 2 of 4."),
        ("Forge is playing game 2 of 4.", "Test running: Forge is playing game 2 of 4."),
    ],
)
def test_the_step_reads_on_in_lower_case_after_test_running_unless_it_is_a_name(step: str, said: str) -> None:
    assert said in re.sub("<[^>]+>", "", running_view.deck_notice_html([_running(1, step)], "42"))


def test_a_screen_reader_is_told_each_new_step_politely() -> None:
    mark = running_view.deck_notice_html([_running(1, "Playing game 2 of 4")], "42")
    live = re.search(r"<(\w+) role='status'>(.*?)</\1>", mark)
    assert live and "playing game 2 of 4" in live.group(2) and "so far" not in live.group(2), mark


def test_the_mark_for_ended_tests_is_not_live_so_the_page_stops_asking() -> None:
    assert "data-running-live" in running_view.deck_notice_html([_running(1, "Waiting")], "42")
    ended = running_view.deck_done_html([{"report_id": "rep_1", "status": "complete"}])
    assert "<b>Test finished</b>." in ended and "data-running-live" not in ended, ended


__all__ = ["tiny"]

Image = pytest.importorskip("PIL.Image")


def _detailed_card(seed: int) -> Any:
    rng = random.Random(seed)
    small = Image.new("RGB", (40, 56))
    small.putdata([(rng.randrange(256), rng.randrange(256), rng.randrange(256)) for _ in range(40 * 56)])
    return small.resize((488, 680), Image.Resampling.BILINEAR)


@pytest.mark.parametrize("shift", [-0.04, 0.02])
def test_a_crop_sitting_4_percent_high_or_2_low_matches_almost_as_well_as_a_straight_one(
    shift: float,
) -> None:
    card = _detailed_card(1)
    off = round(card.height * shift)
    crop = card.crop((0, off, card.width, card.height + off))
    assert art.row_distance(art.art_hash(crop), art.gallery_row(card)) < 50


async def test_a_learned_printing_reads_like_a_fresh_one_from_scryfall(tiny: Any) -> None:
    sf, _db, client, gallery = tiny
    for card in sf.cards:
        card.update(
            finishes=["nonfoil", "foil"],
            frame="2015",
            legalities={"commander": "legal"},
            card_faces=[{"name": "Test Card", "mana_cost": "{1}"}],
        )
    rows = await gallery.gallery(ORACLE)
    fresh = {c["id"]: summarize(c) for c in sf.cards}
    assert {p.id: summarize(p.card) for p in rows} == fresh
    await gallery.aclose()
    await client.aclose()


@pytest.mark.parametrize(("bits", "status"), [(340, "matched"), (405, "unsure")])
async def test_a_picture_as_far_off_as_a_glare_hit_can_be_is_not_picked(
    tiny: Any, bits: int, status: str
) -> None:
    _sf, _db, client, gallery = tiny
    rows = {p.id: p for p in await gallery.gallery(ORACLE)}
    true_hash = int.from_bytes(rows["id-b"].hashes[: art.HASH_BYTES], "big")
    for bit in random.Random(5).sample(range(art.HASH_BYTES * 8), bits):
        true_hash ^= 1 << bit
    probe = base64.b64encode(true_hash.to_bytes(art.HASH_BYTES, "big")).decode()
    current = {"oracle_id": ORACLE, "scryfall_id": "id-a1", "name": "Test Card"}
    out = await gallery.match(CardInput(name="Test Card", art_hash=probe), current)
    said = out["art"]
    assert bits - 40 <= said["distance"] <= bits and said["margin"] >= 40, said
    assert said["status"] == status, said
    await gallery.aclose()
    await client.aclose()


async def test_a_file_with_a_tenth_of_the_printings_never_becomes_the_copy(tmp_path: Path) -> None:
    sf = FakeScryfall()
    _offer(sf, _gz(_many(sf, 12_000)))
    service = _service(sf, tmp_path)
    service.copy = PrintingsCopy(tmp_path, lambda: service.scryfall)
    assert await service.copy.refresh() is False
    assert sf.bulk_requests and service.copy.as_of is None


async def test_an_art_card_is_never_in_the_picture_index(tmp_path: Path) -> None:
    sf = FakeScryfall()
    base = next(c for c in sf.cards if c.get("image_uris") and c.get("layout") == "normal")
    real = {**base, "id": str(uuid.uuid4()), "digital": False, "games": ["paper"]}
    art_card = {**real, "id": str(uuid.uuid4()), "layout": "art_series"}
    _offer(sf, _gz([real, art_card]))
    service = _service(sf, tmp_path)
    assert await service.copy.refresh()
    assert [row[0] for row in service.copy.picture_rows()] == [real["id"]]


def test_only_the_art_box_of_a_card_is_compared_so_its_frame_and_text_do_not_count() -> None:
    def card(frame: int, shade: int) -> Any:
        im = Image.new("RGB", (488, 680), (shade, 0, 0))
        for outside in ((0, 0, 488, 70), (0, 390, 488, 680), (0, 0, 33, 680), (455, 0, 488, 680)):
            im.paste((frame, frame, frame), outside)
        return im

    assert picture.art_crop(card(10, 200)).tobytes() == picture.art_crop(card(240, 200)).tobytes()
    assert picture.art_crop(card(10, 200)).tobytes() != picture.art_crop(card(10, 90)).tobytes()


async def test_the_picture_indexing_loop_tries_again_after_any_failed_round(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.setattr(picture, "START_DELAY", 0)
    monkeypatch.setattr(picture, "CHECK_EVERY", 0)
    idx = index(tmp_path)
    again = asyncio.Event()
    rounds: list[int] = []

    async def sync() -> int:
        rounds.append(1)
        if len(rounds) > 1:
            again.set()
            await asyncio.Event().wait()
        raise RuntimeError("not an error anyone planned for")

    monkeypatch.setattr(idx, "sync", sync)
    with caplog.at_level(logging.CRITICAL):
        task = asyncio.ensure_future(idx.loop())
        waiting = asyncio.ensure_future(again.wait())
        try:
            await asyncio.wait({task, waiting}, timeout=30, return_when=asyncio.FIRST_COMPLETED)
            assert again.is_set() and not task.done()
        finally:
            task.cancel()
            waiting.cancel()
            await asyncio.gather(task, waiting, return_exceptions=True)
            idx.close()


async def test_the_printing_pages_reach_past_the_thousand_printings_of_a_basic_land() -> None:
    sf = FakeScryfall()
    base = next(c for c in sf.cards if c.get("oracle_id"))
    oracle = base["oracle_id"]
    sf.cards = []
    sf.extra_cards = [{**base, "id": str(uuid.uuid4())} for _ in range(1100)]
    lookup = ScryfallClient("https://scryfall.test", min_interval=0.0, http=sf.client())
    lookup.lookup_interval = 0.0
    seen, page, more = 0, 1, True
    while more:
        out = await lookup.prints(oracle, page=page)
        seen, page, more = seen + len(out["cards"]), page + 1, out["has_more"]
    assert seen == 1100
    await lookup.aclose()
