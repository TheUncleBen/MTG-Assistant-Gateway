from __future__ import annotations

import asyncio
import base64
import contextlib
import dataclasses
import functools
import json
import logging
import re
import secrets
import time
import zlib
from collections.abc import Awaitable, Callable
from typing import Any

from . import card_models, dbwait, deck_stats, refusals
from . import forge as forge_module
from .archidekt import Deck, DeckCard
from .db import Database, _like
from .decklist import DecklistError, ListCard, front_faces, parse_decklist, to_text
from .decks import (
    ADMIN_CLIENT,
    BROWSER_CLIENT,
    DeckError,
    DeckService,
    _clean_deck_id,
    actor_label,
    current_client,
    deck_to_text,
)
from .digits import is_digits
from .forge import (
    FINAL_STATES,
    GIVE_UP_SECONDS,
    SOLO_TOO_OLD,
    ForgeClient,
    ForgeError,
    bracket_parts,
    refresh,
    start_run,
    start_solo_run,
    summarise,
)
from .mf_proxy import FULL_REPORT, MysticForgeProxy, busy_retry_after, is_busy
from .report_view import (
    PREFLIGHT_ONLY,
    RESEARCH_FAILED,
    compared_numbers,
    coverage,
    forge_enough,
    goldfish_settings,
    kept_models,
    parse_goldfish,
    speed_numbers,
)
from .theme import plural

logger = logging.getLogger(__name__)

SCHEMA = """
CREATE TABLE IF NOT EXISTS reports (
    id TEXT PRIMARY KEY,
    owner_sub TEXT NOT NULL,
    deck_id TEXT NOT NULL,
    deck_name TEXT NOT NULL,
    fingerprint TEXT NOT NULL,
    taken_at INTEGER NOT NULL,
    stats_json TEXT NOT NULL,
    goldfish_json TEXT,
    validation_json TEXT,
    notes TEXT
);
CREATE INDEX IF NOT EXISTS reports_owner ON reports(owner_sub, taken_at);
CREATE INDEX IF NOT EXISTS reports_deck ON reports(owner_sub, deck_id, taken_at);
"""

MAX_REPORTS_PER_USER = 200
_OWN_DECK = "json_extract(stats_json, '$._run.source') IS NULL"
SOURCE_LIST = "Pasted list"
SOURCE_COMPARE = "Comparison"
MAX_GAMES = 2000
DEFAULT_GAMES = 300
TREND_KEYS = (
    "card_count",
    "average_mana_value",
    "land_count",
    "price_total",
    "salt_total",
)
TREND_METRICS = (
    ("average_mana_value", "Average mana value", ""),
    ("land_count", "Lands", ""),
    ("price_total", "Deck price", "$"),
    ("salt_total", "Salt total", ""),
    ("commander_cast_median_turn", "Commander cast (median turn)", "turn"),
    ("kill_median_turn", "Lethal damage dealt (median turn, when dealt)", "turn"),
    ("kill_pct", "Games dealing lethal damage by the last turn played", "%"),
)
TREND_LIMIT = 60
MAX_FORGE_WAITING = 2
RUN_KEY = "_run"
NOT_SHOWN = frozenset(
    {"start", "engine", "engine_copies", "unanswered_since", "deck_text", "played", "earlier", "previous"}
)
MAX_REPORT_FORGE_GAMES = 50
FORGE_NOT_ASKED = "Forge was not asked for this report (solo test only)."
FORGE_CONSTRUCTED = (
    "Forge plays Commander games against Commander precons only, so it does not run a 60-card deck."
)
FORGE_NO_COMMANDER = (
    "Forge plays Commander games against Commander precons only, and this deck has no commander in "
    "its Commander category, so Forge does not run it."
)
SOLO_BUDGET_SECONDS = 270
SOLO_MIN_GAME_SECONDS = 30
SOLO_GIVE_UP_SECONDS = 3600
SOLO_START_SECONDS = 600
SOLO_NOT_STARTED = "The Forge solo test did not start. Run the report again."
SOLO_WAITED_TOO_LONG = (
    "This Forge solo test waited its turn for four hours and was given up. Run the test again later."
)
SOLO_BUSY = "Forge's queue was full, so this report has no Forge solo test. Run the report again later."
FORGE_BUSY_GAVE_UP = (
    "Forge stayed busy with other runs for four hours, so this run was given up. Run the report again later."
)
RESEARCH_STOPPED = (
    "The gateway restarted while the solo test ran, so this report has none. Run the test again."
)
REPORT_GONE = "This report was deleted while it ran, so nothing was kept."
STOPPED_BY_MEMBER = "You stopped this test. Games that had finished are kept."
MORE_STOPPED = "You stopped the extra games before they started."
STOP_DROPS = frozenset({"start", "waiting", "starting", "engine_busy", "busy_since", "retry_after"})
FORGE_START_BROKE = "Something went wrong while handing this run to Forge. Run the report again."


class _Flight:
    def __init__(self) -> None:
        self.lock = asyncio.Lock()
        self.users = 0
        self.finished = 0
        self.report_id: str | None = None
        self.stored: asyncio.Future[str | None] | None = None
        self.joined = False


class PairHold:
    def __init__(self) -> None:
        self.left = 2


