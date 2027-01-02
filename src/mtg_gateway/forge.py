from __future__ import annotations

import asyncio
import ipaddress
import logging
import math
import re
import secrets
import socket
import statistics
import time
from collections.abc import Awaitable, Callable
from typing import Any

import httpx

from . import dbwait, refusals
from .decklist import DecklistError, parse_decklist

logger = logging.getLogger(__name__)

DEFAULT_OPPONENTS = 3
GATEWAY_SEEDS = 2**53

JAVA_LOG = re.compile(r"\[[\d.]+s\]\[\w+")

FINAL_STATES = frozenset({"done", "failed", "timeout", "cancelled", "lost", "skipped"})
GIVE_UP_SECONDS = 4 * 3600
HEALTH_DEADLINE_SECONDS = 3.0
HEALTH_CACHE_SECONDS = 30.0
HEALTH_DOWN_CACHE_SECONDS = 5.0
LOOKUP_DEADLINE_SECONDS = 3.0
PINNED_SILENCE_SECONDS = 120.0
SILENT_CANCEL_SECONDS = 1800.0


OLD_FORGE_PARALLEL = 4


class ForgeError(Exception):
    def __init__(self, kind: str, message: str, detail: dict[str, Any] | None = None):
        super().__init__(message)
        self.kind = kind
        self.detail = detail or {}


def forge_deck(text: str) -> dict[str, Any]:
    try:
        cards = parse_decklist(text)
    except DecklistError as exc:
        raise ForgeError("invalid", f"Deck list could not be read: {refusals.sentence(exc)}") from exc
    commander: list[str] = []
    main: dict[str, int] = {}
    for c in cards:
        if c.zone != "main":
            continue
        if "Commander" in c.categories:
            commander.append(c.name)
        else:
            main[c.name] = main.get(c.name, 0) + c.quantity
    return {"commander": commander, "main": [[n, name] for name, n in main.items()]}


def wilson(wins: int, games: int) -> tuple[float, float]:
    if games <= 0:
        return (0.0, 0.0)
    z = 1.96
    p = wins / games
    centre = (p + z * z / (2 * games)) / (1 + z * z / games)
    half = z * math.sqrt(p * (1 - p) / games + z * z / (4 * games * games)) / (1 + z * z / games)
    return (round(max(0.0, centre - half), 4), round(min(1.0, centre + half), 4))


LOSS_KINDS = (
    ("damage from generals", "commander damage"),
    ("life total", "life"),
    ("poison", "poison"),
    ("library", "empty library"),
    ("conced", "conceded"),
)
MAX_GAMES_LISTED = 50


def loss_kind(why: Any) -> str:
    text = str(why or "").casefold()
    return next((kind for key, kind in LOSS_KINDS if key in text), "other")


def summarise(job: dict[str, Any], seats: list[str]) -> dict[str, Any]:
    results = job.get("results") or []
    games = len(results)

    def seated(r: dict[str, Any]) -> bool:
        w = r.get("winner")
        return isinstance(w, int) and not isinstance(w, bool) and 1 <= w and (not seats or w <= len(seats))

    out: dict[str, Any] = {
        "games": games,
        "games_requested": job.get("games_requested"),
        "draws": sum(1 for r in results if r.get("draw")),
        "stopped_slow": sum(1 for r in results if r.get("stopped_slow")),
        "seats": [],
    }
    for i, name in enumerate(seats, start=1):
        wins = sum(1 for r in results if r.get("winner") == i)
        low, high = wilson(wins, games)
        losses: dict[str, int] = {}
        for r in results:
            lost = r.get("lost") if isinstance(r.get("lost"), dict) else {}
            if str(i) in lost:
                kind = loss_kind(lost[str(i)])
                losses[kind] = losses.get(kind, 0) + 1
        out["seats"].append(
            {
                "seat": i,
                "deck": name,
                "wins": wins,
                "win_rate": round(wins / games, 4) if games else None,
                "win_rate_95": [low, high],
                **({"losses": losses} if losses else {}),
            }
        )
    times = [r["ms"] for r in results if isinstance(r.get("ms"), int)]
    if times:
        out["average_game_seconds"] = round(sum(times) / len(times) / 1000, 1)
        out["median_game_seconds"] = round(statistics.median(times) / 1000, 1)
    turns = [r["turn"] for r in results if isinstance(r.get("turn"), int) and not isinstance(r["turn"], bool)]
    if turns:
        out["median_turn"] = statistics.median(turns)
        out["turns_range"] = [min(turns), max(turns)]
    out["ended"] = {
        "won": sum(1 for r in results if seated(r)),
        "draw": sum(1 for r in results if r.get("draw") and not r.get("stopped_slow")),
        "time_limit": out["stopped_slow"],
        "unread": sum(
            1
            for r in results
            if r.get("unparsed") or (r.get("winner") is not None and not seated(r) and not r.get("draw"))
        ),
    }
    out["game_list"] = [
        {
            "game": r.get("game"),
            "seconds": round(r["ms"] / 1000, 1) if isinstance(r.get("ms"), int) else None,
            "turn": r.get("turn") if isinstance(r.get("turn"), int) else None,
            "winner": r.get("winner") if seated(r) else None,
            "ended": "time_limit"
            if r.get("stopped_slow")
            else "draw"
            if r.get("draw")
            else "won"
            if seated(r)
            else "unread",
        }
        for r in results[:MAX_GAMES_LISTED]
        if isinstance(r, dict)
    ]
    unparsed = [r["unparsed"] for r in results if r.get("unparsed")]
    if unparsed:
        out["unparsed_results"] = unparsed[:10]
    return out


