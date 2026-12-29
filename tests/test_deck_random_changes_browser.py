from __future__ import annotations

import contextlib
import json
import os
import random
import re
import time
from collections.abc import Callable
from typing import Any

import pytest

from .test_lost_answers_browser import Lost, lost
from .waits import poll

pytest.importorskip("playwright")

__all__ = ["lost"]

EDITS = re.compile(r"/api/v1/decks/42/(edit|custom_cards)$")
MENTOR = "Grizzled Mentor"
NAMES = ["Cultivate"] * 7 + ["Explore", "Swamp"]
WORKS = ["now", "late", "late", "late", "answer lost", "answer lost late"]
FAILS = [*WORKS, "never sent", "never sent late", "refused", "refused late"]
ROWS = """() => [...document.querySelectorAll('.deckview .c, .deckview .row')].map((c) => {
  const custom = c.hasAttribute('data-custom-id'), shown = c.querySelector('.qty, .q');
  return [c.dataset.card, shown ? Number(shown.textContent) : Number(c.dataset.qty), c.dataset.cat || '',
    custom ? 'custom' : c.dataset.finish || 'Normal', c.dataset.mv || ''];
})"""
NOTE = """() => {
  const t = document.querySelector('.deck-toast');
  return t ? t.querySelector('.msg').textContent : '';
}"""
Row = tuple[str, int, str, str, str]
SEEDS = [int(s) for s in os.environ.get("MTG_DECK_SEEDS", "").split(",") if s] or [*range(1, 13)]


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
    def __init__(self, lost: Lost, seed: int, fails: bool):
        self.lost, self.page = lost, lost.page
        self.random, self.fails = random.Random(seed), fails
        self.done: list[str] = []
        self.customs = {MENTOR: 1}
        self.count = {"Cultivate": 1, "Explore": 1}
        self.judged = True
        self.net = Net(self.page, lambda: self.random.choice(FAILS if fails else WORKS))

    def card(self, name: str) -> Any:
        return self.page.locator(f'.deckview :is(.c, .row)[data-card="{name}"]')

    def deck(self) -> list[Row]:
        deck = self.lost.server.ark.decks[42]
        rows = []
        for r in deck["cards"]:
            name, mana = r["card"]["oracleCard"]["name"], r.get("customCmc")
            rows.append((name, r["quantity"], (r["categories"] or [""])[0], r["modifier"], _whole(mana)))
        for r in deck["customCards"]:
            rows.append((MENTOR, r["quantity"], r["categories"][0], "custom", _whole(r.get("customCmc"))))
        return sorted(rows)

    def shown(self) -> list[Row]:
        return sorted((n, q, c, f, _whole(m)) for n, q, c, f, m in self.page.evaluate(ROWS))

    def act(self) -> str:
        kinds = ["add", "plus", "minus", "remove", "move", "finish", "mana", "custom", "undo", "redo"]
        weights = [4.0, 5, 3, 2, 3, 2, 1, 4, 1, 0.5]
        kind = self.random.choices([*kinds, "again"], [*weights, 3.0 if self.fails else 0])[0]
        name, n = self.random.choice(NAMES), self.random.choice([1, 1, 1, 3])
        if kind == "add":
            name = "Cultivate" if name == "Explore" else name
            self.add(f"{n} {name}")
            self.count[name] = self.count.get(name, 0) + n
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
            name, kind = MENTOR, self.random.choice(["plus", "minus", "move", "mana", "remove"])
        if self.card(name).count() == 0:
            return ""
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

    def menu_act(self, kind: str, name: str) -> str:
        counts = self.customs if name == MENTOR else self.count
        card = self.card(name).first
        side = card.get_attribute("data-zone") == "side"
        if kind == "finish" and side:
            return ""
        self.no_box()
        card.scroll_into_view_if_needed(timeout=2000)
        card.click(button="right", timeout=2000)
        menu = self.page.locator(".ctxmenu[role=menu]")
        menu.wait_for(timeout=2000)
        to = ""
        if kind in ("plus", "minus"):
            was = int(menu.locator(".qtyrow .n").inner_text())
            menu.locator(".qtyrow .step").nth(1 if kind == "plus" else 0).click(timeout=2000)
            counts[name] = 0 if kind == "minus" and was == 1 else counts[name] + (1 if kind == "plus" else -1)
            to = f"from {was}"
        elif kind == "remove" or kind == "mana":
            words = "^Remove from" if kind == "remove" else "^Mana value"
            menu.get_by_role("menuitem", name=re.compile(words)).click(timeout=2000)
            if kind == "remove":
                counts[name] = 0
            else:
                to = str(self.random.randint(1, 9))
                self.page.locator("#mv-input").fill(to)
                self.page.locator("#mv-input").press("Enter")
                self.page.locator("#mv-input").wait_for(state="detached", timeout=4000)
        else:
            choices = ["Foil", "Normal"] if kind == "finish" else ["Artifact", "Creature", "Maybeboard"]
            to = self.random.choice(choices)
            menu.get_by_role("menuitem", name="Finish" if kind == "finish" else "Move to").click(timeout=2000)
            choice = menu.locator(f"{'.finsub' if kind == 'finish' else '.sub'} button", has_text=to).first
            if choice.count() and not choice.is_disabled():
                choice.click(timeout=2000)
                self.judged = self.judged and to != "Maybeboard"
            else:
                to = "nothing"
        for _ in range(2):
            if menu.count():
                self.page.keyboard.press("Escape")
        return f"{kind} {name} {to}".strip()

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
        for name, n in re.findall(r"([A-Z]\w+) is back to (\d+)\scop", note):
            assert int(n) in [r[1] for r in deck if r[0] == name], self.story()
        for name in re.findall(r"([A-Z]\w+(?: Mentor)?) is back in ", note):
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
            if self.random.random() < 0.45:
                self.net.free()
        self.agrees()
        self.truthful()
        if self.judged and not self.net.failed:
            have = {name: sum(r[1] for r in self.deck() if r[0] == name) for name in [*self.count, MENTOR]}
            assert have == {**self.count, **self.customs}, self.story()
        self.net.choose = lambda: "now"
        again = self.page.locator(".deck-toast button", has_text="Try again")
        for _ in range(3):
            if again.count():
                self.done.append("again at the end")
                again.click()
                self.agrees()
        assert again.count() == 0, self.story()


def _whole(mana: Any) -> str:
    return str(int(float(mana))) if mana not in (None, "") else ""


@pytest.mark.parametrize("fails", [False, True], ids=["all saved", "some fail"])
@pytest.mark.parametrize("seed", SEEDS)
def test_after_quick_random_changes_the_page_shows_the_deck(lost: Lost, seed: int, fails: bool) -> None:
    gateway = lost.server.app.state.gateway
    gateway.scan.names.set_names(["Swamp", "Cultivate"])
    gateway.decks.archidekt_budget.per_window = 10**7
    Run(lost, seed, fails).go()