class ReportService:
    def __init__(
        self,
        db: Database,
        decks: DeckService,
        mf: MysticForgeProxy | None,
        *,
        min_interval: int = 600,
        forge: ForgeClient | None = None,
        forge_games: int = 4,
    ):
        self.db = db
        self.decks = decks
        self.mf = mf
        self.models = card_models.KeptModels(db)
        self.forge = forge
        self._forge_games = forge_games
        self.forge_interval = 3.0
        self._forge_task: asyncio.Task[None] | None = None
        self._forge_cancels: set[asyncio.Task[None]] = set()
        self._launching: dict[str, asyncio.Task[None]] = {}
        self._quiet: set[str] = set()
        self._forge_start_lock = asyncio.Lock()
        self._solo_locks: dict[str, asyncio.Lock] = {}
        self._pair_holds: dict[str, list[PairHold]] = {}
        self.min_interval = min_interval
        self.on_finished: Any = None
        self._runs: dict[tuple[str, str], _Flight] = {}
        with db.tx() as c:
            for stmt in SCHEMA.split(";"):
                if stmt.strip():
                    c.execute(stmt)
            if "created_by_client" not in {r["name"] for r in c.execute("PRAGMA table_info(reports)")}:
                c.execute("ALTER TABLE reports ADD COLUMN created_by_client TEXT")
            if "forge_json" not in {r["name"] for r in c.execute("PRAGMA table_info(reports)")}:
                c.execute("ALTER TABLE reports ADD COLUMN forge_json TEXT")
                c.execute("ALTER TABLE reports ADD COLUMN forge_state TEXT")
            c.execute(
                "CREATE INDEX IF NOT EXISTS reports_forge ON reports(forge_state) "
                "WHERE forge_state IS NOT NULL"
            )
            if "forge_solo_json" not in {r["name"] for r in c.execute("PRAGMA table_info(reports)")}:
                c.execute("ALTER TABLE reports ADD COLUMN forge_solo_json TEXT")
                c.execute("ALTER TABLE reports ADD COLUMN forge_solo_state TEXT")
            c.execute(
                "CREATE INDEX IF NOT EXISTS reports_forge_solo ON reports(forge_solo_state) "
                "WHERE forge_solo_state IS NOT NULL"
            )
            if "research_state" not in {r["name"] for r in c.execute("PRAGMA table_info(reports)")}:
                c.execute("ALTER TABLE reports ADD COLUMN research_state TEXT")
            if "tested_list" not in {r["name"] for r in c.execute("PRAGMA table_info(reports)")}:
                c.execute("ALTER TABLE reports ADD COLUMN tested_list TEXT")
                c.execute("ALTER TABLE reports ADD COLUMN paired_json TEXT")
            stopped = json.dumps(
                {"tool": "goldfish_run", "ok": False, "error": True, "note": RESEARCH_STOPPED}
            )
            c.execute(
                "UPDATE reports SET goldfish_json = COALESCE(goldfish_json, ?), research_state = NULL "
                "WHERE research_state = 'running'",
                (stopped,),
            )
        self._background: set[asyncio.Task[Any]] = set()

    async def run(
        self,
        sub: str,
        deck_ref: str,
        *,
        simulate: bool = True,
        games: int = DEFAULT_GAMES,
        options: dict[str, Any] | None = None,
        forge: bool | None = None,
        deck: Deck | None = None,
        snapshot_id: str | None = None,
        same_opponents_as: str | None = None,
        pair_with: str | Deck | None = None,
        pair_hold: PairHold | None = None,
        on_stored: Callable[[str], None] | None = None,
    ) -> dict[str, Any]:
        if not isinstance(games, int) or isinstance(games, bool) or games < 10 or games > MAX_GAMES:
            raise DeckError("invalid", f"games must be an integer from 10 to {MAX_GAMES}.")
        options = sim_options(options)
        if same_opponents_as is not None and pair_with is not None:
            raise DeckError("invalid", BOTH_PAIRINGS)
        shared = self._share_from(sub, same_opponents_as) if same_opponents_as is not None else None
        key = (sub, f"snapshot:{snapshot_id}" if snapshot_id else _clean_deck_id(deck_ref))
        flight = self._runs.setdefault(key, _Flight())
        flight.users += 1
        seen = flight.finished
        try:
            going = flight.stored
            if (
                on_stored is not None
                and going is not None
                and not options
                and shared is None
                and pair_with is None
            ):
                flight.joined = True
                rid = await asyncio.shield(going)
                if rid is not None:
                    out = self.get(sub, rid)
                    out["reused"] = True
                    return out
            async with flight.lock:
                if flight.finished > seen and flight.report_id and shared is None and pair_with is None:
                    out = self.get(sub, flight.report_id)
                    if _succeeded(
                        {"goldfish_json": out.get("goldfish"), "validation_json": out.get("validation")}
                    ):
                        out["reused"] = True
                        return out
                stored: asyncio.Future[str | None] = asyncio.get_running_loop().create_future()
                flight.stored = stored

                def mark(rid: str) -> None:
                    if not stored.done():
                        stored.set_result(rid)
                    if on_stored is not None:
                        on_stored(rid)

                try:
                    out = await self._run(
                        sub,
                        deck_ref,
                        simulate=simulate,
                        games=games,
                        options=options,
                        forge=simulate if forge is None else bool(forge),
                        deck=deck,
                        snapshot_id=snapshot_id,
                        shared=shared,
                        pair_with=pair_with,
                        pair_hold=pair_hold,
                        on_stored=mark,
                        background=on_stored is not None,
                        joined=lambda: flight.joined,
                    )
                finally:
                    if not stored.done():
                        stored.set_result(None)
                    if flight.stored is stored:
                        flight.stored = None
                flight.report_id = out["report_id"]
                flight.finished += 1
                return out
        finally:
            flight.users -= 1
            if flight.users <= 0:
                self._runs.pop(key, None)

    async def run_text(
        self,
        sub: str,
        text: str,
        *,
        simulate: bool = True,
        games: int = DEFAULT_GAMES,
        options: dict[str, Any] | None = None,
        forge: bool | None = None,
        on_stored: Callable[[str], None] | None = None,
    ) -> dict[str, Any]:
        if not isinstance(games, int) or isinstance(games, bool) or games < 10 or games > MAX_GAMES:
            raise DeckError("invalid", f"games must be an integer from 10 to {MAX_GAMES}.")
        try:
            cards = parse_decklist(text)
        except DecklistError as exc:
            raise DeckError("invalid", f"Deck list could not be read: {refusals.sentence(exc)}") from exc
        stats = deck_stats.compute_from_text(cards)
        commander = (stats.get("commanders") or [None])[0]
        name = f"{SOURCE_LIST} ({_front_face(commander)})" if commander else SOURCE_LIST
        out = await self.run_source(
            sub,
            list_deck(cards, name),
            stats=stats,
            source={"kind": "list", "label": SOURCE_LIST},
            simulate=simulate,
            games=games,
            options=options,
            forge=forge,
            on_stored=on_stored,
        )
        out["decklist_text"] = to_text(cards)
        return out

    async def run_source(
        self,
        sub: str,
        deck: Deck,
        *,
        source: dict[str, Any] | None,
        stats: dict[str, Any] | None = None,
        simulate: bool = True,
        games: int = DEFAULT_GAMES,
        options: dict[str, Any] | None = None,
        forge: bool | None = None,
        goldfish: dict[str, Any] | None = None,
        on_stored: Callable[[str], None] | None = None,
        paired_with: Deck | None = None,
        ab_with: tuple[str, str, tuple[str, str]] | None = None,
        pair_with: Deck | None = None,
        same_opponents_as: str | None = None,
        pair_hold: PairHold | None = None,
    ) -> dict[str, Any]:
        if not isinstance(games, int) or isinstance(games, bool) or games < 10 or games > MAX_GAMES:
            raise DeckError("invalid", f"games must be an integer from 10 to {MAX_GAMES}.")
        if same_opponents_as is not None and pair_with is not None:
            raise DeckError("invalid", BOTH_PAIRINGS)
        shared = self._share_from(sub, same_opponents_as) if same_opponents_as is not None else None
        out = await self._run(
            sub,
            deck.id,
            simulate=simulate,
            games=games,
            options=sim_options(options),
            forge=simulate if forge is None else bool(forge),
            deck=deck,
            stats=stats,
            source=source,
            goldfish=goldfish,
            on_stored=on_stored,
            background=on_stored is not None,
            paired_with=paired_with,
            ab_with=ab_with,
            shared=shared,
            pair_with=pair_with,
            pair_hold=pair_hold,
        )
        out["stored"] = True
        return out

    async def run_proposal(
        self,
        sub: str,
        proposal_id: str,
        *,
        simulate: bool = True,
        games: int = DEFAULT_GAMES,
        options: dict[str, Any] | None = None,
        forge: bool | None = None,
        on_stored: Callable[[str], None] | None = None,
    ) -> dict[str, Any]:
        row = self.db.get_proposal(str(proposal_id or "").strip(), sub)
        if row is None:
            raise DeckError("not_found", "No such proposal for your account.")
        state = str(row.get("state") or "")
        waiting = state == "pending" and (row.get("expires_at") or 0) >= time.time()
        if state in ("applying", "failed"):
            raise DeckError("invalid", PROPOSAL_APPLYING if state == "applying" else PROPOSAL_PART_APPLIED)
        if state == "applied":
            deck, stats, now = await self.applied_deck(sub, row)
            suffix = " (applied)"
        else:
            deck, stats, now = await self.proposal_deck(sub, row)
            suffix = "" if waiting else " (not applied)"
        no = row.get("board_no")
        label = (
            (f"Proposal #{no}" if no else "Proposal") + f" for “{row.get('deck_name') or deck.name}”" + suffix
        )
        source = {
            "kind": "proposal",
            "label": label,
            "proposal_id": row["id"],
            **({"board_no": no} if no else {}),
        }
        return await self.run_source(
            sub,
            deck,
            source=source,
            stats=stats,
            simulate=simulate,
            games=games,
            options=options,
            forge=forge,
            on_stored=on_stored,
            paired_with=now if simulate else None,
        )

    async def applied_deck(
        self, sub: str, row: dict[str, Any]
    ) -> tuple[Deck, dict[str, Any] | None, Deck | None]:
        if (row.get("kind") or "edit") != "edit":
            return await self.proposal_deck(sub, row)
        from .archidekt import parse_deck
        from .decks import stored_changes

        result = row.get("result") if isinstance(row.get("result"), dict) else {}
        snap = self.db.get_snapshot(str(result.get("snapshot_id") or ""), sub) if result else None
        if not snap or not isinstance(snap.get("deck"), dict):
            raise DeckError("invalid", PROPOSAL_APPLIED_GONE)
        before = parse_deck(snap["deck"])
        return deck_after(before, stored_changes(row["changes"])), None, before

    async def proposal_deck(
        self, sub: str, row: dict[str, Any]
    ) -> tuple[Deck, dict[str, Any] | None, Deck | None]:
        kind = row.get("kind") or "edit"
        if kind == "edit":
            from .decks import stored_changes

            deck = await self.decks.get_any_deck(sub, str(row["deck_id"]))
            return deck_after(deck, stored_changes(row["changes"])), None, deck
        if kind == "create_deck":
            changes = row.get("changes") if isinstance(row.get("changes"), dict) else {}
            cards = [
                ListCard(
                    quantity=int(e.get("quantity") or 1),
                    name=str(e.get("name") or ""),
                    categories=[str(c) for c in e.get("categories") or []],
                    zone="main" if e.get("in_deck", True) else "side",
                )
                for e in changes.get("cards") or []
                if isinstance(e, dict) and e.get("name")
            ]
            name = str(changes.get("name") or row.get("deck_name") or "New deck")
            return list_deck(cards, name), deck_stats.compute_from_text(cards), None
        raise DeckError("invalid", PROPOSAL_NOT_A_LIST)

    async def _run(
        self,
        sub: str,
        deck_ref: str,
        *,
        simulate: bool,
        games: int,
        options: dict[str, Any],
        forge: bool = True,
        deck: Deck | None = None,
        snapshot_id: str | None = None,
        shared: dict[str, Any] | None = None,
        pair_with: str | Deck | None = None,
        pair_hold: PairHold | None = None,
        stats: dict[str, Any] | None = None,
        source: dict[str, Any] | None = None,
        goldfish: dict[str, Any] | None = None,
        on_stored: Callable[[str], None] | None = None,
        background: bool = False,
        paired_with: Deck | None = None,
        ab_with: tuple[str, str, tuple[str, str]] | None = None,
        joined: Callable[[], bool] | None = None,
    ) -> dict[str, Any]:
        if deck is None:
            deck = await self.decks.get_any_deck(sub, deck_ref)
        latest = self._latest(sub, deck.id) if source is None else None
        now = int(time.time())
        if (
            not options
            and shared is None
            and pair_with is None
            and latest is not None
            and deck.fingerprint_is(latest["fingerprint"])
            and now - int(latest["taken_at"]) < self.min_interval
            and _succeeded(latest)
            and latest.get("research_state") is None
            and not (simulate and self.mf is not None and latest.get("goldfish_json") is None)
            and not (forge and self.forge is not None and _forge_not_asked(latest.get("forge_json")))
            and not (
                forge
                and simulate
                and self.forge is not None
                and latest.get("run_mode") in SIM_MODES
                and latest.get("forge_solo_state") not in ("queued", "running", "done")
            )
        ):
            out = self.get(sub, latest["id"])
            out["reused"] = True
            return out
        stats = deck_stats.compute(deck) if stats is None else stats
        mode = sim_mode(stats)
        plays_forge = self.forge is not None and forge and mode == "commander"
        if pair_with is not None and not plays_forge:
            raise DeckError("invalid", PAIR_NO_FORGE)
        other = await self.pair_deck(sub, pair_with) if pair_with is not None else None
        if source is None and (other is not None or shared is not None):
            with_name = other.name if other is not None else str((shared or {}).get("deck_name") or "")
            source = {
                "kind": "pair",
                "label": f"Head to head with “{with_name}”" if with_name else PAIR_LABEL,
                "with": with_name,
                **({"with_report": shared["report_id"]} if shared else {}),
            }
        validation: dict[str, Any] | None = None
        paired: dict[str, Any] | None = None
        if goldfish is not None:
            simulate = False
        if ab_with is not None:
            simulate = False
        researching = self.mf is not None and goldfish is None
        rid = "rep_" + secrets.token_urlsafe(9)
        compare_of = self._compare_claim(sub, shared) if forge and mode == "commander" else None
        stored_stats = {
            **stats,
            RUN_KEY: {
                "mode": mode if mode in SIM_MODES else None,
                "simulate": bool(simulate),
                "forge": bool(forge),
                "games": games if simulate else None,
                "seed": options.get("seed"),
                **({"forge_seed": options["forge_seed"]} if "forge_seed" in options else {}),
                "until_turn": options.get("until_turn"),
                **({"snapshot_id": snapshot_id} if snapshot_id else {}),
                **({"compare_of": compare_of} if compare_of else {}),
                **({"source": source} if source else {}),
            },
        }
        with self.db.tx() as c:
            stored = c.execute(
                "INSERT INTO reports (id, owner_sub, deck_id, deck_name, fingerprint, taken_at, stats_json, "
                "goldfish_json, validation_json, created_by_client, research_state, tested_list) "
                "SELECT ?,?,?,?,?,?,?,?,?,?,?,? "
                "WHERE EXISTS (SELECT 1 FROM users WHERE sub = ?)",
                (
                    rid,
                    sub,
                    deck.id,
                    deck.name,
                    deck.fingerprint(),
                    now,
                    json.dumps(stored_stats),
                    json.dumps(goldfish) if goldfish is not None else None,
                    None,
                    current_client.get(),
                    "running" if researching else None,
                    pack_rows(tested_rows(deck)),
                    sub,
                ),
            ).rowcount
            if not stored:
                raise DeckError(
                    "not_found", "Your gateway data was deleted while the report ran; nothing was kept."
                )
            keep = (
                "owner_sub = ? AND id NOT IN (SELECT id FROM reports WHERE owner_sub = ? ORDER BY "
                f"id = ? DESC, json_extract(stats_json, '$.{RUN_KEY}.source') IS NULL DESC, "
                "taken_at DESC, rowid DESC LIMIT ?)"
            )
            limit = (sub, sub, rid, MAX_REPORTS_PER_USER)
            pruned = c.execute(
                f"SELECT forge_json, forge_solo_json FROM reports WHERE {keep} AND "
                "(forge_json IS NOT NULL OR forge_solo_json IS NOT NULL)",
                limit,
            )
            pruned_forge = [
                json.loads(r[column]) for r in pruned.fetchall() for column in (0, 1) if r[column]
            ]
            c.execute(f"DELETE FROM reports WHERE {keep}", limit)
        for section in pruned_forge:
            self._cancel_forge(section)
        if on_stored is not None:
            on_stored(rid)
        if researching:
            try:
                if ab_with is not None:
                    goldfish = await self.ab(
                        sub,
                        ab_with[0],
                        ab_with[1],
                        games=games,
                        options=_ab_options(options),
                        modes=ab_with[2],
                    )
                    goldfish = goldfish or {"tool": "goldfish_ab", "ok": False, "text": RESEARCH_FAILED}
                else:
                    validation, goldfish, paired = await self._research(
                        sub,
                        deck,
                        stats,
                        mode,
                        simulate,
                        games,
                        options,
                        keep=source is None or source.get("kind") == "pair",
                        paired_with=paired_with,
                    )
            except BaseException as exc:
                kept = background or (joined is not None and joined() and isinstance(exc, Exception))
                if not kept:
                    self._drop(sub, rid)
                    raise
                if not isinstance(exc, Exception):
                    raise
                if not isinstance(exc, DeckError):
                    logger.exception("The research part of report %s failed", rid)
                note = str(exc) if isinstance(exc, DeckError) else RESEARCH_FAILED
                sim = simulate or ab_with is not None
                tool = (
                    "goldfish_ab"
                    if ab_with is not None
                    else "goldfish_run"
                    if simulate
                    else "validate_decklist"
                )
                failed = {"tool": tool, "ok": False, "error": True, "note": note}
                self._research_done(sub, rid, failed if sim else None, None if sim else failed, None)
                self._created(sub, rid, deck, source)
                if not background:
                    raise
                return self.get(sub, rid)
        plays_solo = self.forge is not None and forge and simulate and mode in SIM_MODES
        solo_start = {
            "text": deck_to_text(deck),
            "name": deck.name,
            "seed": options.get("seed"),
            "partner": shared.get("report_id") if shared else None,
        }
        solo_mark = (
            {"state": "queued", "started_at": int(time.time()), "start": solo_start} if plays_solo else None
        )
        if researching or solo_mark is not None:
            self._research_done(sub, rid, goldfish, validation, solo_mark, paired)
        self._created(sub, rid, deck, source)
        launch = self._claim_precon_part(
            sub, rid, deck, stats, mode, games, options, forge, shared, other, pair_hold
        )
        solo = None
        if plays_solo:
            solo = (solo_start["text"], solo_start["name"], solo_start["seed"], solo_start["partner"])
        if launch is not None or solo is not None:
            self._launch(rid, lambda: self._start_forge_parts(sub, rid, launch, solo))
        return self.get(sub, rid)

    async def _research(
        self,
        sub: str,
        deck: Deck,
        stats: dict[str, Any],
        mode: str,
        simulate: bool,
        games: int,
        options: dict[str, Any],
        *,
        keep: bool,
        paired_with: Deck | None = None,
    ) -> tuple[dict[str, Any] | None, dict[str, Any] | None, dict[str, Any] | None]:
        validation: dict[str, Any] | None = None
        goldfish: dict[str, Any] | None = None
        paired: dict[str, Any] | None = None
        text = front_faces(deck_to_text(deck))
        commander = _front_face((stats.get("commanders") or [None])[0])
        if mode != "constructed":
            validation = await self._mf(sub, "validate_decklist", {"decklist": text, "commander": commander})
        if simulate and mode not in SIM_MODES:
            goldfish = {"tool": "goldfish_run", "ok": False, "text": mode, "refused": True}
        elif simulate:
            played = [c for c in deck.cards if deck.in_deck(c)]
            names = [c.name for c in played]
            goldfish = await self._solo_test(sub, text, games, options, mode, names, keep=keep)
            _commander_aside(goldfish, commander)
            _keep_quantities(goldfish, text)
            _stored_note(goldfish)
            mana = sorted(
                {_front_face(c.name) or c.name for c in played if deck_stats.is_land(c) or c.mana_production}
            )
            if mana:
                goldfish["mana_cards"] = mana
            if paired_with is not None:
                paired = await self._paired(sub, text, paired_with, games, options, mode)
        return validation, goldfish, paired

    async def _paired(
        self, sub: str, text: str, now: Deck, games: int, options: dict[str, Any], mode: str
    ) -> dict[str, Any]:
        now_text = front_faces(deck_to_text(now))
        out = await self.ab(
            sub,
            text,
            now_text,
            games=games,
            options=_ab_options(options),
            modes=(mode, sim_mode(deck_stats.compute(now))),
        )
        out = out or {"tool": "goldfish_ab", "ok": False, "text": "The research service is not set up."}
        out["a"], out["b"] = PAIRED_A, PAIRED_B
        return out

    def _research_done(
        self,
        sub: str,
        rid: str,
        goldfish: dict[str, Any] | None,
        validation: dict[str, Any] | None,
        solo_mark: dict[str, Any] | None,
        paired: dict[str, Any] | None = None,
    ) -> None:
        with self.db.tx() as c:
            found = c.execute(
                "UPDATE reports SET goldfish_json = COALESCE(?, goldfish_json), validation_json = ?, "
                "forge_solo_json = ?, forge_solo_state = ?, paired_json = ?, research_state = NULL "
                "WHERE id = ? AND owner_sub = ?",
                (
                    json.dumps(goldfish) if goldfish is not None else None,
                    json.dumps(validation) if validation is not None else None,
                    json.dumps(solo_mark) if solo_mark is not None else None,
                    "queued" if solo_mark is not None else None,
                    json.dumps(paired) if paired is not None else None,
                    rid,
                    sub,
                ),
            ).rowcount
        if not found:
            raise DeckError("not_found", REPORT_GONE)

    def _drop(self, sub: str, rid: str) -> None:
        with self.db.tx() as c:
            c.execute("DELETE FROM reports WHERE id = ? AND owner_sub = ?", (rid, sub))

    def _created(self, sub: str, rid: str, deck: Deck, source: dict[str, Any] | None) -> None:
        self.db.audit(
            "report_created",
            sub=sub,
            client_id=current_client.get(),
            detail={"report_id": rid, "deck_id": deck.id, **({"source": source["kind"]} if source else {})},
        )

    async def start(
        self,
        sub: str,
        deck_ref: str = "",
        *,
        forge: bool | None = None,
        job: Callable[[Callable[[str], None]], Awaitable[dict[str, Any]]] | None = None,
    ) -> dict[str, Any]:
        loop = asyncio.get_running_loop()
        stored: asyncio.Future[str] = loop.create_future()

        def mark(rid: str) -> None:
            if not stored.done():
                stored.set_result(rid)

        run = job(mark) if job is not None else self.run(sub, deck_ref, forge=forge, on_stored=mark)
        task = loop.create_task(self._as_job(run))
        self._background.add(task)
        task.add_done_callback(self._ended)
        await asyncio.wait({task, stored}, return_when=asyncio.FIRST_COMPLETED)
        if task.done():
            return task.result()
        return {"report_id": stored.result(), "running": True}

    def _ended(self, task: asyncio.Task[Any]) -> None:
        self._background.discard(task)
        if task.cancelled():
            return
        exc = task.exception()
        if isinstance(exc, DeckError):
            logger.info("A website report run ended early: %s", exc)
        elif exc is not None:
            logger.error("A website report run failed", exc_info=exc)

    async def settle(self) -> None:
        while self._background:
            await asyncio.gather(*list(self._background), return_exceptions=True)

    def _launch(self, rid: str, start: Callable[[], Awaitable[None]]) -> None:

        async def go() -> None:
            try:
                await self._as_job(start())
            except Exception:
                logger.exception("handing report %s to Forge failed", rid)
                self._start_broke(rid)

        def done(_: asyncio.Task[None]) -> None:
            self._forge_cancels.discard(task)
            if self._launching.get(rid) is task:
                self._launching.pop(rid, None)

        task = asyncio.get_running_loop().create_task(go())
        self._launching[rid] = task
        self._forge_cancels.add(task)
        task.add_done_callback(done)
        self._ensure_forge_refresher()

    def _start_broke(self, rid: str) -> None:
        row = self.db._one("SELECT forge_json, forge_solo_json FROM reports WHERE id = ?", (rid,))
        if row is None:
            return
        for column, save in (("forge_json", self._save_forge), ("forge_solo_json", self._save_solo)):
            try:
                section = json.loads(row[column]) if row[column] else None
            except (TypeError, ValueError):
                continue
            if isinstance(section, dict) and section.get("state") == "queued" and not section.get("job_id"):
                if not _waiting(section):
                    failed = {"state": "failed", "error": FORGE_START_BROKE}
                    save(rid, failed, unless_changed_from=row[column])

    async def starts_settled(self) -> None:
        while self._launching:
            await asyncio.gather(*list(self._launching.values()), return_exceptions=True)

    async def _start_forge_parts(
        self,
        sub: str,
        rid: str,
        launch: dict[str, Any] | None,
        solo: tuple[str, str, Any, Any] | None,
    ) -> None:
        try:
            if launch is not None:
                await self._launch_run(rid, launch)
        finally:
            if solo is not None:
                await self._start_solo(sub, rid, *solo)

    async def _launch_run(self, rid: str, launch: dict[str, Any]) -> None:
        assert self.forge is not None
        copies = await self.forge.copies()
        async with self._forge_start_lock:
            await self._start_forge(rid, **launch, copies=copies)

    def _claim_precon_part(
        self,
        sub: str,
        rid: str,
        deck: Deck,
        stats: dict[str, Any],
        mode: str,
        games: int,
        options: dict[str, Any],
        forge: bool,
        shared: dict[str, Any] | None,
        other: Deck | None,
        pair_hold: PairHold | None,
    ) -> dict[str, Any] | None:
        if self.forge is None:
            self._finished(rid)
            return None
        if not forge:
            self._save_forge(rid, {"state": "skipped", "reason": "not_requested", "note": FORGE_NOT_ASKED})
            return None
        if mode != "commander":
            note = FORGE_CONSTRUCTED if mode == "constructed" else FORGE_NO_COMMANDER
            self._save_forge(rid, {"state": "skipped", "reason": "not_commander", "note": note})
            return None
        seed = options.get("forge_seed", options.get("seed"))
        bracket = _pair_bracket(deck, stats, other)
        try:
            return self._claim(
                sub, rid, deck_to_text(deck), deck.name, games, seed, bracket, shared, pair_hold
            )
        finally:
            if pair_hold is not None:
                pair_hold.left = max(0, pair_hold.left - 1)

    async def pair_deck(self, sub: str, pair_with: str | Deck) -> Deck:
        if isinstance(pair_with, Deck):
            return pair_with
        try:
            return await self.decks.get_any_deck(sub, pair_with)
        except DeckError as exc:
            raise DeckError(
                exc.kind,
                f"{PAIR_UNREAD} {_sentence(str(exc))}",
                retry_after=exc.retry_after,
                sent=exc.sent,
                **exc.extra,
            ) from exc

    def _claim(
        self,
        sub: str,
        rid: str,
        text: str,
        name: str,
        games: int,
        seed: Any,
        bracket: tuple[Any, ...],
        shared: dict[str, Any] | None,
        hold: PairHold | None,
        more: dict[str, Any] | None = None,
    ) -> dict[str, Any] | None:
        seed = seed if isinstance(seed, int) else None
        if self._forge_running(sub, rid) and not self._side_by_side(sub, shared, rid):
            full = self._queue_full(sub, rid, hold)
            if full and more is not None:
                raise DeckError(
                    "invalid", PAIR_SETTING_UP if full == PAIR_SETTING_UP_SKIP else MORE_QUEUE_FULL
                )
            if full:
                self._save_forge(rid, {"state": "skipped", "error": full})
                return None
            self._save_forge(
                rid, self._waiting_section(text, name, games, seed, bracket, shared=shared, more=more)
            )
            self._ensure_forge_refresher()
            return None
        section = self._waiting_section(text, name, games, seed, bracket, shared=shared, more=more)
        section.pop("waiting", None)
        section["starting"] = True
        over = json.dumps(section)
        if not self._save_forge(rid, section):
            return None
        return {
            "text": text,
            "name": name,
            "games": games,
            "seed": seed,
            "bracket": bracket,
            "shared": shared,
            "new_for": (sub, hold),
            "more": more,
            "queued_at": section["queued_at"],
            "over": over,
        }

    def _queue_full(self, sub: str, rid: str, hold: PairHold | None) -> str | None:
        waiting = sum(1 for r, _, s in self._member_runs(sub) if r != rid and _waiting(s))
        reserved = self._reserved(sub, hold)
        if waiting + reserved < MAX_FORGE_WAITING:
            return None
        if reserved:
            return PAIR_SETTING_UP_SKIP
        return (
            f"You already have {waiting} reports waiting for Forge, and each member can have at most "
            f"{MAX_FORGE_WAITING} waiting, so this report has no Forge games. Run the report again once "
            f"fewer than {MAX_FORGE_WAITING} of your reports are waiting."
        )

    def pair_room(self, sub: str) -> str | None:
        runs = self._member_runs(sub)
        playing = sum(1 for _, _, s in runs if not _waiting(s))
        waiting, reserved = len(runs) - playing, self._reserved(sub)
        if (not runs and not reserved) or waiting + reserved + 2 <= MAX_FORGE_WAITING:
            return None
        if reserved:
            return PAIR_SETTING_UP
        queued = (
            f"{waiting} report waiting for its games"
            if waiting == 1
            else f"{waiting} reports waiting for their games"
        )
        have = f"{playing} Forge run{'' if playing == 1 else 's'} going and {queued}" if playing else queued
        return (
            f"You already have {have}. Comparing two decks needs room for 2 more, and each member can "
            f"have at most {MAX_FORGE_WAITING} reports waiting, so nothing was started. Try again when "
            "none of your reports is waiting for its games."
        )

    async def play_more(self, sub: str, report_id: str) -> dict[str, Any]:
        try:
            return await self._play_more(sub, report_id)
        except DeckError as exc:
            code = more_reason(str(exc))
            if code and "reason" not in exc.extra:
                exc.extra["reason"] = code
            raise

    async def _play_more(self, sub: str, report_id: str) -> dict[str, Any]:
        if self.forge is None:
            raise DeckError("invalid", MORE_NO_FORGE)
        mine = self._own_forge(sub, str(report_id))
        if mine is None:
            raise DeckError("not_found", "No such report for your account.", reason="notfound")
        rid, section = mine
        games, why, pair = self._more_for(sub, rid, section)
        if why:
            raise DeckError("invalid", why)
        sides = [mine] if pair is None else sorted([mine, pair], key=lambda s: _shared_id(s[1]) is not None)
        hold: PairHold | None = None
        if pair is not None:
            hold, full = self.reserve_pair(sub)
            if full is not None:
                raise DeckError("invalid", PAIR_SETTING_UP if full == PAIR_SETTING_UP else MORE_PAIR_QUEUE)
        launches: list[tuple[str, dict[str, Any]]] = []
        try:
            first_id, first = sides[0]
            for i, (side_id, side) in enumerate(sides):
                shared = {"report_id": first_id, "deck_name": str(first["seats"][0])} if i else None
                try:
                    launch = self._claim(
                        sub,
                        side_id,
                        side["deck_text"],
                        str(side["seats"][0]),
                        games,
                        None,
                        (None, None),
                        shared,
                        hold,
                        more=self._more_start(side, games, sides[1 - i] if pair is not None else None),
                    )
                except DeckError as exc:
                    if i:
                        self._undo_more(sub, first_id, first, str(exc))
                    raise
                if launch is not None:
                    launches.append((side_id, launch))
                if hold is not None:
                    hold.left = max(0, hold.left - 1)
        finally:
            if hold is not None:
                self.release_pair(sub, hold)
        for side_id, launch in launches:
            self._launch(side_id, functools.partial(self._launch_run, side_id, launch))
        detail = {"report_id": rid, "games": games, **({"with": pair[0]} if pair else {})}
        self.db.audit("report_more_games", sub=sub, client_id=current_client.get(), detail=detail)
        return self.get(sub, rid)

    def stop(self, sub: str, report_id: str) -> dict[str, Any]:
        row = self.db._one(
            "SELECT id, forge_json, forge_solo_json FROM reports WHERE id = ? AND owner_sub = ?",
            (str(report_id), sub),
        )
        if row is None:
            raise DeckError("not_found", "No such report for your account.")
        rid, stopped = str(row["id"]), False
        self._quiet.add(rid)
        try:
            for column, save in (("forge_json", self._save_forge), ("forge_solo_json", self._save_solo)):
                raw = row[column]
                try:
                    section = json.loads(raw) if raw else None
                except (TypeError, ValueError):
                    continue
                if not _pending(section):
                    continue
                assert isinstance(section, dict)
                more = (section.get("start") or {}).get("more")
                if isinstance(more, dict) and not section.get("job_id") and more.get("previous"):
                    new = {**more["previous"], "more_note": MORE_STOPPED}
                else:
                    new = {k: v for k, v in section.items() if k not in STOP_DROPS}
                    new.update(state="cancelled", stopped_by="member", error=STOPPED_BY_MEMBER)
                if save(rid, new, unless_changed_from=raw):
                    self._cancel_forge(section)
                    stopped = True
        finally:
            self._quiet.discard(rid)
        if stopped:
            self.db.audit(
                "report_stopped", sub=sub, client_id=current_client.get(), detail={"report_id": rid}
            )
        return self.get(sub, rid)

    def _undo_more(self, sub: str, rid: str, before: dict[str, Any], note: str) -> None:
        now = self._own_forge(sub, rid)
        if now is None:
            return
        self._cancel_forge(now[1])
        self._save_forge(rid, {**{k: v for k, v in before.items() if k != "more_note"}, "more_note": note})

    def _own_forge(self, sub: str, rid: str) -> tuple[str, dict[str, Any]] | None:
        row = self.db._one("SELECT id, forge_json FROM reports WHERE id = ? AND owner_sub = ?", (rid, sub))
        if row is None:
            return None
        section = json.loads(row["forge_json"]) if row["forge_json"] else {}
        return str(row["id"]), section if isinstance(section, dict) else {}

    def _more_pair(self, sub: str, rid: str, section: dict[str, Any]) -> tuple[str, dict[str, Any]] | None:
        partner = self._compare_of(sub, rid)
        if partner is not None and self._compare_partner(sub, partner) == rid:
            return self._own_forge(sub, partner)
        partner = self._compare_partner(sub, rid)
        return self._own_forge(sub, partner) if partner is not None else None

    def _compare_of(self, sub: str, rid: str) -> str | None:
        row = self.db._one("SELECT stats_json FROM reports WHERE id = ? AND owner_sub = ?", (rid, sub))
        stats = (
            deck_stats.stored(json.loads(row["stats_json"])) if row is not None and row["stats_json"] else {}
        )
        run = stats.get(RUN_KEY) if isinstance(stats, dict) else None
        claim = run.get("compare_of") if isinstance(run, dict) else None
        return claim if isinstance(claim, str) else None

    def _compare_partner(self, sub: str, first: str) -> str | None:
        with self.db._lock:
            rows = self.db._conn.execute(
                "SELECT id, stats_json FROM reports WHERE owner_sub = ? AND id != ? AND "
                "instr(stats_json, ?) > 0 ORDER BY taken_at, rowid",
                (sub, first, first),
            ).fetchall()
        for row in rows:
            if self._compare_of(sub, str(row["id"])) == first:
                return str(row["id"])
        return None

    def _compare_claim(self, sub: str, shared: dict[str, Any] | None) -> str | None:
        target = shared.get("report_id") if isinstance(shared, dict) else None
        if not isinstance(target, str) or self._compare_of(sub, target) is not None:
            return None
        found = self._own_forge(sub, target)
        section = found[1] if found is not None else {}
        start = section.get("start") if isinstance(section.get("start"), dict) else {}
        picked = (section.get("opponent_choice") or {}).get("pair") or bracket_parts(start.get("bracket"))[3]
        if not picked or _shared_id(section) is not None or self._compare_partner(sub, target) is not None:
            return None
        return target

    def _more_for(
        self, sub: str, rid: str, section: dict[str, Any]
    ) -> tuple[int, str | None, tuple[str, dict[str, Any]] | None]:
        games, why = more_room(section, self.forge_games)
        if why:
            return 0, why, None
        pair = self._more_pair(sub, rid, section)
        if pair is None:
            return games, None, None
        other_games, other_why = more_room(pair[1], self.forge_games)
        if other_why == MORE_NOT_ENDED:
            return 0, MORE_PAIR_WAIT, pair
        if other_why:
            return 0, MORE_PAIR_CANT, pair
        return min(games, other_games), None, pair

    def _more_start(
        self, section: dict[str, Any], games: int, partner: tuple[str, dict[str, Any]] | None = None
    ) -> dict[str, Any]:
        played = list(section["played"])
        total = len(played) + games
        keep = {
            "earlier": played,
            "played": played,
            "games_requested": total,
            "result": summarise({"results": played, "games_requested": total}, section["seats"]),
            "seats": section["seats"],
            "opponent_choice": section.get("opponent_choice") or {},
            "not_played": section.get("not_played") or [],
            "earlier_runs": section.get("earlier_runs") or [{**_run_record(section), "games": len(played)}],
            "deck_text": section["deck_text"],
            **({"shared_with": section["shared_with"]} if section.get("shared_with") else {}),
        }
        return {
            "opponents": section["seats"][1:],
            "choice": section.get("opponent_choice") or {},
            "keep": keep,
            "previous": {k: v for k, v in section.items() if k != "more_note"},
            **({"partner": {"report_id": partner[0], "previous": partner[1]}} if partner else {}),
        }

    def reserve_pair(self, sub: str) -> tuple[PairHold | None, str | None]:
        full = self.pair_room(sub)
        if full is not None:
            return None, full
        hold = PairHold()
        self._pair_holds.setdefault(sub, []).append(hold)
        return hold, None

    async def start_forge_pair(
        self, sub: str, a: tuple[Deck, tuple[str, str] | None], b: tuple[Deck, tuple[str, str] | None]
    ) -> tuple[dict[str, str] | None, str | None]:
        hold, full = self.reserve_pair(sub)
        if full is not None:
            return None, full

        async def seat(side: tuple[Deck, tuple[str, str] | None], **pairing: Any) -> dict[str, Any]:
            deck, origin = side
            if origin is None:
                return await self.run_source(
                    sub, deck, source=None, simulate=False, forge=True, pair_hold=hold, **pairing
                )
            kind, ref = origin
            return await self.run(
                sub,
                ref,
                simulate=False,
                forge=True,
                deck=deck,
                snapshot_id=ref if kind == "snapshot" else None,
                pair_hold=hold,
                **pairing,
            )

        try:
            first = await seat(a, pair_with=b[0])
            second = await seat(b, same_opponents_as=first["report_id"])
        finally:
            self.release_pair(sub, hold)
        return {"a": first["report_id"], "b": second["report_id"]}, None

    def release_pair(self, sub: str, hold: PairHold | None) -> None:
        holds = self._pair_holds.get(sub, [])
        if hold in holds:
            holds.remove(hold)
        if not holds:
            self._pair_holds.pop(sub, None)

    def _reserved(self, sub: str, mine: PairHold | None = None) -> int:
        return sum(h.left for h in self._pair_holds.get(sub, []) if h is not mine)

    def _side_by_side(self, sub: str, shared: dict[str, Any] | None, rid: str | None = None) -> bool:
        if shared is None:
            return False
        runs = [r for r in self._member_runs(sub) if r[0] != rid]
        if len(runs) != 1 or runs[0][0] != shared.get("report_id"):
            return False
        first = runs[0][2]
        places, copies = first.get("max_parallel"), first.get("engine_copies")
        room = (isinstance(places, int) and places >= 2) or (isinstance(copies, int) and copies >= 2)
        return (
            bool(first.get("job_id"))
            and not _waiting(first)
            and bool((first.get("opponent_choice") or {}).get("pair"))
            and room
        )

    def _waiting_section(
        self,
        text: str,
        name: str,
        games: int,
        seed: int | None,
        bracket: Any,
        shared: dict[str, Any] | None = None,
        more: dict[str, Any] | None = None,
        **extra: Any,
    ) -> dict[str, Any]:
        start = {"text": text, "name": name, "games": games, "seed": seed, "bracket": bracket}
        if shared is not None:
            start["shared"] = shared
        if more is not None:
            start["more"] = more
            return {
                **more["keep"],
                "state": "queued",
                "waiting": True,
                "queued_at": int(time.time()),
                "start": start,
                **extra,
            }
        return {
            "state": "queued",
            "waiting": True,
            "queued_at": int(time.time()),
            "games_requested": min(games, self.forge_games),
            "start": start,
            **({"shared_with": _shared_link(shared)} if shared is not None else {}),
            **extra,
        }

    def _share_from(self, sub: str, report_id: Any) -> dict[str, Any]:
        if not isinstance(report_id, str) or not report_id.strip():
            raise DeckError("invalid", "same_opponents_as must be the ID of one of your reports.")
        row = self.db._one(
            "SELECT id, deck_name, forge_json FROM reports WHERE id = ? AND owner_sub = ?",
            (report_id.strip(), sub),
        )
        if row is None:
            raise DeckError("not_found", "No such report for your account.")
        section = json.loads(row["forge_json"]) if row["forge_json"] else None
        if not isinstance(section, dict) or not (
            section.get("seats") or (section.get("start") or {}).get("text")
        ):
            raise DeckError("invalid", NO_FORGE_TO_SHARE)
        return {"report_id": str(row["id"]), "deck_name": str(row["deck_name"] or "")}

    def _shared_now(self, sub: str | None, shared: dict[str, Any]) -> dict[str, Any]:
        out = dict(shared)
        rid = shared.get("report_id")
        if not sub or not isinstance(rid, str):
            return out
        row = self.db._one("SELECT forge_json FROM reports WHERE id = ? AND owner_sub = ?", (rid, sub))
        section = json.loads(row["forge_json"]) if row is not None and row["forge_json"] else {}
        seats = section.get("seats") if isinstance(section, dict) else None
        if isinstance(seats, list) and len(seats) > 1:
            out["opponents"] = seats[1:]
        elif isinstance(section, dict) and (section.get("start") or {}).get("bracket"):
            out["bracket"] = section["start"]["bracket"]
        choice = (section.get("opponent_choice") or {}) if isinstance(section, dict) else {}
        if choice.get("pair") and choice.get("rule") != "newest":
            out["pair"] = True
        return out

    def _live(self, key: str, fallback: int) -> int:
        live = getattr(self.decks, "live", None)
        try:
            value = live.get(key) if live is not None else None
        except Exception:
            logger.exception("reading the setting %s failed", key)
            value = None
        return value if isinstance(value, int) and not isinstance(value, bool) and value >= 1 else fallback

    @property
    def forge_games(self) -> int:
        return self._live("forge_games", self._forge_games)

    @property
    def forge_parallel(self) -> int:
        return self._live("forge_parallel_games", 4)

    async def _start_forge(
        self,
        rid: str,
        text: str,
        name: str,
        games: int,
        seed: int | None = None,
        bracket: Any = (None, None),
        busy_since: int | None = None,
        shared: dict[str, Any] | None = None,
        copies: list[str] | None = None,
        new_for: tuple[str, PairHold | None] | None = None,
        more: dict[str, Any] | None = None,
        queued_at: int | None = None,
        over: str | None = None,
    ) -> None:
        assert self.forge is not None
        level, source, of_deck, pair = bracket_parts(bracket)
        try:
            if shared is not None:
                shared = self._shared_now(self._owner(rid), shared)
            client, engine, how_many = await self.forge.pick(copies)
            section = await start_run(
                client,
                text,
                name,
                games=min(games, self.forge_games),
                seed=seed,
                bracket=level,
                bracket_source=source,
                bracket_deck=of_deck,
                pair=pair,
                parallel=self.forge_parallel,
                shared=shared,
                more={"opponents": more["opponents"], "choice": more["choice"]} if more else None,
            )
            if more is not None and section.get("job_id"):
                runs = [*more["keep"].get("earlier_runs", []), _run_record(section)]
                section = {**section, **more["keep"], "earlier_runs": runs}
            if engine is not None and section.get("job_id"):
                section.update(engine=engine, engine_copies=how_many)
            if section.get("job_id") and isinstance(queued_at, int):
                section["queued_at"] = queued_at
        except ForgeError as exc:
            if exc.kind == "busy":
                since = busy_since if isinstance(busy_since, int) else int(time.time())
                full = self._queue_full(new_for[0], rid, new_for[1]) if new_for else None
                if time.time() - since > GIVE_UP_SECONDS:
                    section = {"state": "failed", "error": FORGE_BUSY_GAVE_UP}
                elif full:
                    section = {"state": "skipped", "error": full}
                else:
                    section = self._waiting_section(
                        text,
                        name,
                        games,
                        seed,
                        bracket,
                        shared=shared,
                        more=more,
                        engine_busy=True,
                        busy_since=since,
                        **({"queued_at": queued_at} if isinstance(queued_at, int) else {}),
                        retry_after=max(1, round(self.forge_interval)),
                    )
            else:
                section = {
                    "state": "failed",
                    "error": str(exc),
                    **({"detail": exc.detail} if exc.detail else {}),
                }
        except Exception:
            logger.exception("starting a Forge run failed for %s", rid)
            section = {"state": "failed", "error": "Forge gave an unexpected answer."}
        if more is not None and section.get("state") in ("failed", "skipped"):
            why = section.get("error")
            if section.get("state") == "skipped":
                why = PAIR_SETTING_UP if why == PAIR_SETTING_UP_SKIP else MORE_QUEUE_FULL
            section = {**more["previous"], "more_note": str(why or "")}
            partner, owner = more.get("partner"), self._owner(rid)
            if isinstance(partner, dict) and isinstance(partner.get("report_id"), str) and owner:
                self._undo_more(owner, partner["report_id"], partner.get("previous") or {}, str(why or ""))
        if not self._save_forge(rid, section, unless_changed_from=over):
            self._cancel_forge(section)
            return
        self._ensure_forge_refresher()

    async def _start_solo(
        self, sub: str, rid: str, text: str, name: str, seed: Any, partner: Any = None
    ) -> None:
        lock = self._solo_locks.setdefault(sub, asyncio.Lock())
        async with lock:
            await self._start_solo_locked(sub, rid, text, name, seed, partner)

    async def _start_solo_locked(
        self, sub: str, rid: str, text: str, name: str, seed: Any, partner: Any
    ) -> None:
        assert self.forge is not None
        row = self.db._one("SELECT forge_solo_json FROM reports WHERE id = ?", (rid,))
        if row is None:
            return
        marked = row["forge_solo_json"]
        was = json.loads(marked) if marked is not None else {}
        if marked is not None and was.get("state") != "queued":
            return
        section: dict[str, Any]
        if self._solo_running(sub, rid, partner) or self._others_waiting(sub):
            queued_at = was.get("queued_at") if isinstance(was.get("queued_at"), int) else int(time.time())
            section = {
                "state": "queued",
                "waiting": True,
                "queued_at": queued_at,
                "started_at": was.get("started_at") or queued_at,
                "start": {"text": text, "name": name, "seed": seed, "partner": partner},
            }
            if marked is not None and _waiting(was) and was.get("start") == section["start"]:
                return
        else:
            try:
                client, engine, how_many = await self.forge.pick()
                health = await client.health()
                if not health.get("solo"):
                    section = {"state": "skipped", "error": SOLO_TOO_OLD}
                else:
                    places = health.get("max_parallel")
                    places = places if isinstance(places, int) and places >= 1 else 1
                    parallel = max(1, min(self.forge_parallel, places))
                    cap = health.get("game_seconds")
                    cap = cap if isinstance(cap, int) and cap >= 1 else 240
                    games = self.forge_games
                    section = await start_solo_run(
                        client,
                        text,
                        name,
                        games=games,
                        game_seconds=solo_game_seconds(games, parallel, cap),
                        seed=seed if isinstance(seed, int) and not isinstance(seed, bool) else None,
                        parallel=parallel,
                    )
                    if engine is not None and section.get("job_id"):
                        section.update(engine=engine, engine_copies=how_many)
            except ForgeError as exc:
                section = (
                    {"state": "skipped", "error": SOLO_BUSY}
                    if exc.kind == "busy"
                    else {"state": "failed", "error": str(exc)}
                )
            except Exception:
                logger.exception("starting a Forge solo test failed for %s", rid)
                section = {"state": "failed", "error": "Forge gave an unexpected answer."}
        if section.get("error") == SOLO_TOO_OLD:
            logger.warning(
                "Forge solo test skipped: the Forge image is older than it needs; redeploy "
                "with this version's stack file"
            )
        if not self._save_solo(rid, section, unless_changed_from=marked):
            self._cancel_forge(section)
            return
        self._ensure_forge_refresher()

    def _others_waiting(self, sub: str) -> bool:
        with self.db._lock:
            rows = self.db._conn.execute(
                "SELECT forge_json FROM reports WHERE forge_state = 'queued' AND owner_sub != ?", (sub,)
            ).fetchall()
        for r in rows:
            try:
                section = json.loads(r["forge_json"])
            except (TypeError, ValueError):
                continue
            if isinstance(section, dict) and _waiting(section):
                return True
        return False

    def forget_member(self, sub: str) -> None:
        finals = tuple(FINAL_STATES)
        marks = ",".join("?" * len(finals))
        with self.db._lock:
            rows = self.db._conn.execute(
                "SELECT forge_json, forge_state, forge_solo_json, forge_solo_state FROM reports "
                f"WHERE owner_sub = ? AND ((forge_state IS NOT NULL AND forge_state NOT IN ({marks})) "
                f"OR (forge_solo_state IS NOT NULL AND forge_solo_state NOT IN ({marks})))",
                (sub, *finals, *finals),
            ).fetchall()
        for r in rows:
            for column in ("forge_json", "forge_solo_json"):
                try:
                    section = json.loads(r[column]) if r[column] else None
                except (TypeError, ValueError):
                    continue
                self._cancel_forge(section)

    def _solo_running(self, sub: str, rid: str, partner: Any = None) -> bool:
        finals = tuple(FINAL_STATES)
        with self.db._lock:
            row = self.db._conn.execute(
                "SELECT 1 FROM reports WHERE owner_sub = ? AND id != ? AND id != ? "
                "AND forge_solo_state IS NOT NULL "
                f"AND forge_solo_state NOT IN ({','.join('?' * len(finals))}) "
                "AND json_extract(forge_solo_json, '$.job_id') IS NOT NULL LIMIT 1",
                (sub, rid, str(partner or ""), *finals),
            ).fetchone()
        return row is not None

    def _save_solo(
        self, rid: str, section: dict[str, Any], *, unless_changed_from: str | None = None
    ) -> bool:
        if section.get("state") in FINAL_STATES and "finished_at" not in section:
            section = {**section, "finished_at": int(time.time())}
        same = "" if unless_changed_from is None else " AND forge_solo_json = ?"
        args = () if unless_changed_from is None else (unless_changed_from,)
        with self.db.tx() as c:
            was = c.execute(
                "SELECT forge_state, forge_solo_state FROM reports WHERE id = ?", (rid,)
            ).fetchone()
            cur = c.execute(
                f"UPDATE reports SET forge_solo_json = ?, forge_solo_state = ? WHERE id = ?{same}",
                (json.dumps(section), section.get("state"), rid, *args),
            )
        if cur.rowcount > 0 and was is not None:
            if not _report_done(was[0], was[1]) and _report_done(was[0], section.get("state")):
                self._finished(rid)
        return cur.rowcount > 0

    def _owner(self, rid: str) -> str | None:
        row = self.db._one("SELECT owner_sub FROM reports WHERE id = ?", (rid,))
        return str(row["owner_sub"]) if row is not None else None

    def _forge_running(self, sub: str, rid: str) -> bool:
        finals = tuple(FINAL_STATES)
        with self.db._lock:
            row = self.db._conn.execute(
                "SELECT 1 FROM reports WHERE owner_sub = ? AND id != ? AND forge_state IS NOT NULL AND "
                f"forge_state NOT IN ({','.join('?' * len(finals))}) LIMIT 1",
                (sub, rid, *finals),
            ).fetchone()
        return row is not None

    def _member_runs(self, sub: str) -> list[tuple[str, str, dict[str, Any]]]:
        finals = tuple(FINAL_STATES)
        with self.db._lock:
            rows = self.db._conn.execute(
                "SELECT id, deck_name, forge_json FROM reports WHERE owner_sub = ? AND forge_state IS NOT "
                f"NULL AND forge_state NOT IN ({','.join('?' * len(finals))}) ORDER BY taken_at, rowid",
                (sub, *finals),
            ).fetchall()
        out = []
        for r in rows:
            try:
                section = json.loads(r["forge_json"])
            except (TypeError, ValueError):
                continue
            if isinstance(section, dict):
                out.append((str(r["id"]), str(r["deck_name"] or ""), section))
        out.sort(key=lambda r: (_waiting(r[2]), _number_or_zero(r[2].get("queued_at")) * _waiting(r[2])))
        return out

    async def _start_waiting_runs(self) -> None:
        with self.db._lock:
            subs = [
                r["owner_sub"]
                for r in self.db._conn.execute(
                    "SELECT DISTINCT owner_sub FROM reports WHERE forge_state = 'queued'"
                ).fetchall()
            ]
        copies = await self.forge.copies() if subs and self.forge else None

        def joined(sub: str) -> int:
            runs = self._member_runs(sub)
            return _number_or_zero(runs[0][2].get("queued_at")) if runs else 0

        for sub in sorted(subs, key=joined):
            async with self._forge_start_lock:
                runs = self._member_runs(sub)
                waiting = [r for r in runs if _waiting(r[2])]
                if not waiting:
                    continue
                rid, _, section = waiting[0]
                start = section.get("start") or {}
                shared = start.get("shared") if isinstance(start.get("shared"), dict) else None
                if waiting[0] is not runs[0] and not self._side_by_side(sub, shared, rid):
                    continue
                if not isinstance(start.get("text"), str):
                    self._save_forge(rid, {"state": "failed", "error": "This waiting run lost its deck."})
                    continue
                handing = {k: v for k, v in section.items() if k != "waiting"}
                handing["starting"] = True
                row = self.db._one("SELECT forge_json FROM reports WHERE id = ?", (rid,))
                if row is None or not self._save_forge(rid, handing, unless_changed_from=row["forge_json"]):
                    continue
                await self._start_forge(
                    rid,
                    start["text"],
                    str(start.get("name") or ""),
                    int(start.get("games") or self.forge_games),
                    start.get("seed") if isinstance(start.get("seed"), int) else None,
                    start.get("bracket") or (None, None),
                    busy_since=section.get("busy_since") if section.get("engine_busy") else None,
                    shared=shared,
                    copies=copies,
                    more=start.get("more") if isinstance(start.get("more"), dict) else None,
                    queued_at=section.get("queued_at") if isinstance(section.get("queued_at"), int) else None,
                    over=json.dumps(handing),
                )

    async def _start_waiting_solos(self) -> None:
        with self.db._lock:
            rows = self.db._conn.execute(
                "SELECT id, owner_sub, forge_solo_json FROM reports WHERE forge_solo_state = 'queued' "
                "ORDER BY taken_at, rowid"
            ).fetchall()
        firsts: dict[str, tuple[str, str, dict[str, Any]]] = {}
        for r in rows:
            try:
                section = json.loads(r["forge_solo_json"])
            except (TypeError, ValueError):
                continue
            if not isinstance(section, dict) or not _waiting(section):
                continue
            if time.time() - _number_or_zero(section.get("queued_at")) > forge_module.GIVE_UP_SECONDS:
                failed = {"state": "failed", "error": SOLO_WAITED_TOO_LONG}
                self._save_solo(str(r["id"]), failed, unless_changed_from=r["forge_solo_json"])
                continue
            firsts.setdefault(str(r["owner_sub"]), (str(r["id"]), r["forge_solo_json"], section))
        for sub, (rid, _stored, section) in firsts.items():
            start = section.get("start") if isinstance(section.get("start"), dict) else {}
            partner = start.get("partner")
            if self._solo_running(sub, rid, partner) or self._others_waiting(sub):
                continue
            if not isinstance(start.get("text"), str):
                self._save_solo(rid, {"state": "failed", "error": SOLO_NOT_STARTED})
                continue
            await self._start_solo(
                sub, rid, start["text"], str(start.get("name") or ""), start.get("seed"), partner
            )

    def solo_position(self, sub: str, rid: str) -> int | None:
        with self.db._lock:
            rows = self.db._conn.execute(
                "SELECT id, forge_solo_json FROM reports WHERE owner_sub = ? AND forge_solo_state = 'queued' "
                "ORDER BY taken_at, rowid",
                (sub,),
            ).fetchall()
        waiting = []
        for r in rows:
            try:
                section = json.loads(r["forge_solo_json"])
            except (TypeError, ValueError):
                continue
            if isinstance(section, dict) and _waiting(section):
                waiting.append(str(r["id"]))
        return waiting.index(rid) + 1 if rid in waiting else None

    def measured_game_seconds(self) -> float | None:
        with self.db._lock:
            rows = self.db._conn.execute(
                "SELECT forge_json FROM reports WHERE forge_state = 'done' ORDER BY taken_at DESC LIMIT 10"
            ).fetchall()
        for r in rows:
            try:
                seconds = (json.loads(r["forge_json"]).get("result") or {}).get("average_game_seconds")
            except (TypeError, ValueError, AttributeError):
                continue
            if _number(seconds) and seconds > 0:
                return float(seconds)
        return None

    def _forge_view(self, sub: str, rid: str, section: dict[str, Any]) -> dict[str, Any]:
        out = {k: v for k, v in section.items() if k not in NOT_SHOWN}
        out["games_done"] = _done_games(out)
        if out.get("state") in FINAL_STATES:
            games, _, pair = self._more_for(sub, rid, section) if self.forge is not None else (0, None, None)
            out["more_games"] = games
            if pair is not None and games:
                out["more_with"] = str((pair[1].get("seats") or [""])[0])
            return out
        runs = self._member_runs(sub)
        ids = [r[0] for r in runs]
        mine = ids.index(rid) if rid in ids else len(ids)
        per_game = (out.get("result") or {}).get("average_game_seconds") if _done_games(out) else None
        if not (_number(per_game) and per_game > 0):
            per_game = self.measured_game_seconds()
        left = 0
        if out.get("state") == "queued":
            for _, _, s in runs[:mine]:
                left += _games_left(s)
        if _waiting(out):
            waiting = [r for r in runs if _waiting(r[2])]
            out["position"] = 1 + next((i for i, r in enumerate(waiting) if r[0] == rid), len(waiting))
            if mine > 0:
                ahead_id, ahead_name, ahead = runs[mine - 1]
                out["waiting_for"] = {"report_id": ahead_id, "deck_name": ahead_name}
                if ahead.get("job_id"):
                    out["waiting_for"]["job_id"] = ahead["job_id"]
            if per_game:
                out["expected_start_seconds"] = round(left * per_game)
        if per_game:
            out["expected_seconds"] = round((left + _games_left(out)) * per_game)
            out["average_game_seconds_measured"] = per_game
        return out

    def resume_forge_runs(self) -> None:
        self._ensure_forge_refresher()

    def _save_forge(
        self, rid: str, section: dict[str, Any], *, unless_changed_from: str | None = None
    ) -> bool:
        same = "" if unless_changed_from is None else " AND forge_json = ?"
        args = () if unless_changed_from is None else (unless_changed_from,)
        with self.db.tx() as c:
            was = c.execute(
                "SELECT forge_state, forge_solo_state FROM reports WHERE id = ?", (rid,)
            ).fetchone()
            cur = c.execute(
                f"UPDATE reports SET forge_json = ?, forge_state = ? WHERE id = ?{same}",
                (json.dumps(section), section.get("state"), rid, *args),
            )
        if cur.rowcount > 0 and was is not None:
            if not _report_done(was[0], was[1]) and _report_done(section.get("state"), was[1]):
                self._finished(rid)
        return cur.rowcount > 0

    def _finished(self, rid: str) -> None:
        if self.on_finished is None or rid in self._quiet:
            return
        with self.db._lock:
            row = self.db._conn.execute("SELECT owner_sub FROM reports WHERE id = ?", (rid,)).fetchone()
        if row is not None:
            try:
                self.on_finished(row[0], rid)
            except Exception:
                logger.exception("report notification failed")

    def _cancel_forge(self, section: Any, *, keep_asking: bool = False) -> None:
        if (
            self.forge is None
            or not isinstance(section, dict)
            or section.get("state") in FINAL_STATES
            or not section.get("job_id")
        ):
            return
        forge, job_id = self._engine(section), str(section["job_id"])

        async def cancel() -> None:
            until = time.monotonic() + (forge_module.SILENT_CANCEL_SECONDS if keep_asking else 0.0)
            while True:
                try:
                    await forge.cancel(job_id)
                    return
                except ForgeError as exc:
                    if exc.kind != "unavailable" or time.monotonic() >= until:
                        logger.info("cancelling Forge job %s: %s", job_id, exc)
                        return
                except Exception as exc:
                    logger.info("cancelling Forge job %s: %s", job_id, exc)
                    return
                await asyncio.sleep(self.forge_interval)

        try:
            task = asyncio.get_running_loop().create_task(cancel())
        except RuntimeError:
            return
        self._forge_cancels.add(task)
        task.add_done_callback(self._forge_cancels.discard)

    def _engine(self, section: dict[str, Any]) -> ForgeClient:
        assert self.forge is not None
        pinned = self.forge.at(section.get("engine")) if section.get("engine") else None
        return pinned or self.forge

    def _pinned_gone(self, section: dict[str, Any]) -> Callable[[], Awaitable[bool]] | None:
        assert self.forge is not None
        forge, url = self.forge, section.get("engine")
        if not url or forge.at(url) is None:
            return None

        async def gone() -> bool:
            return await forge.has_copy(url) is False

        return gone

    async def aclose(self) -> None:
        tasks = [t for t in (self._forge_task, *self._launching.values()) if t is not None and not t.done()]
        for task in tasks:
            task.cancel()
        for task in tasks:
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await task

    def _ensure_forge_refresher(self) -> None:
        if self.forge is None or (self._forge_task and not self._forge_task.done()):
            return
        try:
            self._forge_task = asyncio.get_running_loop().create_task(self._refresh_forge_runs())
        except RuntimeError:
            pass

    async def _as_job(self, work: Awaitable[Any]) -> Any:
        with dbwait.job(self.db):
            return await work

    async def _refresh_forge_runs(self) -> None:
        with dbwait.job(self.db):
            await self._refresh_forge_runs_now()

    async def _refresh_forge_runs_now(self) -> None:
        assert self.forge is not None
        finals = tuple(FINAL_STATES)
        while True:
            unfinished = f"NOT IN ({','.join('?' * len(finals))})"
            with self.db._lock:
                rows = [
                    (r["id"], r["forge_json"], self._save_forge)
                    for r in self.db._conn.execute(
                        "SELECT id, forge_json FROM reports WHERE forge_state IS NOT NULL AND "
                        f"forge_state {unfinished}",
                        finals,
                    ).fetchall()
                ] + [
                    (r["id"], r["forge_solo_json"], self._save_solo)
                    for r in self.db._conn.execute(
                        "SELECT id, forge_solo_json FROM reports WHERE forge_solo_state IS NOT NULL AND "
                        f"forge_solo_state {unfinished}",
                        finals,
                    ).fetchall()
                ]
            if not rows:
                return
            for rid, stored, save in rows:
                try:
                    section = json.loads(stored)
                    if _waiting(section):
                        continue
                    solo = save == self._save_solo
                    if not section.get("job_id") and rid in self._launching:
                        continue
                    resumed = _resumed(section)
                    if resumed is not None:
                        save(rid, resumed, unless_changed_from=stored)
                        continue
                    if solo and not section.get("job_id"):
                        if time.time() - section.get("started_at", 0) > SOLO_START_SECONDS:
                            failed = {**section, "state": "failed", "error": SOLO_NOT_STARTED}
                            save(rid, failed, unless_changed_from=stored)
                        continue
                    fresh = await refresh(
                        self._engine(section),
                        section,
                        pinned_gone=self._pinned_gone(section),
                        give_up=SOLO_GIVE_UP_SECONDS if solo else forge_module.GIVE_UP_SECONDS,
                    )
                    if fresh == section or not save(rid, fresh, unless_changed_from=stored):
                        continue
                    if fresh.get("state") == "lost" and fresh.get("error") == forge_module.FORGE_SILENT:
                        self._cancel_forge(section, keep_asking=True)
                except Exception:
                    logger.exception("forge refresh failed for %s", rid)
            try:
                await self._start_waiting_runs()
            except Exception:
                logger.exception("starting a waiting Forge run failed")
            try:
                await self._start_waiting_solos()
            except Exception:
                logger.exception("starting a waiting Forge solo test failed")
            await asyncio.sleep(self.forge_interval)

    async def ab(
        self,
        sub: str,
        text_a: str,
        text_b: str,
        *,
        games: int = DEFAULT_GAMES,
        options: dict[str, Any] | None = None,
        modes: tuple[str, str] = ("commander", "commander"),
        unpaired: bool = False,
    ) -> dict[str, Any] | None:
        if self.mf is None:
            return None
        if not isinstance(games, int) or isinstance(games, bool) or games < 10 or games > MAX_GAMES:
            raise DeckError("invalid", f"games must be an integer from 10 to {MAX_GAMES}.")
        opts = sim_options(options, ab=True)
        refused = next((m for m in modes if m not in SIM_MODES), None)
        if refused is None and modes[0] != modes[1]:
            refused = MIXED_MODES_TEXT
        if refused is not None:
            return {"tool": "goldfish_ab", "ok": False, "text": refused, "refused": True}
        names = [c.name for t in (text_a, text_b) for c in _cards_or_none(t) if c.zone == "main"]
        opts, used = card_models.merge(sub, self.models, names, opts)
        args = {"deck_a": text_a, "deck_b": text_b, "n": games, **opts}
        if modes[0] == "constructed":
            args["constructed"] = True
        out = await self._mf(sub, "goldfish_ab", args)
        if not out.get("ok") and str(out.get("text") or "").startswith(AB_SIZE_REFUSAL):
            if unpaired:
                return await self._unpaired(sub, (text_a, text_b), games, opts, modes[0], used)
            out["refused"] = True
        if modes[0] == "commander":
            _ab_commanders_aside(out, (_list_commander(text_a), _list_commander(text_b)))
        if used:
            out["kept_models"] = used
            out["kept_models_note"] = card_models.MEMBER_WRITTEN_NOTE
        return out

    async def _unpaired(
        self,
        sub: str,
        texts: tuple[str, str],
        games: int,
        opts: dict[str, Any],
        mode: str,
        used: list[Any],
    ) -> dict[str, Any]:
        seed = opts.get("seed")
        if not isinstance(seed, int) or isinstance(seed, bool):
            seed = secrets.randbelow(2**31)
        run = {k: v for k, v in opts.items() if k in RUN_OPTIONS and k not in GATEWAY_OPTIONS}
        run["seed"] = seed
        sides: dict[str, Any] = {}
        for key, text, own in (("a", texts[0], "annotations_a"), ("b", texts[1], "annotations_b")):
            side = dict(run)
            if opts.get(own):
                side["annotations"] = [*(side.get("annotations") or []), *opts[own]]
            sides[key] = await self._mf(sub, "goldfish_run", _run_args(text, games, side, mode))
        size_a, size_b = (sum(c.quantity for c in _cards_or_none(t) if c.zone == "main") for t in texts)
        out: dict[str, Any] = {
            "tool": "goldfish_unpaired",
            "ok": bool(sides["a"].get("ok") and sides["b"].get("ok")),
            "unpaired": True,
            "seed": seed,
            "games": games,
            "note": UNPAIRED_NOTE.format(a=size_a, b=size_b, games=games),
            "a": sides["a"],
            "b": sides["b"],
        }
        if not out["ok"]:
            failed = next(x for x in (sides["a"], sides["b"]) if not x.get("ok"))
            out["text"] = str(failed.get("text") or failed.get("message") or "a solo test failed")
        if used:
            out["kept_models"] = used
            out["kept_models_note"] = card_models.MEMBER_WRITTEN_NOTE
        return out

    async def _solo_test(
        self,
        sub: str,
        text: str,
        games: int,
        options: dict[str, Any],
        mode: str,
        names: list[str],
        *,
        keep: bool,
    ) -> dict[str, Any]:
        opts, used = card_models.merge(sub, self.models, names, _goldfish(options))
        goldfish = await self._mf(sub, "goldfish_run", _run_args(text, games, opts, mode))
        if used:
            goldfish["kept_models"] = used
            goldfish["kept_models_note"] = card_models.MEMBER_WRITTEN_NOTE
        if self.models.available and keep:
            goldfish["models_saved"] = True
        own = [a for a in options.get("annotations") or [] if isinstance(a, dict)]
        if own and keep and goldfish.get("ok") and self.models.available:
            unmodeled = await self._unmodeled(sub, text, mode)
            if self.db.get_user(sub):
                goldfish["models_kept"] = self.models.keep(sub, own, names, unmodeled=unmodeled)
        return goldfish

    async def _unmodeled(self, sub: str, text: str, mode: str) -> list[str] | None:
        args = {"deck": text, **({"constructed": True} if mode == "constructed" else {})}
        try:
            out = await self._mf(sub, "goldfish_annotate", args, whole=True)
        except DeckError:
            return None
        return card_models.needs_annotation(str(out.get("text") or "")) if out.get("ok") else None

    async def _mf(
        self, sub: str, tool: str, arguments: dict[str, Any], *, whole: bool = False
    ) -> dict[str, Any]:
        assert self.mf is not None
        params = {k: v for k, v in arguments.items() if v is not None}
        result = await self.mf.call(tool, {"params": params}, owner=sub, internal=True)
        if is_busy(result):
            raise DeckError(
                "rate_limited",
                "Research calls for your account are still running; wait for them to finish and run "
                "the report again.",
                retry_after=busy_retry_after(result),
            )
        out: dict[str, Any] = {"tool": tool, "ok": not result.is_error}
        if result.is_error:
            out["error"] = True
        texts = [c.text for c in result.content if getattr(c, "type", "") == "text"]
        if result.structured_content and result.structured_content != {"result": "\n".join(texts)}:
            out["data"] = result.structured_content
        if texts:
            text = "\n".join(texts)
            out["text"] = text if whole else text[:60_000]
            if "data" not in out:
                try:
                    parsed = json.loads(text)
                    if isinstance(parsed, dict):
                        out["data"] = parsed
                except ValueError:
                    pass
            marker = SIM_RESULT_MARKERS.get(tool)
            if marker and marker not in text:
                out["ok"] = False
        elif tool in SIM_RESULT_MARKERS:
            out["ok"] = False
        return out

    def _latest(self, sub: str, deck_id: str) -> dict[str, Any] | None:
        with self.db._lock:
            row = self.db._conn.execute(
                "SELECT id, fingerprint, taken_at, goldfish_json, validation_json, forge_json, "
                "research_state, forge_solo_state, "
                f"json_extract(stats_json, '$.{RUN_KEY}.mode') AS run_mode FROM reports "
                f"WHERE owner_sub = ? AND deck_id = ? AND {_OWN_DECK} "
                "ORDER BY taken_at DESC, rowid DESC LIMIT 1",
                (sub, deck_id),
            ).fetchone()
        return dict(row) if row else None

    def list(
        self,
        sub: str,
        deck_id: str | None = None,
        limit: int = 20,
        *,
        search: str | None = None,
        since: int | None = None,
        until: int | None = None,
        offset: int = 0,
        oldest_first: bool = False,
    ) -> list[dict[str, Any]]:
        limit = max(1, min(int(limit), 2100))
        sql = "SELECT * FROM reports WHERE owner_sub = ?"
        args: list[Any] = [sub]
        if deck_id:
            sql += " AND deck_id = ?"
            args.append(str(deck_id))
        if search:
            sql += " AND deck_name LIKE ? ESCAPE '\\'"
            args.append(_like(search))
        if since is not None:
            sql += " AND taken_at >= ?"
            args.append(int(since))
        if until is not None:
            sql += " AND taken_at < ?"
            args.append(int(until))
        order = "ASC" if oldest_first else "DESC"
        sql += f" ORDER BY taken_at {order}, rowid {order} LIMIT ? OFFSET ?"
        args += [limit, max(0, int(offset))]
        with self.db._lock:
            rows = self.db._conn.execute(sql, args).fetchall()
        return self._named([self._summary(dict(r)) for r in rows])

    def _named(self, summaries: list[dict[str, Any]]) -> list[dict[str, Any]]:
        ids = {s.get("created_by_client") for s in summaries} - {BROWSER_CLIENT, ADMIN_CLIENT, None}
        names = self.db.client_names(ids) if ids else {}
        for s in summaries:
            cid = s.get("created_by_client")
            s["created_by"] = actor_label(cid, names.get(cid or ""))
        return summaries

    def get(self, sub: str, report_id: str) -> dict[str, Any]:
        row = self.db._one("SELECT * FROM reports WHERE id = ? AND owner_sub = ?", (str(report_id), sub))
        if row is None:
            raise DeckError("not_found", "No such report for your account.")
        d = dict(row)
        [out] = self._named([self._summary(d)])
        out["stats"] = {
            k: v for k, v in deck_stats.stored(json.loads(d["stats_json"])).items() if k != RUN_KEY
        }
        out["goldfish"] = _compact(json.loads(d["goldfish_json"])) if d.get("goldfish_json") else None
        out["coverage"] = solo_coverage(out["goldfish"], deck_size=_card_count(out["stats"]))
        if (out.get("source") or {}).get("kind") == "compare":
            out["comparison"], out["goldfish"] = out["goldfish"], None
        out["validation"] = _compact(json.loads(d["validation_json"])) if d.get("validation_json") else None
        forge = json.loads(d["forge_json"]) if d.get("forge_json") else None
        out["forge"] = self._forge_view(sub, d["id"], forge) if isinstance(forge, dict) else None
        out["forge_status"] = forge_status(out["forge"])
        solo = json.loads(d["forge_solo_json"]) if d.get("forge_solo_json") else None
        out["forge_solo"] = (
            {k: v for k, v in solo.items() if k not in NOT_SHOWN} if isinstance(solo, dict) else None
        )
        if isinstance(solo, dict) and _waiting(solo):
            out["forge_solo"]["position"] = self.solo_position(sub, d["id"])
        paired = json.loads(d["paired_json"]) if d.get("paired_json") else None
        out["paired"] = _compact(paired) if isinstance(paired, dict) else None
        both = side_by_side(
            out["goldfish"], out["forge"], out["forge_solo"], deck_size=_card_count(out["stats"])
        )
        if both is not None:
            out["side_by_side"] = both
        rows = unpack_rows(d.get("tested_list"))
        out["tested_list"] = rows_text(rows) if rows else None
        out["progress"] = run_progress(
            research=d.get("research_state") == "running",
            forge=out["forge"],
            solo=solo,
            taken_at=d.get("taken_at"),
        )
        if any(x and x.get("state") not in FINAL_STATES for x in (out["forge"], out["forge_solo"])):
            self._ensure_forge_refresher()
        return out

    def pair_of(self, sub: str, report_id: str) -> tuple[str, str] | None:
        rid = str(report_id)
        first = self._compare_of(sub, rid)
        if first is not None and self._own_forge(sub, first) is not None:
            return first, rid
        second = self._compare_partner(sub, rid)
        if second is not None:
            return rid, second
        row = self.db._one("SELECT stats_json FROM reports WHERE id = ? AND owner_sub = ?", (rid, sub))
        stats = (
            deck_stats.stored(json.loads(row["stats_json"])) if row is not None and row["stats_json"] else {}
        )
        run = stats.get(RUN_KEY) if isinstance(stats.get(RUN_KEY), dict) else {}
        src = run.get("source") if isinstance(run.get("source"), dict) else {}
        other = src.get("with_report") if src.get("kind") == "pair" else None
        if isinstance(other, str) and self._own_forge(sub, other) is not None:
            return other, rid
        return None

    def tested(self, sub: str, report_id: str) -> list[dict[str, Any]] | None:
        row = self.db._one(
            "SELECT tested_list FROM reports WHERE id = ? AND owner_sub = ?", (str(report_id), sub)
        )
        if row is None:
            raise DeckError("not_found", "No such report for your account.")
        return unpack_rows(row["tested_list"])

    def previous(self, sub: str, report_id: str) -> dict[str, Any] | None:
        row = self.db._one(
            "SELECT id, deck_id, taken_at, stats_json, goldfish_json, forge_json FROM reports "
            "WHERE id = ? AND owner_sub = ?",
            (str(report_id), sub),
        )
        if row is None or not str(row["deck_id"] or ""):
            return None
        stats = deck_stats.stored(json.loads(row["stats_json"])) if row["stats_json"] else {}
        run = stats.get(RUN_KEY) if isinstance(stats.get(RUN_KEY), dict) else {}
        if run.get("source"):
            return None
        goldfish = json.loads(row["goldfish_json"]) if row["goldfish_json"] else None
        mine = run_settings(stats, goldfish, None)
        if "goldfish" not in mine["engines"]:
            return None
        with self.db._lock:
            rows = self.db._conn.execute(
                "SELECT id, taken_at, stats_json, goldfish_json, forge_json, tested_list FROM reports "
                f"WHERE owner_sub = ? AND deck_id = ? AND {_OWN_DECK} AND id != ? AND "
                "(taken_at < ? OR (taken_at = ? AND rowid < (SELECT rowid FROM reports WHERE id = ?))) "
                "AND goldfish_json IS NOT NULL ORDER BY taken_at DESC, rowid DESC LIMIT 20",
                (sub, str(row["deck_id"]), row["id"], row["taken_at"], row["taken_at"], row["id"]),
            ).fetchall()
        for r in rows:
            g = json.loads(r["goldfish_json"]) if r["goldfish_json"] else None
            st = deck_stats.stored(json.loads(r["stats_json"])) if r["stats_json"] else {}
            theirs = run_settings(st, g, None)
            if "goldfish" not in theirs["engines"]:
                continue
            if (theirs["mode"], theirs["until_turn"]) != (mine["mode"], mine["until_turn"]):
                return None
            return {
                "report_id": str(r["id"]),
                "taken_at": r["taken_at"],
                "goldfish": g,
                "forge": json.loads(r["forge_json"]) if r["forge_json"] else None,
                "tested": unpack_rows(r["tested_list"]),
            }
        return None

    def newest_forge_solo(self, sub: str, deck_id: str) -> dict[str, Any] | None:
        with self.db._lock:
            row = self.db._conn.execute(
                "SELECT id, forge_solo_json FROM reports WHERE owner_sub = ? AND deck_id = ? AND "
                f"forge_solo_state = 'done' AND {_OWN_DECK} ORDER BY taken_at DESC, rowid DESC LIMIT 1",
                (sub, str(deck_id)),
            ).fetchone()
        if row is None:
            return None
        try:
            section = json.loads(row["forge_solo_json"])
        except (TypeError, ValueError):
            return None
        result = section.get("result") if isinstance(section, dict) else None
        if not isinstance(result, dict):
            return None
        return {
            "report_id": str(row["id"]),
            "finished_at": section.get("finished_at"),
            "won_rate": result.get("won_rate"),
            "games": result.get("games"),
            "median_won_turn": result.get("median_won_turn"),
        }

    def forge_queue(self, sub: str) -> list[dict[str, Any]]:
        return [
            {"report_id": rid, "deck_name": name, "forge": self._forge_view(sub, rid, section)}
            for rid, name, section in self._member_runs(sub)
        ]

    def running(self, sub: str, deck_id: str | None = None) -> list[dict[str, Any]]:
        finals = tuple(FINAL_STATES)
        marks = ",".join("?" * len(finals))
        sql = (
            "SELECT id, deck_id, deck_name, taken_at, research_state, forge_state, forge_solo_state, "
            "forge_json, forge_solo_json "
            "FROM reports WHERE owner_sub = ? AND (research_state = 'running' "
            f"OR (forge_state IS NOT NULL AND forge_state NOT IN ({marks})) "
            f"OR (forge_solo_state IS NOT NULL AND forge_solo_state NOT IN ({marks})))"
        )
        args: list[Any] = [sub, *finals, *finals]
        if deck_id:
            sql += " AND deck_id = ?"
            args.append(str(deck_id))
        sql += " ORDER BY taken_at DESC, rowid DESC LIMIT 20"
        with self.db._lock:
            rows = self.db._conn.execute(sql, args).fetchall()
        out = []
        for r in rows:
            d = dict(r)
            try:
                section = json.loads(d["forge_json"]) if d.get("forge_json") else {}
                solo = json.loads(d["forge_solo_json"]) if d.get("forge_solo_json") else None
            except ValueError:
                section, solo = {}, None
            section = section if isinstance(section, dict) else {}
            if _waiting(section):
                section = self._forge_view(sub, str(d["id"]), section)
            progress = run_progress(
                research=d.get("research_state") == "running",
                forge=section or None,
                solo=solo,
                taken_at=d.get("taken_at"),
            )
            out.append(
                {
                    "report_id": str(d["id"]),
                    "deck_id": str(d["deck_id"] or ""),
                    "deck_name": str(d["deck_name"] or ""),
                    "progress": _progress_line(d, section, solo),
                    **({"step": progress} if progress else {}),
                }
            )
        return out

    def finished_words(self, rid: str) -> tuple[str, str]:
        with self.db._lock:
            row = self.db._conn.execute("SELECT * FROM reports WHERE id = ?", (rid,)).fetchone()
        if row is None:
            return "", ""
        s = self._summary(dict(row))
        name = str(s.get("deck_name") or "") or "Unnamed deck"
        if s.get("status") == "complete":
            line = "Test finished with Forge games." if s.get("engine") == "forge" else "Test finished."
        else:
            line = "Test ended. Some parts did not run; the report says why."
        return name, line

    def for_proposal(self, sub: str, proposal_id: str) -> list[dict[str, Any]]:
        with self.db._lock:
            rows = self.db._conn.execute(
                "SELECT * FROM reports WHERE owner_sub = ? AND "
                f"json_extract(stats_json, '$.{RUN_KEY}.source.proposal_id') = ? "
                "ORDER BY taken_at DESC, rowid DESC LIMIT 20",
                (sub, str(proposal_id)),
            ).fetchall()
        out = []
        for r in rows:
            s = self._summary(dict(r))
            try:
                paired = json.loads(r["paired_json"]) if r["paired_json"] else None
            except ValueError:
                paired = None
            out.append({**{k: s[k] for k in ("report_id", "taken_at", "status")}, "paired": paired})
        return out

    def forge_only(self, sub: str, report_id: str) -> dict[str, Any]:
        full = self.get(sub, report_id)
        keys = (
            "report_id",
            "deck_id",
            "deck_name",
            "taken_at",
            "status",
            "engine_label",
            "forge_status",
            "forge_solo",
            "progress",
        )
        out = {k: full.get(k) for k in keys}
        forge = full.get("forge") if isinstance(full.get("forge"), dict) else {}
        out["forge_result"] = (
            {k: forge[k] for k in FORGE_RESULT_KEYS if k in forge} if _done_games(forge) else None
        )
        if full.get("side_by_side"):
            out["side_by_side"] = full["side_by_side"]
        return out

    def decks_seen(self, sub: str) -> dict[str, str]:
        with self.db._lock:
            rows = self.db._conn.execute(
                "SELECT deck_id, deck_name FROM reports WHERE owner_sub = ? AND deck_id != '' "
                f"ORDER BY {_OWN_DECK}, taken_at",
                (sub,),
            ).fetchall()
        return {str(r["deck_id"]): str(r["deck_name"] or "") for r in rows}

    def index(self, sub: str) -> list[dict[str, Any]]:
        with self.db._lock:
            rows = self.db._conn.execute(
                "SELECT id, deck_id, deck_name, taken_at, created_by_client, forge_json, forge_solo_state, "
                "research_state, "
                "json_extract(forge_solo_json, '$.result.games') AS solo_games, "
                "goldfish_json IS NOT NULL AS g_has, json_extract(goldfish_json, '$.ok') AS g_ok, "
                "validation_json IS NOT NULL AS v_has, json_extract(validation_json, '$.ok') AS v_ok, "
                "json_extract(stats_json, '$.commanders') AS commanders, "
                "json_extract(stats_json, '$._run.source.label') AS source FROM reports WHERE owner_sub = ? "
                "ORDER BY taken_at DESC, rowid DESC",
                (sub,),
            ).fetchall()
        out = []
        for r in rows:
            forge = json.loads(r["forge_json"]) if r["forge_json"] else None
            forge = forge if isinstance(forge, dict) else None
            goldfish = {"ok": bool(r["g_ok"])} if r["g_has"] else None
            validation = {"ok": bool(r["v_ok"])} if r["v_has"] else None
            try:
                commanders = [str(c) for c in json.loads(r["commanders"] or "[]") if c]
            except (TypeError, ValueError):
                commanders = []
            out.append(
                {
                    "report_id": r["id"],
                    "deck_id": str(r["deck_id"]),
                    "deck_name": r["deck_name"] or "",
                    "taken_at": r["taken_at"],
                    "created_by_client": r["created_by_client"],
                    "commanders": commanders,
                    "status": report_status(
                        goldfish,
                        validation,
                        forge,
                        {"state": r["forge_solo_state"], "result": {"games": r["solo_games"]}}
                        if r["forge_solo_state"]
                        else None,
                        testing=r["research_state"] == "running",
                    ),
                    "forge_played": bool(forge and _forge_played(forge)),
                    "forge_state": (forge or {}).get("state"),
                    "source_label": r["source"] or "",
                }
            )
        return out

    def headlines(self, sub: str, report_ids: list[str]) -> dict[str, dict[str, Any]]:
        ids = [str(i) for i in report_ids][:MAX_REPORTS_PER_USER]
        if not ids:
            return {}
        with self.db._lock:
            rows = self.db._conn.execute(
                "SELECT id, taken_at, stats_json, goldfish_json, forge_json FROM reports "
                f"WHERE owner_sub = ? AND id IN ({','.join('?' * len(ids))})",
                (sub, *ids),
            ).fetchall()
        return {r["id"]: headline_numbers(dict(r)) for r in rows}

    def summaries(self, sub: str, report_ids: list[str]) -> list[dict[str, Any]]:
        ids = [str(i) for i in report_ids][:MAX_REPORTS_PER_USER]
        if not ids:
            return []
        with self.db._lock:
            rows = self.db._conn.execute(
                f"SELECT * FROM reports WHERE owner_sub = ? AND id IN ({','.join('?' * len(ids))})",
                (sub, *ids),
            ).fetchall()
        by_id = {r["id"]: dict(r) for r in rows}
        out = []
        for rid in ids:
            d = by_id.get(rid)
            if d is None:
                continue
            row = self._summary(d)
            row.update(headline_numbers(d))
            out.append(row)
        return out

    def series(self, sub: str, deck_id: str, limit: int = TREND_LIMIT) -> list[dict[str, Any]]:
        limit = max(1, min(int(limit), MAX_REPORTS_PER_USER))
        with self.db._lock:
            rows = self.db._conn.execute(
                "SELECT id, taken_at, stats_json, goldfish_json, forge_json FROM reports "
                f"WHERE owner_sub = ? AND deck_id = ? AND {_OWN_DECK} "
                "ORDER BY taken_at DESC, rowid DESC LIMIT ?",
                (sub, str(deck_id), limit),
            ).fetchall()
        out = []
        for r in reversed(rows):
            stats = deck_stats.stored(json.loads(r["stats_json"])) if r["stats_json"] else {}
            goldfish = json.loads(r["goldfish_json"]) if r["goldfish_json"] else None
            forge = json.loads(r["forge_json"]) if r["forge_json"] else None
            out.append(
                {
                    "report_id": r["id"],
                    "taken_at": r["taken_at"],
                    **{k: stats.get(k) for k in TREND_KEYS},
                    **speed_numbers(goldfish),
                    "settings": run_settings(stats, goldfish, forge),
                }
            )
        return out

    def trend(self, sub: str, deck_id: str, limit: int = TREND_LIMIT) -> dict[str, Any] | None:
        series = self.series(sub, deck_id, limit)
        if len(series) < 2:
            return None
        metrics = []
        for key, label, unit in TREND_METRICS:
            held = [p for p in series if _number(p.get(key))]
            left_out = 0
            if key in GOLDFISH_TREND_KEYS and held:
                same = _comparable(held[-1])
                start = len(held) - 1
                while start > 0 and _comparable(held[start - 1]) == same:
                    start -= 1
                left_out, held = start, held[start:]
            if len(held) < 2:
                continue
            first, latest = held[0], held[-1]
            metric = {
                "key": key,
                "label": label,
                "unit": unit,
                "reports": len(held),
                "first": first[key],
                "first_at": first["taken_at"],
                "latest": latest[key],
                "latest_at": latest["taken_at"],
                "change": round(latest[key] - first[key], 2),
            }
            if left_out:
                metric["left_out"] = left_out
                metric["since_report_id"] = first["report_id"]
            metrics.append(metric)
        return {
            "deck_id": str(deck_id),
            "reports": len(series),
            "first_at": series[0]["taken_at"],
            "latest_at": series[-1]["taken_at"],
            "metrics": metrics,
            "settings_changes": settings_changes(series),
            "series": series,
        }

    def delete(self, sub: str, report_id: str, *, client_id: str | None = None) -> None:
        sql = "DELETE FROM reports WHERE id = ? AND owner_sub = ?"
        args: tuple[str, ...] = (str(report_id), sub)
        if client_id is not None:
            sql += " AND created_by_client = ?"
            args += (client_id,)
        with self.db.tx() as c:
            row = c.execute(
                sql.replace("DELETE", "SELECT forge_json, forge_solo_json, deck_id, deck_name", 1), args
            ).fetchone()
            cur = c.execute(sql, args)
        if cur.rowcount == 0:
            raise DeckError("not_found", "No such report for your account.")
        deck = {"deck_id": str(row["deck_id"]), "deck_name": str(row["deck_name"] or "")} if row else {}
        self.db.audit(
            "report_deleted",
            sub=sub,
            client_id=client_id if client_id is not None else current_client.get(),
            detail={"report_id": str(report_id), **(deck if deck.get("deck_id") else {})},
        )
        for column in ("forge_json", "forge_solo_json"):
            if row is not None and row[column]:
                self._cancel_forge(json.loads(row[column]))

    @staticmethod
    def _summary(d: dict[str, Any]) -> dict[str, Any]:
        stats = deck_stats.stored(json.loads(d["stats_json"])) if d.get("stats_json") else {}
        metrics = {k: stats.get(k) for k in TREND_KEYS}
        goldfish = json.loads(d["goldfish_json"]) if d.get("goldfish_json") else None
        validation = json.loads(d["validation_json"]) if d.get("validation_json") else None
        forge = json.loads(d["forge_json"]) if d.get("forge_json") else None
        forge = forge if isinstance(forge, dict) else None
        solo = json.loads(d["forge_solo_json"]) if d.get("forge_solo_json") else None
        solo = solo if isinstance(solo, dict) else None
        preflight = forge is None or not _forge_played(forge)
        run = stats.get(RUN_KEY) if isinstance(stats.get(RUN_KEY), dict) else {}
        source = run.get("source") if isinstance(run.get("source"), dict) else None
        testing = d.get("research_state") == "running"
        return {
            "report_id": d["id"],
            "deck_id": d["deck_id"],
            "deck_name": d["deck_name"],
            "deck_url": f"https://archidekt.com/decks/{d['deck_id']}"
            if is_digits(str(d["deck_id"]))
            else None,
            "source": source,
            "taken_at": d["taken_at"],
            "fingerprint": d["fingerprint"],
            "metrics": metrics,
            "has_goldfish": bool(goldfish and goldfish.get("ok")),
            "has_validation": bool(validation and validation.get("ok")),
            "bracket_estimate": (stats.get("bracket_estimate") or {}).get("bracket"),
            "bracket_set": stats.get("archidekt_bracket"),
            "created_by_client": d.get("created_by_client"),
            "status": report_status(goldfish, validation, forge, solo, testing=testing),
            "research": "running" if testing else ("failed" if not _succeeded(d) else None),
            "engine": "preflight_only" if preflight else "forge",
            "engine_label": PREFLIGHT_ONLY if preflight else "Forge rules engine",
            "settings": run_settings(stats, goldfish, forge),
        }