FORGE_RESTARTED = "Forge restarted before this run finished."
MORE_GONE = (
    "Some of this report's opponents are no longer in this gateway's Forge ({gone}), so more games "
    "can't be played at the same table. Run the report (or its comparison) again."
)
FORGE_SILENT = "Forge stopped answering about this run."
FORGE_NO_ANSWER = (
    "Forge didn't answer in time. The games may be running there anyway, so wait a while before you run "
    "the test again."
)
FORGE_ERROR = "Forge had a problem answering, so no Forge games were played."
FORGE_ERROR_AT_START = (
    "Forge had a problem answering. The games may be running there anyway, so wait a while before you "
    "run the test again."
)
FORGE_NOT_REACHED = (httpx.ConnectError, httpx.ConnectTimeout, httpx.PoolTimeout, httpx.UnsupportedProtocol)
FORGE_UNREACHABLE = "Forge couldn't be reached, so no Forge games were played. Run the test again later."


async def _addresses(host: str, port: int) -> list[str]:
    infos = await asyncio.get_running_loop().getaddrinfo(host, port, type=socket.SOCK_STREAM)
    return [str(info[4][0]) for info in infos]


class ForgeClient:
    def __init__(
        self,
        base_url: str,
        *,
        timeout: float = 15.0,
        transport: httpx.AsyncBaseTransport | None = None,
        resolver: Callable[[str, int], Awaitable[list[str]]] | None = None,
    ):
        self.base_url = base_url.rstrip("/")
        self._client = httpx.AsyncClient(base_url=self.base_url, timeout=timeout, transport=transport)
        self._health: tuple[float, bool] = (0.0, False)
        self._health_lock = asyncio.Lock()
        self._timeout, self._transport = timeout, transport
        self._resolver = resolver or (_addresses if transport is None else None)
        url = httpx.URL(self.base_url)
        self._scheme, self._host = url.scheme, url.host
        self._port = url.port or (443 if url.scheme == "https" else 80)
        self._copies: dict[str, ForgeClient] = {}

    def _copy_url(self, address: str) -> str:
        host = f"[{address}]" if ":" in address else address
        return f"{self._scheme}://{host}:{self._port}"

    async def _lookup(self) -> list[str] | None:
        if self._resolver is None:
            return None
        try:
            ipaddress.ip_address(self._host)
            return None
        except ValueError:
            pass
        try:
            found = await asyncio.wait_for(self._resolver(self._host, self._port), LOOKUP_DEADLINE_SECONDS)
        except Exception as exc:
            logger.info("looking up Forge's copies failed: %s", type(exc).__name__)
            return None
        return sorted(set(found))

    async def copies(self) -> list[str]:
        found = await self._lookup()
        if not found:
            return []
        if all(ipaddress.ip_address(a.split("%")[0]).is_loopback for a in found):
            return []
        return [self._copy_url(a) for a in found] if len(found) > 1 else []

    async def has_copy(self, url: Any) -> bool | None:
        found = await self._lookup()
        if found is None:
            return None
        pinned = self.at(url)
        return pinned is not None and pinned.base_url in {self._copy_url(a) for a in found}

    def at(self, url: Any) -> ForgeClient | None:
        if not isinstance(url, str):
            return None
        try:
            parsed = httpx.URL(url)
            ipaddress.ip_address(parsed.host)
        except (ValueError, TypeError, httpx.InvalidURL):
            return None
        if (
            parsed.scheme != self._scheme
            or (parsed.port or self._port) != self._port
            or parsed.path not in ("", "/")
        ):
            return None
        clean = self._copy_url(parsed.host)
        if clean not in self._copies:
            self._copies[clean] = ForgeClient(clean, timeout=self._timeout, transport=self._transport)
        return self._copies[clean]

    async def pick(self, urls: list[str] | None = None) -> tuple[ForgeClient, str | None, int]:
        urls = await self.copies() if urls is None else urls
        if not urls:
            return self, None, 1

        async def load(url: str) -> tuple[Any, ...] | None:
            client = self.at(url)
            try:
                h = await asyncio.wait_for(client.health(), HEALTH_DEADLINE_SECONDS) if client else None
            except Exception:
                return None
            if not isinstance(h, dict) or h.get("status") != "ok":
                return None
            free = h.get("free_places")
            if not isinstance(free, int):
                free = 0 if h.get("busy") else 1
            queued = h.get("queued") if isinstance(h.get("queued"), int) else 0
            return (-free, queued)

        scores = await asyncio.gather(*(load(u) for u in urls))
        ranked = sorted((s, i) for i, s in enumerate(scores) if s is not None)
        best = urls[ranked[0][1]] if ranked else urls[0]
        client = self.at(best)
        assert client is not None
        return client, best, len(urls)

    @property
    def last_health(self) -> tuple[float, bool]:
        return self._health

    async def _call(self, method: str, path: str, body: dict[str, Any] | None = None) -> dict[str, Any]:
        starts = (method, path) == ("POST", "/jobs")
        try:
            r = await self._client.request(method, path, json=body)
        except httpx.HTTPError as exc:
            await dbwait.settle()
            logger.info("Forge did not answer %s %s: %s", method, path, type(exc).__name__)
            lost = starts and not isinstance(exc, FORGE_NOT_REACHED)
            raise ForgeError("unavailable", FORGE_NO_ANSWER if lost else FORGE_UNREACHABLE) from exc
        await dbwait.settle()
        try:
            data = r.json()
        except ValueError:
            data = {}
        if r.status_code == 404:
            raise ForgeError("not_found", data.get("error") or "not found")
        if r.status_code == 422:
            raise ForgeError("unknown_cards", "Forge does not have some of these cards.", data)
        if r.status_code == 429:
            raise ForgeError("busy", "Forge's queue is full. Try again later.")
        if r.status_code >= 400:
            if r.status_code >= 500 and not data.get("error"):
                raise ForgeError("unavailable", FORGE_ERROR_AT_START if starts else FORGE_ERROR)
            raise ForgeError("invalid", data.get("error") or "Forge refused the request.")
        return data

    async def health(self) -> dict[str, Any]:
        return await self._call("GET", "/health")

    async def healthy(self) -> bool:
        at, ok = self._health
        if time.time() - at < (HEALTH_CACHE_SECONDS if ok else HEALTH_DOWN_CACHE_SECONDS):
            return ok
        async with self._health_lock:
            at, ok = self._health
            if time.time() - at < (HEALTH_CACHE_SECONDS if ok else HEALTH_DOWN_CACHE_SECONDS):
                return ok
            try:
                reply = await asyncio.wait_for(self.health(), HEALTH_DEADLINE_SECONDS)
                ok = isinstance(reply, dict) and reply.get("status") == "ok"
            except Exception as exc:
                logger.warning("health check: Forge is not answering: %s", type(exc).__name__)
                ok = False
            self._health = (time.time(), ok)
            return ok

    async def precons(self) -> list[dict[str, Any]]:
        return (await self._call("GET", "/precons")).get("precons") or []

    async def check(self, names: list[str]) -> dict[str, str | None]:
        resolved: dict[str, str | None] = {}
        for i in range(0, len(names), 500):
            resolved.update((await self._call("POST", "/check", {"names": names[i : i + 500]}))["resolved"])
        return resolved

    async def start(
        self,
        decks: list[dict[str, Any]],
        games: int,
        fmt: str = "Commander",
        seed: int | None = None,
        parallel: int = 1,
        solo: dict[str, int] | None = None,
    ) -> dict[str, Any]:
        body: dict[str, Any] = {"decks": decks, "games": games, "format": fmt}
        if solo is not None:
            body["solo"] = solo
        if seed is not None:
            body["seed"] = seed
        if parallel > 1:
            body["parallel"] = parallel
        try:
            return await self._call("POST", "/jobs", body)
        except ForgeError as exc:
            if parallel <= OLD_FORGE_PARALLEL or exc.kind != "invalid" or "parallel" not in str(exc):
                raise
            body["parallel"] = OLD_FORGE_PARALLEL
            return await self._call("POST", "/jobs", body)

    async def job(self, job_id: str) -> dict[str, Any]:
        return await self._call("GET", f"/jobs/{job_id}")

    async def cancel(self, job_id: str) -> dict[str, Any]:
        return await self._call("DELETE", f"/jobs/{job_id}")


