from __future__ import annotations

import contextlib
import copy
import json
import os
import random
import re
import time
from collections.abc import Callable
from typing import Any

import pytest

from mtg_gateway.scan.scryfall import ScryfallClient

from . import test_lost_answers_browser as answers
from .fake_scryfall import FakeScryfall
from .test_kept_deck_6_browser import pick
from .test_lost_answers_browser import Lost, lost
from .test_printing_picker_browser import sol_ring_printings
from .waits import poll

pytest.importorskip("playwright")

__all__ = ["lost"]

EDITS = re.compile(r"/api/v1/decks/42/(edit|custom_cards)$")
MENTOR = "Grizzled Mentor"
WEIGHTS: dict[str, float] = {
    "add": 4,
    "plus": 5,
    "minus": 3,
    "remove": 2,
    "move": 3,
    "finish": 2,
    "mana": 1,
    "custom": 4,
    "print": 1.5,
    "tag": 1,
    "undo": 1,
    "redo": 0.5,
}
PRINTINGS = [("SLD #1075", "Etched"), ("SLD #1075", "Foil"), ("SLD #1074", "Etched")]
NAMES = ["Cultivate"] * 8 + ["Sol Ring"] * 3 + ["Explore", "Swamp"]
WORKS = ["now", "late", "late", "late", "answer lost", "answer lost late"]
FAILS = [*WORKS, "never sent", "never sent late", "refused", "refused late"]
ROWS = """() => [...document.querySelectorAll('.deckview .c, .deckview .row')].map((c) => {
  const custom = c.hasAttribute('data-custom-id'), shown = c.querySelector('.qty, .q');
  return [c.dataset.card, shown ? Number(shown.textContent) : Number(c.dataset.qty), c.dataset.cat || '',
    custom ? 'custom' : c.dataset.finish || 'Normal', c.dataset.mv || '',
    custom ? '' : (c.dataset.set || '').toLowerCase(), (c.dataset.label || '').split(',')[0]];
})"""
NOTE = """() => {
  const t = document.querySelector('.deck-toast');
  return t ? t.querySelector('.msg').textContent : '';
}"""
Row = tuple[str, int, str, str, str, str, str]
ASKED = [int(s) for s in os.environ.get("MTG_DECK_SEEDS", "").split(",") if s]
SAVED = [1002, 1041, 1089, 1109, 1158, 1185, 1203, 1214]
FAILED = [1005, 1014, 1061, 1121, 1123, 1161, 1195, 1222]
CASES = [(s, f) for s in ASKED for f in (False, True)] or [
    *((s, False) for s in SAVED),
    *((s, True) for s in FAILED),
]


class Net:
    def __init__(self, page: Any, choose: Callable[[], str]):
        self.choose, self.held = choose, []
        self.failed = 0
        self.log: list[str] = []
        page.route(EDITS, self.take)

    def take(self, route: Any) -> None:
        body = route.request.post_data or ""
        if '"refresh"' in body:
            route.continue_()
            return
        how = self.choose()
        self.log.append(f"{how}: {json.dumps(json.loads(body).get('changes', 'proposal'))}")
        if how.endswith("late"):
            self.held.append((route, how.removesuffix(" late")))
        else:
            self.end(route, how)

    def end(self, route: Any, how: str) -> None:
        if how == "refused":
            self.failed += 1
            route.fulfill(status=500, json={"ok": False, "error": "archidekt", "message": "Resting."})
        elif how == "never sent":
            self.failed += 1
            route.abort("connectionreset")
        elif how == "answer lost":
            route.fetch()
            route.abort("connectionreset")
        else:
            route.continue_()

    def free(self) -> bool:
        if self.held:
            self.end(*self.held.pop(0))
            return True
        return False