FORGE_RESULT_KEYS = ("state", "result", "opponent_choice", "seed", "games_requested", "games")

PROPOSAL_APPLYING = (
    "That proposal is being applied now, so its resulting deck can't be tested yet. Test it once it is done."
)
PROPOSAL_PART_APPLIED = (
    "That proposal's apply did not finish, so the deck may hold part of it and its resulting deck "
    "can't be worked out. Run the report on the deck itself."
)
PROPOSAL_APPLIED_GONE = (
    "That proposal was applied, and the copy of the deck from just before it is no longer kept, so its "
    "resulting deck can't be rebuilt. Run the report on the deck itself, which has the change."
)
PROPOSAL_NOT_A_LIST = (
    "Only a proposal that changes a deck's cards, or makes a new deck, can be tested. Run the "
    "report on the deck itself."
)


def list_deck(cards: list[ListCard], name: str) -> Deck:
    rows: list[DeckCard] = []
    outside = {"Maybeboard", "Sideboard"}
    for c in cards:
        if not c.name:
            continue
        cats = list(c.categories) if c.zone == "main" else [c.board or "Sideboard", *c.categories]
        if c.zone != "main":
            outside.add(cats[0])
        rows.append(
            DeckCard(
                relation_id=None,
                card_id=None,
                name=c.name,
                quantity=c.quantity,
                categories=cats,
                modifier=c.finish,
                set_code=c.set_code,
                collector_number=c.collector_number,
            )
        )
    return Deck(
        id="",
        name=name,
        owner="",
        updated_at="",
        cards=rows,
        categories=[{"name": n, "includedInDeck": False} for n in sorted(outside)],
        raw={},
    )