BRACKET_SOURCES = {
    "archidekt": "the bracket set on the deck in Archidekt",
    "estimate": "Archidekt's estimate from cards",
}


def _source_text(source: str | None, deck: str | None) -> str:
    if deck and source == "archidekt":
        return f"the bracket set on {deck} in Archidekt"
    if deck and source == "estimate":
        return f"Archidekt's estimate from cards for {deck}"
    return BRACKET_SOURCES.get(source or "", f"{deck}'s bracket" if deck else "the deck's bracket")


def pick_opponents(
    precons: list[dict[str, Any]], bracket: int | None, source: str | None, *, deck: str | None = None
) -> tuple[list[str], dict[str, Any]]:
    newest = [p["name"] for p in precons][:DEFAULT_OPPONENTS]
    rated = [p for p in precons if isinstance(p.get("bracket"), int)]
    if bracket is None:
        lead = f"There is no bracket for {deck}" if deck else "The deck has no bracket"
        return newest, {
            "rule": "newest",
            "note": f"{lead} (none set in Archidekt and no estimate), so the newest precons play.",
        }
    why = _source_text(source, deck)
    lead = (
        f"{why[0].upper()}{why[1:]} is bracket {bracket}"
        if source == "estimate"
        else f"Bracket {bracket} ({why})"
    )
    if not rated:
        return newest, {
            "bracket": bracket,
            "source": source,
            "rule": "newest",
            "note": f"{lead}, but the precons in this gateway's version of Forge carry no bracket, so "
            "the newest precons play. A newer version of Forge matches opponents by bracket.",
        }
    order = sorted(range(len(rated)), key=lambda i: (abs(rated[i]["bracket"] - bracket), i))
    chosen = [rated[i] for i in order[:DEFAULT_OPPONENTS]]
    exact = sum(1 for p in chosen if p["bracket"] == bracket)
    if exact == len(chosen):
        note = f"Opponents are bracket {bracket} precons, matching {why}."
    else:
        others = sorted({p["bracket"] for p in chosen if p["bracket"] != bracket})
        nearest = f"the nearest bracket{'s' if len(others) != 1 else ''} ({', '.join(map(str, others))})"
        if exact:
            have = f"{exact} bracket {bracket} precon{'s are' if exact != 1 else ' is'} here"
            note = f"{lead}: only {have}; the rest come from {nearest}."
        else:
            note = f"{lead}: no bracket {bracket} precon is here, so {nearest} play."
    return [p["name"] for p in chosen], {
        "bracket": bracket,
        "source": source,
        "rule": "bracket" if exact == len(chosen) else "nearest",
        "opponent_brackets": {p["name"]: p["bracket"] for p in chosen},
        "note": note,
    }