class Run:
    def __init__(self, lost: Lost, seed: int, fails: bool, twins: bool):
        self.lost, self.page = lost, lost.page
        self.random, self.fails, self.twins = random.Random(seed), fails, twins
        self.done: list[str] = []
        self.count = {name: sum(r[1] for r in self.deck() if r[0] == name) for name in [*NAMES, MENTOR]}
        self.judged = True
        self.unsure: set[str] = set()
        self.net = Net(self.page, lambda: self.random.choice(FAILS if fails else WORKS))

    def card(self, name: str) -> Any:
        return self.page.locator(f'.deckview :is(.c, .row)[data-card="{name}"]')

    def deck(self) -> list[Row]:
        deck = self.lost.server.ark.decks[42]
        rows = []
        for r in deck["cards"]:
            card = r["card"]
            made = f"{card['edition']['editioncode']} {card['collectorNumber']}".lower()
            rows.append((card["oracleCard"]["name"], *_common(r, r["modifier"], made)))
        for r in deck["customCards"]:
            rows.append((MENTOR, *_common(r, "custom", "")))
        return sorted(rows)

    def shown(self) -> list[Row]:
        return sorted((n, q, c, f, _whole(m), s, t) for n, q, c, f, m, s, t in self.page.evaluate(ROWS))

    def act(self) -> str:
        weights = {**WEIGHTS, "again": 3.0 if self.fails else 0}
        kind = self.random.choices([*weights], [*weights.values()])[0]
        name, n = self.random.choice(NAMES), self.random.choice([1, 1, 1, 3])
        if kind == "add":
            name = "Cultivate" if name == "Explore" else name
            self.add(f"{n} {name}")
            self.count[name] = self.count.get(name, 0) + n
            if self.twins and name == "Cultivate":
                self.unsure.add(name)
            return f"add {n} {name}"
        if kind in ("undo", "redo", "again"):
            label = {"undo": "Undo", "redo": "Redo", "again": "Try again"}[kind]
            button = self.page.locator(".deck-toast .acts button", has_text=label)
            if button.count() != 1 or button.is_disabled():
                return ""
            button.click(timeout=2000)
            self.judged = False
            return kind
        if kind == "custom":
            name, kind = MENTOR, self.random.choice(["plus", "minus", "move", "mana", "tag", "remove"])
        if self.card(name).count() == 0:
            return ""
        if kind == "print":
            return self.print_act()
        return self.menu_act(kind, name)

    def add(self, what: str) -> None:
        submit = self.page.locator(".addbox-preview button[type=submit]")
        for _ in range(3):
            self.no_box()
            self.page.locator("#quick").fill(what)
            self.page.locator("#quick").press("Enter")
            with contextlib.suppress(Exception):
                submit.click(timeout=2500)
                self.no_box()
                return
        raise AssertionError(f"the add box did not open: {self.story()}")

    def no_box(self) -> None:
        self.page.wait_for_function(
            "() => !(window.MtgBox.isOpen && window.MtgBox.isOpen()) && "
            "!document.documentElement.classList.contains('mtgbox-open')"
        )

    def print_act(self) -> str:
        if self.card("Sol Ring").count() == 0:
            return ""
        made, finish = self.random.choice(PRINTINGS)
        self.no_box()
        pick(self.menu("Sol Ring"), "Printings")
        try:
            self.page.locator(".printpick.open .pptile", has_text=made).first.click(timeout=4000)
            self.page.locator(".pppreview .ppfinish label", has_text=finish).click(timeout=1000)
            self.page.locator(".pppreview .ppuse").click(timeout=1000)
        finally:
            for _ in range(3):
                if self.page.locator(".printpick.open").count():
                    self.page.keyboard.press("Escape")
            self.page.locator(".printpick.open").wait_for(state="detached", timeout=4000)
        return f"print Sol Ring {made} {finish}"

    def menu(self, name: str) -> Any:
        cards = self.card(name)
        card = cards.nth(self.random.randrange(cards.count()))
        card.scroll_into_view_if_needed(timeout=2000)
        card.click(button="right", timeout=2000)
        menu = self.page.locator(".ctxmenu[role=menu]")
        menu.wait_for(timeout=2000)
        return menu

    def menu_act(self, kind: str, name: str) -> str:
        self.no_box()
        menu = self.menu(name)
        to = ""
        if kind in ("plus", "minus"):
            was = int(menu.locator(".qtyrow .n").inner_text())
            menu.locator(".qtyrow .step").nth(1 if kind == "plus" else 0).click(timeout=2000)
            if kind == "minus" and was == 1:
                self.gone(name)
            else:
                self.count[name] += 1 if kind == "plus" else -1
            to = f"from {was}"
        elif kind == "tag":
            to = self.random.choice(["Have", "Want"])
            menu.get_by_role("menuitem", name="Color tag").click(timeout=2000)
            field = self.page.locator("#ct-input" if name == MENTOR else ".tagform input[type=text]")
            field.fill(to, timeout=2000)
            field.press("Enter")
            if name != MENTOR:
                self.page.keyboard.press("Escape")
        elif kind == "remove" or kind == "mana":
            words = "^Remove from" if kind == "remove" else "^Mana value"
            menu.get_by_role("menuitem", name=re.compile(words)).click(timeout=2000)
            if kind == "remove":
                self.gone(name)
            else:
                to = str(self.random.randint(1, 9))
                self.page.locator("#mv-input").fill(to)
                self.page.locator("#mv-input").press("Enter")
                self.page.locator("#mv-input").wait_for(state="detached", timeout=4000)
        else:
            choices = ["Foil", "Normal"] if kind == "finish" else ["Artifact", "Creature", "Maybeboard"]
            to = self.random.choice(choices)
            entry = menu.get_by_role("menuitem", name="Finish" if kind == "finish" else "Move to")
            if entry.count() == 0:
                self.page.keyboard.press("Escape")
                return ""
            entry.click(timeout=2000)
            choice = menu.locator(f"{'.finsub' if kind == 'finish' else '.sub'} button", has_text=to).first
            if choice.count() and not choice.is_disabled():
                choice.click(timeout=2000)
                if to == "Maybeboard":
                    self.unsure.add(name)
            else:
                to = "nothing"
        for _ in range(2):
            if menu.count():
                self.page.keyboard.press("Escape")
        return f"{kind} {name} {to}".strip()

    def gone(self, name: str) -> None:
        self.count[name] = 0
        if name == "Sol Ring" or (self.twins and name == "Cultivate"):
            self.unsure.add(name)

    def settle(self) -> None:
        still, end = 0, time.monotonic() + 40
        while still < 6:
            assert time.monotonic() < end, f"never quiet: {self.story()}"
            busy = self.net.free() or self.page.evaluate("() => window.mtgHolds.some((h) => h())")
            still = 0 if busy or self.net.held else still + 1
            self.page.evaluate("() => new Promise((done) => setTimeout(done, 100))")

    def story(self) -> str:
        return "\n".join(["", *self.done, *self.net.log, self.page.evaluate(NOTE)])

    def agrees(self) -> None:
        self.settle()
        try:
            poll(self.page, lambda: self.deck() == self.shown(), timeout=6000)
        except AssertionError:
            deck, shown = self.deck(), self.shown()
            only = ([r for r in deck if r not in shown], [r for r in shown if r not in deck])
            raise AssertionError(f"only in the deck, only on the page: {only}{self.story()}") from None

    def truthful(self) -> None:
        note = self.page.evaluate(NOTE)
        deck = self.deck()
        for name, n in re.findall(r"(Cultivate|Explore|Sol Ring|Swamp) is back to (\d+)\scop", note):
            assert int(n) in [r[1] for r in deck if r[0] == name], self.story()
        for name in re.findall(r"(Cultivate|Explore|Sol Ring|Swamp|Grizzled Mentor) is back in ", note):
            assert any(r[0] == name for r in deck), self.story()

    def go(self) -> None:
        from playwright.sync_api import Error as PlaywrightError

        for _ in range(self.random.randint(3, 7)):
            try:
                did = self.act()
            except PlaywrightError:
                self.judged = False
                did = "skipped: the card or button was redrawn under the pointer"
                self.page.keyboard.press("Escape")
                self.page.keyboard.press("Escape")
            if did:
                self.done.append(did)
            if self.random.random() < 0.25:
                self.net.free()
        self.agrees()
        self.truthful()
        if self.judged and not self.net.failed:
            for name, n in self.count.items():
                have = sum(r[1] for r in self.deck() if r[0] == name)
                assert name in self.unsure or have == n, f"{name}: {have}, not {n}{self.story()}"
        self.net.choose = lambda: "now"
        again = self.page.locator(".deck-toast button", has_text="Try again")
        for _ in range(3):
            if again.count():
                self.done.append("again at the end")
                again.click()
                self.agrees()
        assert again.count() == 0, self.story()