def deck_after(deck: Deck, changes: list[Any]) -> Deck:
    from .decks import _all_categories, category_plan_rows, plan_zones, side_category_for

    _before, after, _rows, _before_side, after_side = plan_zones(deck, changes)
    cats_want, _lines = category_plan_rows(deck, changes)
    out: list[DeckCard] = []
    for zone, want in (("main", after), ("side", after_side)):
        by_name: dict[str, list[DeckCard]] = {}
        for c in deck.cards_in(zone):
            by_name.setdefault(c.name, []).append(c)
        for name, rows in by_name.items():
            left = want.get(name, sum(r.quantity for r in rows))
            for r in rows:
                q = left if r is rows[-1] else min(r.quantity, left)
                left -= q
                if q > 0:
                    cats = (
                        cats_want.get(r.relation_id, r.categories)
                        if r.relation_id is not None
                        else r.categories
                    )
                    out.append(dataclasses.replace(r, quantity=q, categories=list(cats)))
        have = {n.casefold() for n in by_name}
        for name, q in want.items():
            if q <= 0 or name.casefold() in have:
                continue
            ch = next(
                (c for c in changes if c.action == "add" and c.card_name.casefold() == name.casefold()), None
            )
            if ch is None:
                new_cats: list[str] = []
            elif zone == "side":
                new_cats = [side_category_for(deck, ch)]
            else:
                new_cats = list(_all_categories([ch]))
            out.append(
                DeckCard(
                    relation_id=None,
                    card_id=None,
                    name=name,
                    quantity=q,
                    categories=new_cats,
                    modifier=(ch.finish or "") if ch else "",
                    set_code=(ch.set_code or "") if ch else "",
                    collector_number=(ch.collector_number or "") if ch else "",
                )
            )
    return dataclasses.replace(deck, cards=out)