PAIR_LEAD = "Opponents for this comparison are picked for the higher of the two decks' brackets."
PAIR_NO_BRACKET = (
    "Neither deck has a bracket (none set in Archidekt and no estimate), so the newest precons play."
)


def pair_choice(choice: dict[str, Any], bracket: int | None) -> dict[str, Any]:
    note = PAIR_NO_BRACKET if bracket is None else f"{PAIR_LEAD} {choice['note']}"
    return {**choice, "pair": True, "note": note}


def bracket_parts(value: Any) -> tuple[int | None, str | None, str | None, bool]:
    parts = list(value) if isinstance(value, (list, tuple)) else []
    parts += [None] * (4 - len(parts))
    level, source, of_deck, pair = parts[:4]
    return (
        level if isinstance(level, int) and not isinstance(level, bool) else None,
        source if isinstance(source, str) else None,
        of_deck if isinstance(of_deck, str) and of_deck else None,
        pair is True,
    )


def shared_opponents(
    precons: list[dict[str, Any]], shared: dict[str, Any]
) -> tuple[list[str] | None, dict[str, Any]]:
    deck = str(shared.get("deck_name") or "the other deck")
    link = {k: shared[k] for k in ("report_id", "deck_name") if isinstance(shared.get(k), str)}
    opponents = shared.get("opponents")
    if isinstance(opponents, list) and opponents and all(isinstance(o, str) for o in opponents):
        have = {p["name"] for p in precons}
        gone = [o for o in opponents if o not in have]
        if gone:
            return None, {
                "rule": "shared",
                "shared_with": link,
                "note": f"Some of {deck}'s opponents are no longer in this Forge ({', '.join(gone)}), "
                "so this run cannot seat the same table. Run both reports again to compare them.",
            }
        by_name = {p["name"]: p for p in precons}
        brackets = {o: by_name[o]["bracket"] for o in opponents if isinstance(by_name[o].get("bracket"), int)}
        how = ", picked for the higher of the two decks' brackets," if shared.get("pair") else ","
        return list(opponents), {
            "rule": "shared",
            "shared_with": link,
            **({"opponent_brackets": brackets} if brackets else {}),
            **({"pair": True} if shared.get("pair") else {}),
            "note": f"The same opponents as {deck}'s Forge games{how} so both decks met the same table.",
        }
    level, source, of_deck, pair = bracket_parts(shared.get("bracket"))
    chosen, picked = pick_opponents(precons, level, source, deck=of_deck or deck)
    if pair:
        picked = pair_choice(picked, level)
    return chosen, {
        **picked,
        "rule": "shared",
        "shared_with": link,
        "note": f"The same opponents {deck}'s Forge games get, so both decks meet the same table. "
        f"{picked['note']}",
    }


