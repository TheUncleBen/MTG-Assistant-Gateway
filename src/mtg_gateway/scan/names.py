from __future__ import annotations

import asyncio
import logging
import time
import unicodedata
from collections import OrderedDict
from collections.abc import Callable
from typing import Any

logger = logging.getLogger("mtg_gateway.scan.names")

CATALOG_TTL = 24 * 3600
RETRY_AFTER_FAILURE = 600
MAX_SUGGESTIONS = 20
NARROW_KEEP = 64


TOKEN_NAMES = tuple(
    n.strip()
    for n in """
Treasure, Food, Clue, Blood, Map, Powerstone, Gold, Shard, Junk, Incubator, Walker, Lander,
Mutagen, Gift, Copy, Emblem, The Monarch, The Initiative, City's Blessing, Day // Night,
Energy Reserve, Poison Counter, Eldrazi Spawn, Eldrazi Scion, Servo, Thopter, Construct, Myr,
Golem, Germ, Saproling, Soldier, Spirit, Zombie, Zombie Army, Goblin, Beast, Elf Warrior,
Elf Druid, Insect, Squirrel, Rat, Bird, Cat, Dog, Wolf, Bear, Boar, Elephant, Ox, Rhino,
Dinosaur, Dragon, Angel, Demon, Devil, Human, Human Soldier, Human Warrior, Human Cleric, Knight,
Warrior, Cleric, Wizard, Rogue, Pirate, Vampire, Faerie, Faerie Rogue, Elemental, Plant,
Treefolk, Ooze, Hydra, Wurm, Snake, Fish, Octopus, Kraken, Shark, Horror, Illusion, Shapeshifter,
Satyr, Centaur, Gnome, Monk, Samurai, Ninja, Rabbit, Bat, Frog, Lizard, Mouse, Otter, Raccoon,
Hippo, Spider, Scarecrow, Gargoyle, Phyrexian Germ, Phyrexian Mite, Phyrexian Golem, Pest,
Inkling, Fractal, Spirit Cleric, Wall, Kobold, Dwarf, Orc Army, Citizen, Detective, Mercenary,
Survivor, Assassin
""".split(",")
)

_JOINERS = str.maketrans("-'\u2019,", "    ")


def fold(text: str) -> str:
    nfkd = unicodedata.normalize("NFKD", text)
    plain = "".join(c for c in nfkd if not unicodedata.combining(c)).casefold()
    return " ".join(plain.translate(_JOINERS).split())


def rank(folded: str, q: str) -> int | None:
    at = folded.find(q)
    if at < 0:
        return None
    if at == 0:
        return 0
    while at > 0 and folded[at - 1].isalnum():
        at = folded.find(q, at + 1)
        if at < 0:
            return 2
    return 1


def _sort_key(name: str) -> tuple[str, str]:
    folded = fold(name)
    return ("".join(c for c in folded if c.isalnum() or c == " "), folded)


class NameCatalog:
    def __init__(
        self,
        scryfall: Callable[[], Any],
        *,
        ttl: float = CATALOG_TTL,
        local: Callable[[], list[str]] | None = None,
    ):
        self._scryfall = scryfall
        self._local = local
        self.from_copy = False
        self.ttl = ttl
        self._names: list[str] = []
        self._folded: list[str] = []
        self._loaded_at = 0.0
        self._next_try = 0.0
        self._task: asyncio.Task[None] | None = None
        self._hits: OrderedDict[str, list[int]] = OrderedDict()
        self._known: set[str] | None = None
        self._token: list[bool] = []

    @property
    def loaded(self) -> bool:
        return bool(self._names)

    @property
    def size(self) -> int:
        return len(self._names)

    @property
    def age(self) -> float:
        return time.monotonic() - self._loaded_at if self._names else float("inf")

    def set_names(self, names: list[str]) -> None:
        cards = set(names)
        self._names = sorted(cards | set(TOKEN_NAMES), key=_sort_key)
        self._folded = [fold(n) for n in self._names]
        self._token = [n not in cards for n in self._names]
        self._hits.clear()
        self._known = None
        self._loaded_at = time.monotonic()
        self.from_copy = False

    def ensure(self) -> None:
        fresh = self._names and self.age < self.ttl and not self.from_copy
        if fresh or time.monotonic() < self._next_try:
            return
        if self._task is not None and not self._task.done():
            return
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return
        self._next_try = time.monotonic() + RETRY_AFTER_FAILURE
        self._task = loop.create_task(self.load())

    async def ready(self, wait: float) -> bool:
        if self._names:
            return True
        self.ensure()
        task = self._task
        if task is not None and not task.done() and wait > 0:
            await asyncio.wait({task}, timeout=wait)
        return bool(self._names)

    def close(self) -> None:
        if self._task is not None and not self._task.done():
            self._task.cancel()
        self._task = None

    async def load(self) -> bool:
        try:
            names = await self._scryfall().catalog_card_names()
        except Exception as exc:
            names = [] if self._names or self._local is None else await asyncio.to_thread(self._local)
            if not names:
                logger.warning("card-name catalog not loaded (%s); suggestions use Scryfall meanwhile", exc)
                return False
            self.set_names(names)
            self.from_copy = True
            logger.warning(
                "card-name catalog not loaded (%s); using the %d names of the local printings copy meanwhile",
                exc,
                len(names),
            )
            return True
        self.set_names(names)
        self._next_try = 0.0
        logger.info("card-name catalog loaded: %d names", len(self._names))
        return True

    def known(self, name: str) -> bool | None:
        if not self._names:
            self.ensure()
            return None
        if self._known is None:
            faces = {fold(f) for n in self._names if " // " in n for f in n.split(" // ")}
            self._known = set(self._folded) | faces
        return fold(name) in self._known or fold(name.split(" // ", 1)[0]) in self._known

    def suggest(self, query: str, *, limit: int = MAX_SUGGESTIONS) -> list[str] | None:
        if not self._names:
            return None
        q = fold(query)
        if len(q) < 2:
            return []
        hits = self._matching(q)
        starts: list[str] = []
        words: list[str] = []
        inside: list[str] = []
        tokens: list[str] = []
        for i in hits:
            if self._token[i]:
                (starts if self._folded[i] == q else tokens).append(self._names[i])
                continue
            where = rank(self._folded[i], q)
            if where is None:
                continue
            (starts, words, inside)[where].append(self._names[i])
            if len(starts) >= limit:
                break
        exact = [n for n in starts if fold(n) == q]
        rest = [n for n in starts if fold(n) != q]
        return (exact + rest + words + inside + tokens)[:limit]

    def _matching(self, q: str) -> list[int]:
        known = self._hits.get(q)
        if known is not None:
            self._hits.move_to_end(q)
            return known
        base: list[int] | None = None
        for prev, idx in self._hits.items():
            if prev in q and (base is None or len(idx) < len(base)):
                base = idx
        folded = self._folded
        if base is None:
            out = [i for i, f in enumerate(folded) if q in f]
        else:
            out = [i for i in base if q in folded[i]]
        self._hits[q] = out
        if len(self._hits) > NARROW_KEEP:
            self._hits.popitem(last=False)
        return out