def tested_rows(deck: Deck) -> list[dict[str, Any]]:
    out = []
    for c in deck.cards:
        if not c.name or c.quantity <= 0:
            continue
        row: dict[str, Any] = {"n": c.name, "q": int(c.quantity), "z": "main" if deck.in_deck(c) else "side"}
        if c.categories:
            row["c"] = [str(x) for x in c.categories]
        if deck.is_commander(c):
            row["cmd"] = True
        if c.set_code:
            row["s"] = c.set_code
        if c.collector_number:
            row["cn"] = c.collector_number
        if c.modifier and c.modifier.lower() in ("foil", "etched"):
            row["f"] = c.modifier.capitalize()
        out.append(row)
    return out


def pack_rows(rows: list[dict[str, Any]]) -> str:
    return base64.b64encode(zlib.compress(json.dumps(rows, separators=(",", ":")).encode(), 9)).decode()


def unpack_rows(text: Any) -> list[dict[str, Any]] | None:
    if not isinstance(text, str) or not text:
        return None
    try:
        rows = json.loads(zlib.decompress(base64.b64decode(text)))
    except (ValueError, zlib.error):
        return None
    if not isinstance(rows, list):
        return None
    return [
        r for r in rows if isinstance(r, dict) and isinstance(r.get("n"), str) and isinstance(r.get("q"), int)
    ]