async def start_run(
    client: ForgeClient,
    deck_text: str,
    deck_name: str,
    *,
    games: int,
    seed: int | None = None,
    bracket: int | None = None,
    bracket_source: str | None = None,
    bracket_deck: str | None = None,
    pair: bool = False,
    parallel: int = 1,
    shared: dict[str, Any] | None = None,
    more: dict[str, Any] | None = None,
) -> dict[str, Any]:
    deck = forge_deck(deck_text)
    if not deck["commander"]:
        return {
            "state": "failed",
            "error": "Forge plays Commander games against Commander precons, and this deck has no "
            "card in a Commander category, so Forge doesn't run it.",
        }
    names = list(dict.fromkeys(deck["commander"] + [name for _, name in deck["main"]]))
    resolved = await client.check(names)
    not_played = sorted(n for n in names if not resolved.get(n))
    if any(not resolved.get(c) for c in deck["commander"]):
        return {
            "state": "failed",
            "not_played": not_played,
            "error": "Forge does not have this deck's commander, so it can't run the game.",
        }
    deck["main"] = [[n, name] for n, name in deck["main"] if resolved.get(name)]
    precons = [p for p in await client.precons() if isinstance(p, dict) and isinstance(p.get("name"), str)]
    if more is not None:
        chosen, choice = list(more.get("opponents") or []), dict(more.get("choice") or {})
        gone = [o for o in chosen if o not in {p["name"] for p in precons}]
        if gone:
            return {"state": "failed", "error": MORE_GONE.format(gone=", ".join(gone))}
    elif shared is not None:
        chosen, choice = shared_opponents(precons, shared)
        if chosen is None:
            return {"state": "failed", "error": choice["note"], "opponent_choice": choice}
    else:
        chosen, choice = pick_opponents(precons, bracket, bracket_source, deck=bracket_deck)
        if pair:
            choice = pair_choice(choice, bracket)
    if not chosen:
        return {"state": "failed", "error": "Forge has no opponent decks."}
    seats = [deck_name, *chosen]
    source = "request" if seed is not None else "gateway"
    if seed is None:
        seed = secrets.randbelow(GATEWAY_SEEDS)
    forge_seed = seed % 2**63
    job = await client.start(
        [deck, *({"precon": p} for p in chosen)], games, seed=forge_seed, parallel=max(1, parallel)
    )
    return {
        "state": job.get("state", "queued"),
        "seed": seed,
        "seed_source": source,
        **({"forge_seed": forge_seed} if forge_seed != seed else {}),
        "job_id": job["id"],
        "seats": seats,
        "opponent_choice": choice,
        "not_played": not_played,
        "games_requested": games,
        "forge_version": job.get("forge_version"),
        "deck_text": deck_text,
        **({"parallel": job["parallel"]} if isinstance(job.get("parallel"), int) else {}),
        **({"max_parallel": job["max_parallel"]} if isinstance(job.get("max_parallel"), int) else {}),
        "started_at": int(time.time()),
    }