def _common(r: dict[str, Any], finish: str, made: str) -> tuple[int, str, str, str, str, str]:
    category, tag = (r["categories"] or [""])[0], (r.get("label") or "").split(",")[0]
    return r["quantity"], category, finish, _whole(r.get("customCmc")), made, tag


def _whole(mana: Any) -> str:
    return str(int(float(mana))) if mana not in (None, "") else ""


@pytest.mark.parametrize(
    ("seed", "fails"), CASES, ids=[f"{s}-{'some fail' if f else 'all saved'}" for s, f in CASES]
)
def test_after_quick_random_changes_the_page_shows_the_deck(
    request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch, seed: int, fails: bool
) -> None:
    twins = seed % 2 == 1

    class Twins(answers.Server):
        def __init__(self, *args: Any, **more: Any):
            super().__init__(*args, **more)
            rows = self.ark.decks[42]["cards"]
            row = copy.deepcopy(next(r for r in rows if r["card"]["oracleCard"]["name"] == "Cultivate"))
            rows.append({**row, "id": 5001, "modifier": "Foil"})

    if twins:
        monkeypatch.setattr(answers, "Server", Twins)
    lost: Lost = request.getfixturevalue("lost")
    gateway = lost.server.app.state.gateway
    fake = FakeScryfall()
    fake.extra_cards, fake.page_size = sol_ring_printings(0), 175
    gateway.scan.scryfall = ScryfallClient("https://scryfall.test", min_interval=0.0, http=fake.client())
    gateway.scan.names.set_names(["Swamp", "Cultivate", "Sol Ring"])
    gateway.decks.archidekt_budget.per_window = 10**7
    Run(lost, seed, fails, twins).go()