def rows_text(rows: list[dict[str, Any]]) -> str:
    cards = [
        ListCard(
            quantity=r["q"],
            name=r["n"],
            set_code=str(r.get("s") or ""),
            collector_number=str(r.get("cn") or ""),
            categories=list(r.get("c") or [])
            + (["Commander"] if r.get("cmd") and "Commander" not in (r.get("c") or []) else []),
            foil=bool(r.get("f")),
            finish=str(r.get("f") or ""),
            zone=r.get("z") if r.get("z") in ("main", "side") else "main",
        )
        for r in rows
    ]
    main = to_text(cards, zone="main")
    side = to_text(cards, zone="side")
    return main + (f"\nSideboard\n{side}" if side.strip() else "")


def _counts(rows: list[dict[str, Any]]) -> dict[tuple[str, str], tuple[str, int]]:
    out: dict[tuple[str, str], tuple[str, int]] = {}
    for r in rows:
        zone = "side" if r.get("z") == "side" else "main"
        key = (zone, str(r["n"]).casefold())
        name, have = out.get(key, (str(r["n"]), 0))
        out[key] = (name, have + int(r["q"]))
    return out


def list_diff(before: list[dict[str, Any]], after: list[dict[str, Any]]) -> dict[str, list[dict[str, Any]]]:
    a, b = _counts(before), _counts(after)
    added, removed = [], []
    for key in set(a) | set(b):
        name = (b.get(key) or a.get(key) or ("", 0))[0]
        delta = b.get(key, ("", 0))[1] - a.get(key, ("", 0))[1]
        if delta > 0:
            added.append({"name": name, "quantity": delta, "zone": key[0]})
        elif delta < 0:
            removed.append({"name": name, "quantity": -delta, "zone": key[0]})
    order = lambda r: (r["zone"] != "main", r["name"].casefold())  # noqa: E731
    return {"added": sorted(added, key=order), "removed": sorted(removed, key=order)}