async def refresh(
    client: ForgeClient,
    section: dict[str, Any],
    *,
    pinned_gone: Callable[[], Awaitable[bool]] | None = None,
    give_up: float = GIVE_UP_SECONDS,
) -> dict[str, Any]:
    if section.get("state") in FINAL_STATES or not section.get("job_id"):
        return section
    try:
        job = await client.job(section["job_id"])
        if not isinstance(job, dict) or job.get("state") not in {"queued", "running", *FINAL_STATES}:
            raise ForgeError("invalid", "Forge gave an unexpected answer.")
    except ForgeError as exc:
        now = time.time()
        if now - section.get("started_at", now) > give_up:
            return {**section, "state": "lost", "error": FORGE_SILENT}
        if exc.kind == "not_found":
            return {**section, "state": "lost", "error": FORGE_RESTARTED}
        if pinned_gone is not None and exc.kind == "unavailable":
            if await pinned_gone():
                return {**section, "state": "lost", "error": FORGE_RESTARTED}
            since = section.get("unanswered_since")
            since = since if isinstance(since, (int, float)) else int(now)
            if now - since >= PINNED_SILENCE_SECONDS:
                return {**section, "state": "lost", "error": FORGE_SILENT}
            return {**section, "unanswered_since": since}
        return section
    earlier = [r for r in section.get("earlier") or [] if isinstance(r, dict)]
    offset = max([0, *(r["game"] for r in earlier if isinstance(r.get("game"), int))])
    played = earlier + [
        {**r, "game": offset + r["game"]} if isinstance(r.get("game"), int) else r
        for r in job.get("results") or []
        if isinstance(r, dict)
    ]
    asked = section.get("games_requested") if earlier else job.get("games_requested")
    solo = section.get("solo")
    out = {
        **section,
        "state": job["state"],
        "result": summarise_solo(played, asked, solo)
        if isinstance(solo, dict)
        else summarise({**job, "results": played, "games_requested": asked}, section.get("seats") or []),
        "played": played,
    }
    out.pop("unanswered_since", None)
    problems = [p for p in job.get("load_problems") or [] if not JAVA_LOG.match(str(p))]
    if problems:
        out["load_problems"] = problems
    if job["state"] in ("failed", "timeout"):
        out["log_tail"] = (job.get("log_tail") or [])[-15:]
    elif job["state"] == "done" and isinstance(own := section.get("games_requested"), int):
        back = {r["game"] for r in played if isinstance(r.get("game"), int)}
        missing = [g for g in range(1, own + 1) if g not in back]
        if missing and len(back) < own:
            out["no_result_games"] = missing
            out["log_tail"] = (job.get("log_tail") or [])[-15:]
    return out


SOLO_UNTIL_TURN = 10
SOLO_MAX_TURN = 30
SOLO_OPPONENTS = {"Commander": 3, "Constructed": 1}
SOLO_TOO_OLD = "This gateway's Forge is too old for the Forge solo test, so this report has none."


def _median(values: list[int]) -> float | int | None:
    return statistics.median(values) if values else None


def _per_turn(rows: list[list[int]], turns: int) -> list[float]:
    out: list[float] = []
    for t in range(turns):
        seen = [r[t] for r in rows if len(r) > t]
        if not seen:
            break
        out.append(round(sum(seen) / len(seen), 2))
    return out