RESTORE_TOO_MANY = (
    "This test's list differs from the deck in {n} rows, more than one proposal can hold ({most}). Restore "
    "one of the deck's snapshots from History instead, or ask your assistant to make the changes in parts."
)
RESTORE_SAME = "The deck already matches the list this test played, so there is nothing to put back."


def restore_changes(tested: list[dict[str, Any]], deck: Deck) -> list[dict[str, Any]]:
    from .decks import MAX_CHANGES

    diff = list_diff(tested, tested_rows(deck))
    first: dict[tuple[str, str], dict[str, Any]] = {}
    for r in tested:
        first.setdefault(("side" if r.get("z") == "side" else "main", str(r["n"]).casefold()), r)
    changes: list[dict[str, Any]] = []
    for gone in diff["removed"]:
        row = first.get((gone["zone"], gone["name"].casefold()), {})
        cats = [c for c in row.get("c") or [] if isinstance(c, str) and c]
        change: dict[str, Any] = {
            "action": "add",
            "card_name": gone["name"],
            "quantity": gone["quantity"],
            "zone": gone["zone"],
        }
        if cats:
            change["category"] = cats[0]
            change["categories"] = cats
        if row.get("s") and row.get("cn"):
            change.update(set_code=row["s"], collector_number=row["cn"])
        if row.get("f"):
            change["finish"] = row["f"]
        changes.append(change)
    for extra in diff["added"]:
        changes.append(
            {
                "action": "remove",
                "card_name": extra["name"],
                "quantity": extra["quantity"],
                "zone": extra["zone"],
            }
        )
    if not changes:
        raise DeckError("invalid", RESTORE_SAME)
    if len(changes) > MAX_CHANGES:
        raise DeckError("invalid", RESTORE_TOO_MANY.format(n=len(changes), most=MAX_CHANGES))
    return changes


def source_label(r: dict[str, Any]) -> str:
    src = r.get("source")
    return str(src.get("label") or "") if isinstance(src, dict) else str(r.get("source_label") or "")


PAIR_SETTING_UP = (
    "Another comparison of yours is still being set up, so nothing was started. Try again once it "
    "is set up and none of your reports is waiting for its games."
)
MORE_NO_FORGE = "Forge is not set up on this gateway, so no more games can be played."
MORE_NOT_ENDED = "More games can be added once this report's Forge games have finished."
MORE_NOT_THIS_ONE = (
    "More games can't be added to this report: it has no Forge games to add to, or it was made "
    "before this gateway kept what more games need. Run the report again."
)
MORE_NOT_RUN = (
    "This report's Forge games never played (its Forge section says why), so there are none to add "
    "to. Run the test again instead."
)
MORE_FULL = (
    f"This report already has {MAX_REPORT_FORGE_GAMES} Forge games, the most one report can hold. "
    "Run the report again for a fresh set."
)
MORE_PAIR_WAIT = (
    "More games go to both decks of this comparison, so the two stay even. They can be added once "
    "the other deck's Forge games have finished too."
)
MORE_PAIR_CANT = (
    "More games go to both decks of this comparison, so the two stay even, but the other deck's "
    "report can't take more. Run the comparison again."
)
MORE_PAIR_QUEUE = (
    "You already have at least one report waiting for Forge, and each member can have at most "
    f"{MAX_FORGE_WAITING} waiting. More games for both decks of this comparison need room for 2 more, so "
    "nothing was started. Try again once none of your reports is waiting."
)
MORE_QUEUE_FULL = (
    f"You already have {MAX_FORGE_WAITING} reports waiting for Forge, and each member can have at most "
    f"{MAX_FORGE_WAITING} waiting, so nothing was started. Try again once fewer than {MAX_FORGE_WAITING} "
    "of your reports are waiting."
)
MORE_REFUSALS = {
    "queue": MORE_QUEUE_FULL,
    "full": MORE_FULL,
    "forge_running": MORE_NOT_ENDED,
    "none": MORE_NOT_THIS_ONE,
    "notrun": MORE_NOT_RUN,
    "noforge": MORE_NO_FORGE,
    "pairwait": MORE_PAIR_WAIT,
    "paircant": MORE_PAIR_CANT,
    "pairqueue": MORE_PAIR_QUEUE,
    "setup": PAIR_SETTING_UP,
}


def more_reason(text: str) -> str:
    return next((code for code, t in MORE_REFUSALS.items() if t == text), "")


PAIR_SETTING_UP_SKIP = (
    "Another comparison of yours is still being set up and needs the rest of your Forge queue, so "
    "this report has no Forge games. Run the report again once that comparison is set up and fewer "
    f"than {MAX_FORGE_WAITING} of your reports are waiting."
)
NO_FORGE_TO_SHARE = (
    "That report has no Forge games, so there are no opponents to share. Run it again with Forge, then "
    "compare."
)
PAIR_LABEL = "Head to head"
PAIR_UNREAD = "The gateway could not read the other deck, so no report was made."
PAIR_NO_FORGE = (
    "compare_with needs Forge games, and this report has none (forge is false, Forge isn't set up on "
    "this gateway, or the deck has no commander)."
)
BOTH_PAIRINGS = (
    "compare_with and same_opponents_as each pick the opponents: use compare_with on the first deck's "
    "report and same_opponents_as on the second's, not both on one."
)


def _number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


GOLDFISH_TREND_KEYS = ("commander_cast_median_turn", "kill_median_turn", "kill_pct")
SETTING_KEYS = ("mode", "games", "seed", "until_turn", "engines")
_FORGE_NONE = ("skipped", "failed", "timeout", "cancelled", "lost")


def _forge_played(forge: dict[str, Any]) -> bool:
    return forge.get("state") not in _FORGE_NONE or _done_games(forge) > 0


def run_settings(stats: dict[str, Any], goldfish: Any, forge: Any) -> dict[str, Any]:
    asked = stats.get(RUN_KEY) if isinstance(stats.get(RUN_KEY), dict) else {}
    ran = goldfish_settings(goldfish)
    mode = asked.get("mode") if RUN_KEY in stats else sim_mode(stats)
    if ran.get("constructed"):
        mode = "constructed"
    engines = []
    if isinstance(goldfish, dict) and goldfish.get("ok"):
        engines.append("goldfish")
    if isinstance(forge, dict) and _forge_played(forge):
        engines.append("forge")
    out = {
        "mode": mode if mode in SIM_MODES else None,
        "games": ran.get("games") if ran.get("games") is not None else asked.get("games"),
        "seed": ran.get("seed") if ran.get("seed") is not None else asked.get("seed"),
        "until_turn": ran.get("until_turn") if ran.get("until_turn") is not None else asked.get("until_turn"),
        "engines": engines,
        "forge_games": forge.get("games_requested") if "forge" in engines else None,
    }
    if "goldfish" not in engines:
        out.update(games=None, seed=None, until_turn=None)
    if asked.get("snapshot_id"):
        out["snapshot_id"] = asked["snapshot_id"]
    return out


def _comparable(point: dict[str, Any]) -> tuple[Any, Any]:
    settings = point.get("settings") or {}
    return settings.get("mode"), settings.get("until_turn")


def settings_changes(series: list[dict[str, Any]]) -> list[dict[str, Any]]:
    out = []
    last: dict[str, Any] = {}
    for p in series:
        settings = p.get("settings") or {}
        changed = {}
        for key in SETTING_KEYS:
            value = settings.get(key)
            if value is None or value == []:
                continue
            if key in last and last[key] != value:
                changed[key] = [last[key], value]
            last[key] = value
        if changed:
            out.append({"report_id": p["report_id"], "taken_at": p["taken_at"], "changed": changed})
    return out


def report_status(
    goldfish: Any, validation: Any, forge: Any, solo: Any = None, *, testing: bool = False
) -> str:
    if testing:
        return "running"
    going = [
        x.get("state") for x in (forge, solo) if isinstance(x, dict) and x.get("state") not in FINAL_STATES
    ]
    if going:
        return "running" if "running" in going else "queued"
    parts = [bool(b.get("ok")) for b in (goldfish, validation) if isinstance(b, dict)]
    some = list(parts)
    if isinstance(forge, dict) and forge.get("reason") not in ("not_requested", "not_commander"):
        parts.append(forge.get("state") == "done")
        some.append(forge.get("state") == "done" or _done_games(forge) > 0)
    if isinstance(solo, dict) and solo.get("state") != "skipped":
        parts.append(solo.get("state") == "done")
        some.append(solo.get("state") == "done" or _done_games(solo) > 0)
    if parts and not any(some):
        return "failed"
    return "complete" if all(parts) else "partial"


_HEADLINES: dict[tuple[Any, ...], dict[str, Any]] = {}
_HEADLINES_MAX = 1024


def headline_numbers(d: dict[str, Any]) -> dict[str, Any]:
    key = (d.get("id"), d.get("taken_at"), len(d.get("goldfish_json") or ""), len(d.get("forge_json") or ""))
    hit = _HEADLINES.get(key)
    if hit is not None:
        return dict(hit)
    stats = deck_stats.stored(json.loads(d["stats_json"])) if d.get("stats_json") else {}
    goldfish = json.loads(d["goldfish_json"]) if d.get("goldfish_json") else None
    forge = json.loads(d["forge_json"]) if d.get("forge_json") else None
    forge = forge if isinstance(forge, dict) else {}
    res = forge.get("result") if isinstance(forge.get("result"), dict) else {}
    seats = [s for s in res.get("seats") or [] if isinstance(s, dict)]
    win = None
    if seats and isinstance(seats[0].get("win_rate"), (int, float)) and res.get("games"):
        low, high = (seats[0].get("win_rate_95") or [None, None])[:2]
        win = {
            "rate": float(seats[0]["win_rate"]),
            "lo": low if isinstance(low, (int, float)) else None,
            "hi": high if isinstance(high, (int, float)) else None,
            "games": res.get("games"),
            "opponents": len(seats) - 1,
        }
        win["enough"] = forge_enough(forge)
    g = parse_goldfish(goldfish) if isinstance(goldfish, dict) else None
    kill = None
    if g and g["ok"]:
        m = g.get("metrics") or {}
        k = m.get("kill") if isinstance(m.get("kill"), dict) else {}
        kill = k.get("median_among_reached")
        kill = float(kill) if isinstance(kill, (int, float)) and not isinstance(kill, bool) else None
    constructed = bool(g and g.get("format") == "constructed") or (
        RUN_KEY in stats and isinstance(stats[RUN_KEY], dict) and stats[RUN_KEY].get("mode") == "constructed"
    )
    commanders = stats.get("commanders") if isinstance(stats.get("commanders"), list) else []
    out = {
        "win": win,
        "forge_state": forge.get("state"),
        "forge_done": res.get("games") or 0,
        "forge_asked": forge.get("games_requested") or res.get("games_requested"),
        "kill_median_turn": kill,
        "kill_damage": 20 if constructed else 40,
        "constructed": constructed,
        "commander": _front_face(str(commanders[0])) if commanders and commanders[0] else None,
        "commander_turn": compared_numbers(goldfish).get("commander_turn") if goldfish else None,
    }
    if forge.get("state") in FINAL_STATES or not forge:
        if len(_HEADLINES) >= _HEADLINES_MAX:
            _HEADLINES.clear()
        _HEADLINES[key] = out
    return dict(out)


def _forge_not_asked(forge_json: Any) -> bool:
    if not forge_json:
        return True
    section = json.loads(forge_json) if isinstance(forge_json, str) else forge_json
    return isinstance(section, dict) and section.get("reason") == "not_requested"


def _cards_or_none(text: str) -> list[Any]:
    try:
        return list(parse_decklist(text))
    except DecklistError:
        return []


def _shared_link(shared: dict[str, Any]) -> dict[str, str]:
    return {k: shared[k] for k in ("report_id", "deck_name") if isinstance(shared.get(k), str)}


def _shared_id(section: dict[str, Any]) -> str | None:
    for link in (section.get("shared_with"), (section.get("opponent_choice") or {}).get("shared_with")):
        if isinstance(link, dict) and isinstance(link.get("report_id"), str):
            return link["report_id"]
    return None


def _number_or_zero(value: Any) -> float:
    return float(value) if _number(value) else 0.0


def _run_record(section: dict[str, Any]) -> dict[str, Any]:
    return {
        "seed": section.get("seed"),
        "seed_source": section.get("seed_source"),
        "games": section.get("games_requested"),
        "forge_version": section.get("forge_version"),
    }


def more_room(section: Any, most: int) -> tuple[int, str | None]:
    if not isinstance(section, dict) or not section.get("state"):
        return 0, MORE_NOT_THIS_ONE
    if section.get("state") not in FINAL_STATES:
        return 0, MORE_NOT_ENDED
    played = section.get("played") if isinstance(section.get("played"), list) else []
    if not played and section.get("state") in ("failed", "timeout", "cancelled", "lost"):
        return 0, MORE_NOT_RUN
    if not played or not section.get("deck_text") or len(section.get("seats") or []) < 2:
        return 0, MORE_NOT_THIS_ONE
    room = min(most, MAX_REPORT_FORGE_GAMES - len(played))
    if room <= 0:
        return 0, MORE_FULL
    return room, None