def summarise_solo(results: list[dict[str, Any]], asked: Any, solo: dict[str, Any]) -> dict[str, Any]:

    def unfinished(r: dict[str, Any]) -> bool:
        return bool(r.get("stopped_slow")) and not r.get("turn_limit") and r["solo"].get("won_turn") is None

    read = [r for r in results if isinstance(r, dict) and isinstance(r.get("solo"), dict)]
    views = [r["solo"] for r in read if not unfinished(r)]

    def ints(key: str) -> list[int]:
        return [v[key] for v in views if isinstance(v.get(key), int) and not isinstance(v[key], bool)]

    def series(key: str) -> list[list[int]]:
        return [[n for n in v[key] if isinstance(n, int)] for v in views if isinstance(v.get(key), list)]

    until = solo.get("until_turn") if isinstance(solo.get("until_turn"), int) else SOLO_UNTIL_TURN
    won = ints("won_turn")
    games = len(views)
    out: dict[str, Any] = {
        "games": games,
        "games_requested": asked,
        "until_turn": until,
        "opponents": solo.get("opponents"),
        "won": len(won),
        "won_rate": round(len(won) / games, 4) if games else None,
        "won_rate_95": list(wilson(len(won), games)),
        "median_won_turn": _median(won),
        "won_turn_range": [min(won), max(won)] if won else None,
        "median_commander_turn": _median(ints("commander_cast_turn")),
        "median_first_out_turn": _median(ints("first_out_turn")),
        "mulligans": sum(1 for k in ints("kept") if k < 7),
        "lands_by_turn": _per_turn(series("lands_by_turn"), until),
        "casts_by_turn": _per_turn(series("casts_by_turn"), until),
        "damage_by_turn": _per_turn(series("damage_by_turn"), until),
        "unfinished": len(read) - len(views),
    }
    unread = sum(1 for r in results if isinstance(r, dict) and not isinstance(r.get("solo"), dict))
    if unread:
        out["unread"] = unread
    return out


async def start_solo_run(
    client: ForgeClient,
    deck_text: str,
    deck_name: str,
    *,
    games: int,
    until_turn: int = SOLO_UNTIL_TURN,
    game_seconds: int | None = None,
    seed: int | None = None,
    parallel: int = 1,
) -> dict[str, Any]:
    if not 1 <= until_turn <= SOLO_MAX_TURN:
        raise ForgeError("invalid", f"until_turn must be from 1 to {SOLO_MAX_TURN}.")
    deck = forge_deck(deck_text)
    fmt = "Commander" if deck["commander"] else "Constructed"
    names = list(dict.fromkeys(deck["commander"] + [name for _, name in deck["main"]]))
    resolved = await client.check(names)
    not_played = sorted(n for n in names if not resolved.get(n))
    if any(not resolved.get(c) for c in deck["commander"]):
        return {
            "state": "failed",
            "not_played": not_played,
            "error": "Forge does not have this deck's commander, so it can't run the game.",
        }
    deck["main"] = [[n, name] for n, name in deck["main"] if resolved.get(name)]
    solo = {"opponents": SOLO_OPPONENTS[fmt], "until_turn": until_turn}
    if game_seconds is not None:
        solo["game_seconds"] = game_seconds
    source = "request" if seed is not None else "gateway"
    if seed is None:
        seed = secrets.randbelow(GATEWAY_SEEDS)
    forge_seed = seed % 2**63
    try:
        job = await client.start([deck], games, fmt, seed=forge_seed, parallel=max(1, parallel), solo=solo)
    except ForgeError as exc:
        if exc.kind == "invalid" and "decks must list" in str(exc):
            return {"state": "skipped", "not_played": not_played, "error": SOLO_TOO_OLD}
        raise
    return {
        "state": job.get("state", "queued"),
        "solo": solo,
        "format": fmt,
        "seed": seed,
        "seed_source": source,
        **({"forge_seed": forge_seed} if forge_seed != seed else {}),
        "job_id": job["id"],
        "seats": [deck_name],
        "not_played": not_played,
        "games_requested": games,
        "forge_version": job.get("forge_version"),
        **({"parallel": job["parallel"]} if isinstance(job.get("parallel"), int) else {}),
        "started_at": int(time.time()),
    }