def solo_game_seconds(games: int, places: int, cap: int) -> int:
    rounds = max(1, -(-max(1, games) // max(1, places)))
    return max(min(SOLO_MIN_GAME_SECONDS, cap), min(cap, SOLO_BUDGET_SECONDS // rounds))


def _report_done(forge_state: Any, solo_state: Any) -> bool:
    return forge_state in FINAL_STATES and (solo_state is None or solo_state in FINAL_STATES)


def _waiting(section: dict[str, Any]) -> bool:
    return section.get("state") == "queued" and bool(section.get("waiting")) and not section.get("job_id")


def _resumed(section: dict[str, Any]) -> dict[str, Any] | None:
    if section.get("state") != "queued" or section.get("job_id") or section.get("waiting"):
        return None
    start = section.get("start")
    if not isinstance(start, dict) or not isinstance(start.get("text"), str):
        return None
    out = {k: v for k, v in section.items() if k != "starting"}
    out["waiting"] = True
    out.setdefault("queued_at", int(time.time()))
    return out


def _done_games(section: dict[str, Any]) -> int:
    games = (section.get("result") or {}).get("games")
    return games if isinstance(games, int) else 0


def elapsed_text(seconds: Any) -> str:
    seconds = max(0, int(seconds)) if isinstance(seconds, (int, float)) else 0
    if seconds < 60:
        return "under a minute"
    minutes = seconds // 60
    if minutes < 60:
        return f"{minutes} min"
    hours, minutes = divmod(minutes, 60)
    return f"{hours} h {minutes} min" if minutes else f"{hours} h"


def _pending(section: Any) -> bool:
    return isinstance(section, dict) and section.get("state") not in FINAL_STATES


def _since(section: dict[str, Any], fallback: Any) -> Any:
    for key in ("queued_at", "started_at"):
        if isinstance(section.get(key), (int, float)) and not isinstance(section.get(key), bool):
            return section[key]
    return fallback


def run_progress(
    *,
    research: bool,
    forge: Any,
    solo: Any,
    taken_at: Any,
    now: float | None = None,
) -> dict[str, Any] | None:
    now = time.time() if now is None else now
    out: dict[str, Any]
    if research:
        text = "The solo test is running on the research service."
        out = {"phase": "solo_test", "text": text, "since": taken_at}
    elif _pending(forge):
        assert isinstance(forge, dict)
        done, asked = _done_games(forge), forge.get("games_requested")
        out = {"since": _since(forge, taken_at), "games_done": done}
        if isinstance(asked, int):
            out["games_total"] = asked
        if _waiting(forge) and forge.get("engine_busy"):
            out.update(phase="forge_busy", text="Waiting for Forge, which is busy with other tests.")
        elif _waiting(forge):
            place = forge.get("position")
            ahead = f" (number {place} in your line)" if isinstance(place, int) and place > 1 else ""
            out.update(phase="waiting", text=f"Waiting for your earlier Forge test to finish{ahead}.")
        elif forge.get("state") == "queued" and not forge.get("job_id"):
            out.update(phase="starting", text="Handing the games to Forge.")
        elif forge.get("state") == "queued":
            out.update(phase="forge_queued", text="Waiting for Forge to start the games.")
        else:
            of = f"{done} of {plural(asked, 'game')}" if isinstance(asked, int) else plural(done, "game")
            out.update(phase="playing", text=f"Forge has played {of}.")
    elif _pending(solo):
        assert isinstance(solo, dict)
        done, asked = _done_games(solo), (solo.get("result") or {}).get("games_requested")
        asked = asked if isinstance(asked, int) else solo.get("games_requested")
        out = {"since": _since(solo, taken_at), "games_done": done}
        if isinstance(asked, int):
            out["games_total"] = asked
        if _waiting(solo):
            out.update(phase="solo_waiting", text="The Forge solo test is waiting its turn.")
        elif solo.get("state") == "queued" and not solo.get("job_id"):
            out.update(phase="solo_starting", text="Handing the Forge solo test to Forge.")
        elif solo.get("state") == "queued":
            out.update(phase="solo_queued", text="Waiting for Forge to start the solo test.")
        else:
            of = f"{done} of {asked}" if isinstance(asked, int) else str(done)
            out.update(phase="solo_playing", text=f"Forge has played {of} solo test games.")
    else:
        return None
    since = out.pop("since")
    elapsed = max(0, int(now - since)) if isinstance(since, (int, float)) else 0
    out["elapsed_seconds"] = elapsed
    out["elapsed_text"] = f"{elapsed_text(elapsed)} so far"
    return out


def _progress_line(row: dict[str, Any], forge: dict[str, Any], solo: Any = None) -> str:
    p = run_progress(
        research=row.get("research_state") == "running",
        forge=forge or None,
        solo=solo,
        taken_at=row.get("taken_at"),
    )
    if p is None:
        return "finishing"
    text = p["text"].rstrip(".")
    if not text.startswith("Forge"):
        text = text[:1].lower() + text[1:]
    return f"{text} · {p['elapsed_text']}"


def _games_left(section: dict[str, Any]) -> int:
    requested = section.get("games_requested")
    return max(0, requested - _done_games(section)) if isinstance(requested, int) else 0


def _compact(block: Any) -> Any:
    data = block.get("data") if isinstance(block, dict) else None
    if isinstance(data, dict) and set(data) == {"result"} and isinstance(data["result"], str):
        if data["result"][:60_000] == block.get("text"):
            return {k: v for k, v in block.items() if k != "data"}
    return block


def forge_status(section: dict[str, Any] | None) -> dict[str, Any] | None:
    if not isinstance(section, dict):
        return None
    out: dict[str, Any] = {
        "state": section.get("state"),
        "games_done": _done_games(section),
        "games_requested": section.get("games_requested"),
    }
    for key in (
        "job_id",
        "position",
        "waiting_for",
        "engine_busy",
        "retry_after",
        "expected_seconds",
        "expected_start_seconds",
        "reason",
        "note",
        "error",
    ):
        if section.get(key) is not None:
            out[key] = section[key]
    return out


def _succeeded(row: dict[str, Any]) -> bool:
    for key in ("goldfish_json", "validation_json"):
        block = row.get(key)
        if isinstance(block, str):
            block = json.loads(block)
        if block is not None and not block.get("ok"):
            return False
    return True


RUN_OPTIONS = ("annotations", "combos", "seed", "forge_seed", "until_turn", "opponents", "mulligan")
GATEWAY_OPTIONS = ("forge_seed",)
AB_OPTIONS = ("annotations", "annotations_a", "annotations_b", "combos", "seed", "until_turn")
AB_FLAGS = ("allow_different_commanders",)


STORED_NOTE = "The stored copy is under History (get_deck_report)."


def _stored_note(goldfish: dict[str, Any]) -> None:
    for holder, key in ((goldfish, "text"), (goldfish.get("data") or {}, "result")):
        value = holder.get(key)
        if isinstance(value, str) and FULL_REPORT in value and STORED_NOTE not in value:
            holder[key] = value.replace(FULL_REPORT, f"{FULL_REPORT} {STORED_NOTE}", 1)


def _keep_quantities(goldfish: dict[str, Any], text: str) -> None:
    if not goldfish.get("ok"):
        return
    try:
        cards = parse_decklist(text)
    except DecklistError:
        return
    copies: dict[str, int] = {}
    for c in cards:
        if c.zone == "main":
            name = _front_face(c.name) or c.name
            copies[name] = copies.get(name, 0) + c.quantity
    if copies:
        goldfish["quantities"] = copies


def _card_count(stats: dict[str, Any]) -> int | None:
    n = stats.get("card_count")
    return n if isinstance(n, int) and not isinstance(n, bool) else None


def _front_face(name: str | None) -> str | None:
    return name.split(" // ", 1)[0] if isinstance(name, str) else name


_ENTRY = re.compile(r"(.+?)( \(drawn \d+%\))(?:, |$)")


def _commander_aside(goldfish: dict[str, Any], commander: str | None) -> None:
    if not commander or not goldfish.get("ok"):
        return
    data = goldfish.get("data")
    metrics = data.get("metrics") if isinstance(data, dict) else None
    in_text = None if isinstance(metrics, dict) else _text_metrics(goldfish.get("text"))
    if in_text is not None:
        metrics = in_text[0].get("metrics")
    honesty = metrics.get("honesty") if isinstance(metrics, dict) else None
    if not isinstance(honesty, dict):
        return
    unrecognized = honesty.get("unrecognized")
    if not isinstance(unrecognized, list):
        return
    kept = [c for c in unrecognized if not (isinstance(c, dict) and c.get("name") == commander)]
    if len(kept) == len(unrecognized):
        return
    honesty["unrecognized"] = kept
    honesty["commander_note"] = (
        f"{commander} is cast from the command zone (never drawn); its abilities beyond combat are "
        "not modeled"
    )
    if in_text is not None:
        payload, start, end = in_text
        goldfish["text"] = goldfish["text"][:start] + json.dumps(payload) + goldfish["text"][end:]
    text = goldfish.get("text")
    if not isinstance(text, str):
        return
    lines = text.split("\n")
    for i, line in enumerate(lines):
        if not line.startswith("Unrecognized"):
            continue
        if i + 1 < len(lines) and lines[i + 1].startswith("- "):
            entries = _ENTRY.findall(lines[i + 1][2:])
            rest = [name + drawn for name, drawn in entries if name != commander]
            if ", ".join(n + d for n, d in entries) != lines[i + 1][2:] or len(rest) == len(entries):
                break
            lines[i + 1] = "- " + ", ".join(rest) if rest else "- (none)"
            lines[i] = re.sub(
                r"\b(\d+) cards?\b",
                lambda m: f"{int(m.group(1)) - 1} card{'' if int(m.group(1)) - 1 == 1 else 's'}",
                line,
                count=1,
            )
            lines.insert(i + 2, f"Commander — {honesty['commander_note']}")
        break
    goldfish["text"] = "\n".join(lines)


_METRICS_BLOCK = re.compile(r"^## Metrics\n```(?:json)?\n(.*?)\n```", re.M | re.S)


def _text_metrics(text: Any) -> tuple[dict[str, Any], int, int] | None:
    if not isinstance(text, str):
        return None
    m = _METRICS_BLOCK.search(text)
    if m is None:
        return None
    try:
        payload = json.loads(m.group(1))
    except ValueError:
        return None
    return (payload, m.start(1), m.end(1)) if isinstance(payload, dict) else None


def solo_coverage(goldfish: Any, *, deck_size: int | None = None) -> dict[str, Any] | None:
    if not isinstance(goldfish, dict) or not goldfish.get("ok"):
        return None
    g = parse_goldfish(goldfish, deck_size=deck_size)
    cov = coverage(g) if g else None
    if g is None or cov is None:
        return None
    size = cov["deck_size"]
    blank = size - cov["known"]
    honesty = (g.get("metrics") or {}).get("honesty")
    commander_aside = isinstance(honesty, dict) and bool(honesty.get("commander_note"))
    parts = [f"Played with their effect: {cov['modeled']} of the {size} cards in the test."]
    if blank:
        parts.append(
            f"{blank} card{'' if blank == 1 else 's'} {'was' if blank == 1 else 'were'} played without "
            "their effect"
            + (", and the commander's abilities beyond combat are not modeled" if commander_aside else "")
            + "."
        )
    elif commander_aside:
        parts.append("The commander's abilities beyond combat are not modeled.")
    models = [u["name"] for u in kept_models({"goldfish": goldfish})]
    if models:
        n = len(models)
        parts.append(
            f"This run used {n} saved card model{'' if n == 1 else 's'} ({', '.join(models)}), "
            "saved by any of your assistants."
        )
    if blank or commander_aside:
        parts.append(
            "Cards played without their effect make these numbers less reliable. With no opponents to "
            "interact, they usually look faster than the deck plays at a table."
        )
    return {
        "modeled": cov["modeled"],
        "known": cov["known"],
        "deck_size": size,
        "pct": cov["pct"],
        "played_without_effect": blank,
        "commander_modeled": not commander_aside,
        "saved_models": models,
        "note": " ".join(parts),
    }


SIDE_BY_SIDE_NOTE = (
    "The engines answer different questions. The solo test is the gateway's fast engine: it "
    "plays only the cards it models (its coverage) and nobody interacts, so its kill numbers usually "
    "look faster than the deck plays at a table, and less reliable with much of the deck played "
    "without effect. Forge solo plays every card by the full rules against opponents "
    "who do nothing: how fast the deck can win when nobody stops it. Forge against precons is real "
    "games against other decks, the closest to a table. When they disagree, the Forge numbers say "
    "more about the deck as it is; the solo test says more about its speed, read with its coverage."
)
FEW_GAMES_NOTE = " Forge against precons has too few games for its win rate to say much yet."


def side_by_side(
    goldfish: Any, forge: Any, forge_solo: Any, *, deck_size: int | None = None
) -> dict[str, Any] | None:
    out: dict[str, Any] = {}
    speed = speed_numbers(goldfish) if isinstance(goldfish, dict) and goldfish.get("ok") else {}
    cov = solo_coverage(goldfish, deck_size=deck_size)
    if speed.get("kill_pct") is not None or cov is not None:
        out["solo_test"] = {
            "plays": "the gateway's own engine, the cards it models",
            "kill_pct": speed.get("kill_pct"),
            "until_turn": speed.get("until_turn"),
            "kill_median_turn": speed.get("kill_median_turn"),
            **(
                {
                    "modeled": cov["modeled"],
                    "played_with_effect": f"{cov['modeled']} of the {cov['deck_size']} cards in the test",
                    "coverage_pct": cov["pct"],
                }
                if cov
                else {}
            ),
        }
    solo = forge_solo.get("result") if isinstance(forge_solo, dict) else None
    if isinstance(solo, dict) and solo.get("games"):
        out["forge_solo"] = {
            "plays": "Forge, every card by the full rules, against opponents who do nothing",
            **{k: solo.get(k) for k in ("games", "won_rate", "won_rate_95", "median_won_turn", "until_turn")},
        }
    res = forge.get("result") if isinstance(forge, dict) else None
    seats = (
        [x for x in (res or {}).get("seats") or [] if isinstance(x, dict)] if isinstance(res, dict) else []
    )
    if seats and isinstance(res, dict) and res.get("games"):
        out["forge_vs_precons"] = {
            "plays": "Forge, every card by the full rules, against Commander precons",
            "games": res.get("games"),
            "win_rate": seats[0].get("win_rate"),
            "win_rate_95": seats[0].get("win_rate_95"),
            "opponents": len(seats) - 1,
            "enough": forge_enough(forge),
        }
    if len(out) < 2:
        return None
    few = "forge_vs_precons" in out and not out["forge_vs_precons"]["enough"]
    out["note"] = SIDE_BY_SIDE_NOTE + (FEW_GAMES_NOTE if few else "")
    return out


def _list_commander(text: str) -> str | None:
    first = next((c for c in _cards_or_none(text) if c.zone == "main"), None)
    return _front_face(first.name) if first is not None else None


AB_COMMANDER_ENTRY = "{name} (commander, cast from the command zone; abilities beyond combat not modeled)"


def _ab_commanders_aside(goldfish: dict[str, Any], commanders: tuple[str | None, str | None]) -> None:
    text = goldfish.get("text")
    if not goldfish.get("ok") or not isinstance(text, str):
        return
    for side, commander in zip(("A", "B"), commanders, strict=True):
        if not commander:
            continue
        heading = f"## Honesty report — Deck {side}"
        start = text.find(heading)
        if start < 0:
            continue
        end = text.find("\n## ", start + len(heading))
        end = len(text) if end < 0 else end
        section = re.sub(
            rf"(?<![^\s,:]){re.escape(commander)} \(drawn \d+%\)",
            lambda _m, name=commander: AB_COMMANDER_ENTRY.format(name=name),
            text[start:end],
        )
        text = text[:start] + section + text[end:]
    goldfish["text"] = text


SIM_RESULT_MARKERS = {"goldfish_run": "## Metrics", "goldfish_ab": "## Deltas"}
NO_COMMANDER_TEXT = (
    "No solo test: a Commander deck needs its commander in the deck's Commander (premier) category. "
    "Put it there and run again."
)
SIM_MODES = ("commander", "constructed")
MIN_CONSTRUCTED = 60
SMALL_DECK_TEXT = (
    "No solo test: a deck without a commander is played as a 60-card game and needs at least "
    "{min} cards in the main deck (this one has {count}). For a Commander deck, put the "
    "commander in the deck's Commander (premier) category."
)
COMMANDER_SIZED = range(99, 102)
UNMARKED_COMMANDER_TEXT = (
    "No solo test: this {count}-card list has no set format and no commander, so it looks like a "
    "Commander deck with its commander unmarked. Put the commander in the deck's Commander "
    '(premier) category, or under a "Commander" heading in a pasted list, and run again.'
)
AB_SIZE_REFUSAL = "A/B decks must be the same size"
UNPAIRED_NOTE = (
    "Unpaired: the decks have different sizes ({a} and {b} cards), so they could not play the same "
    "games. Each played its own {games} games under the same seed: compare the two results side by "
    "side, but they are not game for game, so a small difference may be chance. Each deck's games "
    "are kept as a report of its own."
)
MIXED_MODES_TEXT = (
    "No comparison games: one deck has a commander and the other does not. The comparison plays "
    "two Commander decks or two 60-card decks."
)


def sim_mode(stats: dict[str, Any]) -> str:
    if stats.get("commanders"):
        return "commander"
    if stats.get("format") in deck_stats._COMMANDER_FORMATS:
        return NO_COMMANDER_TEXT
    count = stats.get("card_count") or 0
    if stats.get("format") in (None, "", "custom") and count in COMMANDER_SIZED:
        return UNMARKED_COMMANDER_TEXT.format(count=count)
    if count < MIN_CONSTRUCTED:
        return SMALL_DECK_TEXT.format(min=MIN_CONSTRUCTED, count=count)
    return "constructed"


def _sentence(text: str) -> str:
    text = text.strip()
    if not text:
        return ""
    text = text[0].upper() + text[1:]
    return text if text[-1] in ".!?" else text + "."


def _pair_bracket(deck: Any, stats: dict[str, Any], other: Deck | None) -> tuple[Any, ...]:
    own = forge_bracket(deck, stats)
    if other is None:
        return own
    theirs = forge_bracket(other, deck_stats.compute(other))
    if theirs[0] is not None and (own[0] is None or theirs[0] > own[0]):
        return (*theirs, other.name or f"Deck {other.id}", True)
    return (*own, None, True)


def forge_bracket(deck: Any, stats: dict[str, Any]) -> tuple[int | None, str | None]:
    own = getattr(deck, "edh_bracket", None)
    if isinstance(own, int) and not isinstance(own, bool) and 1 <= own <= 5:
        return own, "archidekt"
    est = (stats.get("bracket_estimate") or {}).get("bracket")
    if isinstance(est, int) and not isinstance(est, bool):
        return est, "estimate"
    return None, None


def _ab_options(options: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in options.items() if k in AB_OPTIONS}


PAIRED_A = "After the change"
PAIRED_B = "The deck now"


def _goldfish(options: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in options.items() if k not in GATEWAY_OPTIONS}


def _run_args(text: str, games: int, options: dict[str, Any], mode: str) -> dict[str, Any]:
    args = {"deck": text, "n": games, **options}
    if mode == "constructed":
        args["constructed"] = True
    return args


def sim_options(options: dict[str, Any] | None, *, ab: bool = False) -> dict[str, Any]:
    if not options:
        return {}
    if not isinstance(options, dict):
        raise DeckError("invalid", "Test options must be an object.")
    allowed = (*AB_OPTIONS, *AB_FLAGS) if ab else RUN_OPTIONS
    out = {k: v for k, v in options.items() if v is not None and v != [] and v != {}}
    unknown = sorted(k for k in out if k not in allowed)
    if unknown:
        raise DeckError("invalid", f"Unknown test option(s): {', '.join(unknown)}.")
    if len(json.dumps(out)) > 60_000:
        raise DeckError("too_large", "Test options larger than 60 kB.")
    for key, low, high in (
        ("opponents", 1, 5),
        ("until_turn", 1, 30),
        ("seed", -(2**63), 2**63 - 1),
        ("forge_seed", -(2**63), 2**63 - 1),
    ):
        if key in out and (not isinstance(out[key], int) or isinstance(out[key], bool)):
            raise DeckError("invalid", f"Test option {key} must be an integer.")
        if key in out and not low <= out[key] <= high:
            raise DeckError("invalid", f"Test option {key} must be from {low} to {high}.")
    for key in ("annotations", "annotations_a", "annotations_b", "combos"):
        if key in out and not isinstance(out[key], list):
            raise DeckError("invalid", f"Test option {key} must be a list.")
    if "mulligan" in out and not isinstance(out["mulligan"], dict):
        raise DeckError("invalid", "Test option mulligan must be an object.")
    return out


def deck_summary_for(deck: Deck) -> dict[str, Any]:
    return {
        "id": deck.id,
        "name": deck.name,
        "owner": deck.owner,
        "updated_at": deck.updated_at,
        "url": f"https://archidekt.com/decks/{deck.id}",
    }


__all__ = ["ReportService", "TREND_KEYS", "TREND_METRICS", "deck_summary_for", "sim_mode", "sim_options"]
