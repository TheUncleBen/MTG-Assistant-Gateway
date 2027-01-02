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
from .fake_archidekt import PRINTINGS as KNOWN
from .fake_scryfall import FakeScryfall
from .test_deck_saves_as_sent_browser import _page_is_the_deck, _pick_rows, _quiet_saves, _undo, _whole_rows
from .test_kept_deck_6_browser import pick
from .test_lost_answers_browser import Lost, _paste_list, lost
from .test_printing_picker_browser import sol_ring_printings
from .waits import open_page, poll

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
    "undo": 3,
    "redo": 1.5,
    "list": 2,
    "selected": 3,
    "companion": 1.5,
}
PRINTINGS = [("SLD #1075", "Etched"), ("SLD #1075", "Foil"), ("SLD #1074", "Etched")]
NAMES = ["Cultivate"] * 8 + ["Sol Ring"] * 3 + ["Explore", "Swamp"]
WORKS = ["now", "late", "late", "late", "answer lost", "answer lost late"]
FAILS = [*WORKS, "never sent", "never sent late", "refused", "refused late"]
ROWS = """() => [...document.querySelectorAll('.deckview .c, .deckview .row')].map((c) => {
  const custom = c.hasAttribute('data-custom-id'), shown = c.querySelector('.qty, .q');
  return [c.dataset.card, shown ? Number(shown.textContent) : Number(c.dataset.qty), c.dataset.cat || '',
    custom ? 'custom' : c.dataset.finish || 'Normal', c.dataset.mv || '',
    custom ? '' : (c.dataset.set || '').toLowerCase(), (c.dataset.label || '').split(',')[0],
    c.hasAttribute('data-companion') ? 'companion' : ''];
})"""
NOTE = """() => {
  const t = document.querySelector('.deck-toast');
  return t ? t.querySelector('.msg').textContent : '';
}"""
LEAVE = """() => {
  const said = document.querySelector('.bulkbar .status').innerText;
  const leave = [...document.querySelectorAll('.bulktools button')].find((b) => b.textContent === 'Cancel');
  if (leave && leave.offsetParent) leave.click();
  return said;
}"""
Row = tuple[str, int, str, str, str, str, str, str]
OWN = {"Cultivate": "Sorcery", "Explore": "Sorcery", "Sol Ring": "Artifact", "Swamp": "Land"}
ASKED = [int(s) for s in os.environ.get("MTG_DECK_SEEDS", "").split(",") if s]
SAVED = [9007, 9016, 9020, 9030, 9032, 9044]
FAILED = [9004, 9006, 9008, 9010, 9011, 9013, 9016, 9023, 9029, 9033, 9037, 9058, 9060, 61022, 64008]
CASES = [(s, f) for s in ASKED for f in (False, True)] or [
    *((s, False) for s in SAVED),
    *((s, True) for s in FAILED),
]


class Net:
    def __init__(self, page: Any, choose: Callable[[], str], deck: Callable[[], list[Row]]):
        self.choose, self.held = choose, []
        self.deck, self.states = deck, [deck()]
        self.in_parts = False
        self.undoing = False
        self.last_failed = False
        self.failed = 0
        self.pressed: dict[str, int] = {}
        self.unsent = False
        self.log: list[str] = []
        self.before_it: Callable[[], None] = lambda: None
        self.after_it: Callable[[list[Any]], None] = lambda changes: None
        page.route(EDITS, self.take)

    def take(self, route: Any) -> None:
        body = route.request.post_data or ""
        if '"refresh"' in body:
            route.continue_()
            return
        how = self.choose()
        changes = json.loads(body).get("changes", "proposal")
        self.log.append(f"{how}: {json.dumps(changes)}")
        if len(changes) == 1 and changes[0]["action"] == "remove" and changes[0].get("seen"):
            seen = changes[0]["seen"]
            self.unsent |= self.pressed.pop(changes[0].get("card_name", MENTOR), seen) != seen
        if how.endswith("late"):
            self.held.append((route, how.removesuffix(" late")))
        else:
            self.end(route, how)

    def end(self, route: Any, how: str) -> None:
        self.last_failed = how in ("refused", "never sent")
        parts, self.in_parts = self.in_parts, False
        if how == "refused":
            self.failed += 1
            route.fulfill(status=500, json={"ok": False, "error": "archidekt", "message": "Resting."})
        elif how == "never sent":
            self.failed += 1
            route.abort("connectionreset")
        else:
            self.before_it()
            answer = route.fetch()
            self.after_it(json.loads(route.request.post_data or "{}").get("changes") or [])
            if answer.status >= 400:
                self.log.append(f"  answered {answer.status}: {answer.text()[:200]}")
            now = self.deck()
            sent = json.loads(route.request.post_data or "{}").get("changes") or []
            if parts and [c["action"] for c in sent] == ["add"] and len(self.states) > 1:
                self.states[-1] = now
            elif "/edit" in route.request.url:
                self.landed(now)
            self.in_parts = len(sent) == 40 and answer.status < 400
            if how == "answer lost":
                route.abort("connectionreset")
            else:
                route.fulfill(response=answer)

    def landed(self, now: list[Row]) -> None:
        if self.undoing:
            if len(self.states) > 1 and now == self.states[-2]:
                self.states.pop()
                self.undoing = False
        elif now != self.states[-1]:
            self.states.append(now)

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
        self.waiting: set[str] = set()
        self.exact = not fails
        self.known = True
        self.beside = ""
        self.net = Net(self.page, lambda: self.random.choice(FAILS if fails else WORKS), self.cards)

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

    def cards(self) -> list[Row]:
        plain = [r for r in self.deck() if r[0] != MENTOR]
        return sorted((n, q, "" if c in ("Other", OWN.get(n)) else c, *more) for n, q, c, *more in plain)

    def shown(self) -> list[Row]:
        return sorted((n, q, c, f, _whole(m), *more) for n, q, c, f, m, *more in self.page.evaluate(ROWS))

    def act(self) -> str:
        weights = {**WEIGHTS, "again": 3.0 if self.fails else 0}
        kind = self.random.choices([*weights], [*weights.values()])[0]
        name, n = self.random.choice(NAMES), self.random.choice([1, 1, 1, 3])
        if kind == "add":
            name = "Cultivate" if name == "Explore" else name
            self.add(f"{n} {name}")
            self.count[name] = self.count.get(name, 0) + n
            self.joins(name)
            return f"add {n} {name}"
        if kind in ("undo", "redo", "again"):
            return self.again() if kind == "again" else self.history(kind)
        if kind == "list":
            return self.list_act(name, n)
        if kind == "selected":
            return self.selected_act()
        if kind == "custom":
            name, kind = MENTOR, self.random.choice(["plus", "minus", "move", "mana", "tag", "remove"])
        if self.card(name).count() == 0:
            return ""
        if kind == "print":
            return self.print_act()
        return self.menu_act(kind, name)

    def joins(self, name: str) -> None:
        rows = [r for r in self.shown() if r[0] == name and r[2] != "Maybeboard"]
        if (self.twins and name == "Cultivate") or len(rows) > 1:
            self.unsure.add(name)
            self.known = False

    def again(self) -> str:
        button = self.page.locator(".deck-toast .acts button", has_text="Try again")
        if button.count() != 1:
            return ""
        button.click(timeout=2000)
        self.judged = False
        return "again"

    def history(self, kind: str) -> str:
        button = self.page.locator(".histtools button", has_text=kind.capitalize())
        if button.is_hidden():
            return ""
        self.settle()
        if button.is_hidden() or button.is_disabled():
            return ""
        assert not self.net.undoing, f"an undo did not bring the deck back{self.story()}"
        self.net.undoing = kind == "undo" and self.exact and self.known
        self.known = self.exact and self.known
        button.click(timeout=2000)
        self.judged = False
        return kind

    def list_act(self, name: str, n: int) -> str:
        long = self.random.random() < 0.4
        name = "Cultivate" if name == "Explore" else name
        items = [("Swamp", 1)] * (40 if long else 2) + [(name, n)]
        changes = [{"action": "add", "card_name": c, "quantity": q} for c, q in items]
        cards = [{"quantity": q, "input": {"name": c}, "card": {"name": c}} for c, q in items]
        self.no_box()
        self.page.unroute("**/scan/api/resolve")
        self.page.route(
            "**/scan/api/resolve",
            lambda route: route.fulfill(json={"ok": True, "changes": changes, "cards": cards}),
        )
        _paste_list(self.lost, "1 Swamp", f"Add {sum(q for _, q in items)} cards")
        for card, q in items:
            self.count[card] = self.count.get(card, 0) + q
        self.joins(name)
        if long:
            self.waiting.add(name)
        return f"list of {len(items)} with {n} {name}"

    def selected_act(self) -> str:
        if self.random.random() < 0.6:
            self.settle()
        names = [n for n in self.random.sample(sorted(OWN), 2) if self.card(n).count()]
        how = self.random.choice(["finish", "move", "remove", "tag"])
        tools, to = self.page.locator(".bulktools"), ""
        self.no_box()
        self.judged = False
        self.page.locator(".pickstart").click(timeout=2000)
        try:
            for name in names:
                self.card(name).first.click(timeout=2000)
            self.page.wait_for_function(
                "() => !document.querySelector('.bulktools .btn.danger').disabled", timeout=1500
            )
            self.picked()
            if how == "finish":
                to = self.random.choice(["foil", "normal"])
                tools.locator('select[aria-label^="Set the finish"]').select_option(
                    to, force=True, timeout=2000
                )
            elif how == "move":
                to = self.random.choice(["Artifact", "Creature", "Maybeboard"])
                tools.locator('select[aria-label^="Move the"]').select_option(to, force=True, timeout=2000)
            elif how == "remove":
                tools.locator("button", has_text="Remove").click(timeout=2000)
            else:
                to = self.random.choice(["Have", "Want"])
                tools.locator("button", has_text="Color tag").click(timeout=2000)
                self.page.locator(".tagform input[type=text]").fill(to, timeout=2000)
                self.page.locator(".tagform button", has_text="Apply").click(timeout=2000)
            if self.random.random() < 0.5:
                self.settle()
        finally:
            self.beside = self.page.evaluate(LEAVE)
        return f"{how} selected {names} {to}".strip()

    def picked(self) -> None:
        pass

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
        card = cards.nth(self.random.randrange(max(1, cards.count())))
        card.scroll_into_view_if_needed(timeout=2000)
        card.evaluate("(c) => { window.pressedCard = c; }")
        card.click(button="right", timeout=2000)
        menu = self.page.locator(".ctxmenu[role=menu]")
        menu.wait_for(timeout=2000)
        return menu

    def menu_act(self, kind: str, name: str) -> str:
        self.no_box()
        shown = int(self.card(name).first.get_attribute("data-qty") or 0)
        menu = self.menu(name)
        to = ""
        if kind in ("plus", "minus"):
            was = int(menu.locator(".qtyrow .n").inner_text())
            last = "Remove" in (menu.locator(".qtyrow .step").first.get_attribute("aria-label") or "")
            menu.locator(".qtyrow .step").nth(1 if kind == "plus" else 0).click(timeout=2000)
            if kind == "minus" and last:
                self.gone(name, was)
            else:
                self.count[name] += 1 if kind == "plus" else -1
            to = f"from {was}"
        elif kind == "tag":
            to = self.random.choice(["Have", "Want"])
            menu.get_by_role("menuitem", name="Color tag").click(timeout=2000)
            field = self.page.locator("#ct-input" if name == MENTOR else ".tagform input[type=text]")
            field.fill(to, timeout=2000)
            if name == MENTOR:
                field.press("Enter")
            else:
                self.page.locator(".tagform button", has_text="Apply").click(timeout=2000)
        elif kind == "companion":
            menu.locator("[role^=menuitem]", has_text="Companion").first.click(timeout=2000)
        elif kind == "remove" or kind == "mana":
            words = "^Remove from" if kind == "remove" else "^Mana value"
            menu.get_by_role("menuitem", name=re.compile(words)).click(timeout=2000)
            if kind == "remove":
                self.gone(name, shown)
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

    def gone(self, name: str, shown: int) -> None:
        self.net.pressed[name] = shown
        self.count[name] = 0
        two = sum(r[0] == name for r in self.deck()) > 1
        if two or name in {"Sol Ring", *self.waiting} or (self.twins and name == "Cultivate"):
            self.unsure.add(name)

    def settle(self) -> None:
        still, end = 0, time.monotonic() + 40
        while still < 6:
            assert time.monotonic() < end, f"never quiet: {self.story()}"
            sure = self.page.locator(".mtgbox .danger:visible, .mtgbox .btn-danger:visible")
            if (
                self.page.evaluate("() => !!(window.MtgBox.isOpen && window.MtgBox.isOpen())")
                and sure.count()
            ):
                self.done.append("said yes to a question")
                sure.last.click()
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
            except PlaywrightError as e:
                self.judged = False
                did = f"skipped: {str(e).splitlines()[0]}"
                self.page.keyboard.press("Escape")
                self.page.keyboard.press("Escape")
            if did:
                self.done.append(did)
            if self.random.random() < 0.25:
                self.net.free()
        self.agrees()
        self.truthful()
        if self.net.last_failed:
            said = self.page.evaluate(NOTE) + self.beside
            assert re.search(r"not saved|not added|n't added|not known|could not", said, re.I), self.story()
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
        assert again.count() == 0 or "it would take" in self.page.evaluate(NOTE), self.story()
        self.undo_all()

    def undo_all(self) -> None:
        states, passed = self.net.states, []
        assert not (self.known and self.net.undoing and not self.net.unsent), (
            f"an undo did not bring the deck back{self.story()}"
        )
        self.done.append("undo everything")
        for _ in range(len(states) - 1):
            self.net.undoing, now = True, states[-1]
            if not self.goes("Undo", states[-2]):
                return
            passed.append(now)
        self.net.undoing = False
        self.done.append("redo everything")
        while passed:
            if not self.goes("Redo", passed.pop()):
                return

    def goes(self, label: str, want: list[Row]) -> bool:
        button = self.page.locator(".histtools button", has_text=label)
        if self.twins and any(_alike(state) for state in self.net.states):
            self.known = False
        self.known = self.known and not self.net.unsent
        if button.is_hidden() and not self.known:
            return False
        assert button.is_visible(), f"no {label} for a saved change{self.story()}"
        button.click()
        self.agrees()
        if self.known:
            now = self.cards()
            only = ([r for r in now if r not in want], [r for r in want if r not in now])
            assert now == want, f"after {label}: only now, only wanted: {only}{self.story()}"
        return True


PRESSED = """() => {
  window.pressedRows = window.pressedRows || [];
  const now = () => window.pressedRows.push(Number(window.pressedCard.dataset.rel || 0));
  window.pressedNow = window.pressedNow || ((e) => {
    const box = e.target.closest('.mtgbox');
    if (e.target.closest('.ctxmenu, .printpick') || (box && box.querySelector('#mv-input, #ct-input'))) now();
  });
  now();
  for (const kind of ['pointerdown', 'click', 'keydown'])
    document.addEventListener(kind, window.pressedNow, true);
}"""
REL = "(all) => all.map((c) => Number(c.dataset.rel || 0))"


class Beside(Run):
    def __init__(self, lost: Lost, seed: int, fails: bool, twins: bool):
        super().__init__(lost, seed, fails, twins)
        self.known = self.judged = self.exact = False
        self.pressed: set[int] = set()
        self.first: dict[int, int] = {}
        self.own: dict[int, int] = {}
        self.steps: dict[int, int] = {}
        self.had: dict[int, list[Any]] = {}
        self.was: dict[int, Any] = {}
        self.back = self.sending = False
        self.wrong: list[str] = []
        self.never: list[tuple[set[int], str]] = []
        self.next = 70000
        self.net.before_it, self.net.after_it = self.look, self.judge

    def whole(self) -> dict[int, Any]:
        rows = {}
        for r in self.lost.server.ark.decks[42]["cards"]:
            name = r["card"]["oracleCard"]["name"]
            _, category, finish, mana, _, tag, companion = _common(r, r["modifier"], "")
            rows[r["id"]] = {
                "name": name,
                "copies": r["quantity"],
                "category": "" if category in ("Other", OWN.get(name)) else category,
                "finish": finish,
                "mana": mana,
                "tag": tag,
                "companion": companion,
                "made": r["card"]["collectorNumber"],
            }
        return rows

    def look(self) -> None:
        self.sending = True
        self.was = self.whole()
        for rel, row in self.was.items():
            self.had.setdefault(self.first.get(rel, rel), []).append(row)

    def judge(self, changes: list[Any]) -> None:
        now, self.sending = self.whole(), False
        for rel, row in now.items():
            self.had.setdefault(self.first.get(rel, rel), []).append(row)
        for rel in now.keys() - self.was.keys():
            self.own[rel] = now[rel]["copies"]
        added: dict[str, int] = {}
        for ch in changes:
            if ch.get("action") == "add":
                added[ch["card_name"]] = added.get(ch["card_name"], 0) + ch.get("quantity", 1)
        for name, n in added.items():
            grown = [sum(r["copies"] for r in rows.values() if r["name"] == name) for rows in (self.was, now)]
            if grown[1] - grown[0] not in (0, n):
                self.wrong.append(f"an add of {n} {name} changed {grown[0]} copies to {grown[1]}")
        for rel, row in self.was.items():
            new, rel = now.get(rel), self.first.get(rel, rel)
            if new and row["name"] in added:
                self.steps[rel] = self.steps.get(rel, 0) + abs(new["copies"] - row["copies"])
            if new == row or row["name"] in added:
                if rel in self.own and new:
                    self.own[rel] += new["copies"] - row["copies"]
                continue
            printed = any(ch["action"] == "set_printing" for ch in changes)
            if self.back and not new and not printed and row["copies"] > self.own.get(rel, 0):
                self.wrong.append(f"{rel} was not made by the page: {row} -> {new} by {changes}")
            if rel in self.own:
                self.own[rel] += (new or row)["copies"] - row["copies"]
                continue
            taken = self.back and new and {**new, "copies": 0} == {**row, "copies": 0}
            if taken and abs(new["copies"] - row["copies"]) <= self.steps.get(rel, 0):
                continue
            if new and not self.back:
                self.steps[rel] = self.steps.get(rel, 0) + abs(new["copies"] - row["copies"])
            if rel not in {self.first.get(p, p) for p in self.pressed}:
                alike = {k for k, had in self.had.items() if k not in self.was and row in had}
                self.never.append(({rel, *alike}, f"{rel} was never pressed: {row} -> {new} by {changes}"))
            if new and self.back:
                gone = [had for k, had in self.had.items() if k not in self.was and row in had]
                like = [h for had in (self.had[rel], *gone) for h in had]
                past = [k for k in row if k != "copies" and new[k] not in [h[k] for h in like]]
                if past or abs(new["copies"] - row["copies"]) > self.steps.get(rel, 0):
                    self.wrong.append(f"{rel} never was like this: {row} -> {new} by {changes}")

    def menu(self, name: str) -> Any:
        menu = super().menu(name)
        self.page.evaluate(PRESSED)
        return menu

    def picked(self) -> None:
        self.pressed |= set(self.page.locator(".deckview .picked").evaluate_all(REL))

    def history(self, kind: str) -> str:
        button = self.page.locator(".histtools button", has_text=kind.capitalize())
        self.settle()
        if button.is_hidden() or button.is_disabled():
            return ""
        self.back = True
        button.click(timeout=2000)
        self.settle()
        self.back = False
        return kind

    def someone_else(self) -> None:
        if self.sending:
            return
        deck = self.lost.server.ark.decks[42]
        rows = [r for r in deck["cards"] if r["card"]["oracleCard"]["name"] in OWN]
        if not rows:
            return
        row = self.random.choice([r for r in rows if r["card"]["oracleCard"]["name"] == "Cultivate"] or rows)
        how = self.random.choice(["swap", "swap", "number", "split", "remove", "beside", "count"])
        other, was = copy.deepcopy(row), self.whole()[row["id"]]
        other["id"] = self.next = self.next + 1
        unlike = [
            {"modifier": "Foil"},
            {"modifier": "Normal"},
            {"categories": ["Artifact"]},
            {"label": "Mine,#ff0000"},
            {"customCmc": 9},
            {"quantity": row["quantity"] + 3},
        ]
        if how == "count":
            row["quantity"] += 2
        if how in ("swap", "beside"):
            for change in self.random.sample(unlike, self.random.randint(1, 3)):
                other.update(copy.deepcopy(change))
        if how == "split":
            row["quantity"] += 1
            other["quantity"] = 1
        if how in ("swap", "number", "remove"):
            deck["cards"].remove(row)
        if how not in ("remove", "count"):
            deck["cards"].append(other)
        rows, old = self.whole(), row["id"]
        if old not in rows and rows.get(other["id"]) == was:
            self.first[other["id"]] = self.first.get(old, old)
        name = row["card"]["oracleCard"]["name"]
        self.done.append(
            f"someone else: {how} {name} {row['id']} -> {other['id']} {self.whole().get(other['id'])}"
        )

    def go(self) -> None:
        from playwright.sync_api import Error as PlaywrightError

        for rel, row in self.whole().items():
            self.had.setdefault(rel, []).append(row)
        for _ in range(self.random.randint(5, 10)):
            if self.random.random() < 0.35:
                self.someone_else()
            try:
                did = self.act()
            except PlaywrightError as e:
                did = f"skipped: {str(e).splitlines()[0]}"
                self.page.keyboard.press("Escape")
                self.page.keyboard.press("Escape")
            if did:
                self.done.append(did)
            if self.random.random() < 0.25:
                self.net.free()
        self.settle()
        self.net.choose = lambda: "now"
        for label in ("Undo", "Redo", "Undo"):
            for _ in range(12):
                if not self.history(label.lower()):
                    break
                self.done.append(label)
        pressed = {self.first.get(p, p) for p in self.page.evaluate("() => window.pressedRows || []")}
        self.wrong += [text for rels, text in self.never if not rels & pressed]
        assert not self.wrong, "\n".join(self.wrong) + self.story()


def _alike(state: list[Row]) -> bool:
    rows = [(r[3], r[5], r[2] == "Maybeboard") for r in state if r[0] == "Cultivate"]
    return len(rows) != len(set(rows))


def _common(r: dict[str, Any], finish: str, made: str) -> tuple[int, str, str, str, str, str, str]:
    category, tag = (r["categories"] or [""])[0], (r.get("label") or "").split(",")[0]
    companion = "companion" if r.get("companion") else ""
    return r["quantity"], category, finish, _whole(r.get("customCmc")), made, tag, companion


def _whole(mana: Any) -> str:
    return str(int(float(mana))) if mana not in (None, "") else ""


@pytest.mark.parametrize(
    ("seed", "fails"), CASES, ids=[f"{s}-{'some fail' if f else 'all saved'}" for s, f in CASES]
)
def test_after_quick_random_changes_the_page_shows_the_deck(
    request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch, seed: int, fails: bool
) -> None:
    _start(request, monkeypatch, seed, fails, Run)


@pytest.mark.parametrize(
    ("seed", "fails"), CASES, ids=[f"{s}-{'some fail' if f else 'all saved'}" for s, f in CASES]
)
def test_rows_that_someone_else_changes_meanwhile_are_never_hit_by_mistake(
    request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch, seed: int, fails: bool
) -> None:
    _start(request, monkeypatch, seed, fails, Beside)


def _start(
    request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch, seed: int, fails: bool, kind: type[Run]
) -> None:
    twins = seed % 2 == 1

    class Deck(answers.Server):
        def __init__(self, *args: Any, **more: Any):
            super().__init__(*args, **more)
            rows = self.ark.decks[42]["cards"]
            for r in rows:
                if r["card"]["oracleCard"]["name"] in OWN:
                    r["card"]["options"] = ["Normal", "Foil", "Etched"]
            if twins:
                first = next(r for r in rows if r["card"]["oracleCard"]["name"] == "Cultivate")
                row = copy.deepcopy(first)
                rows.append({**row, "id": 5001, "modifier": "Foil"})
                if seed % 4 == 3:
                    first.update(label="Alpha,#37d67a", customCmc=5)
                    rows[-1].update(label="Beta,#ff0000", customCmc=7)
                if seed % 8 in (3, 5):
                    rows.append({**row, "id": 5002, "quantity": 3, "categories": ["Maybeboard"]})

            for printing in self.ark._deck_printings():
                if printing["oracleCard"]["name"] in OWN:
                    printing["options"] = ["Normal", "Foil", "Etched"]

    for printing in KNOWN:
        if printing["edition"]["editioncode"] == "cmr":
            monkeypatch.setitem(printing, "options", ["Normal", "Foil", "Etched"])
    monkeypatch.setattr(answers, "Server", Deck)
    lost: Lost = request.getfixturevalue("lost")
    gateway = lost.server.app.state.gateway
    fake = FakeScryfall()
    fake.extra_cards, fake.page_size = sol_ring_printings(0), 175
    gateway.scan.scryfall = ScryfallClient("https://scryfall.test", min_interval=0.0, http=fake.client())
    gateway.scan.names.set_names(["Swamp", "Cultivate", "Sol Ring"])
    gateway.decks.archidekt_budget.per_window = 10**7
    if seed % 4 < 2:
        group = ("type", "color", "mv", "none")[seed // 4 % 4]
        open_page(lost.page, f"{lost.server.base}/decks/42?view=text&group={group}", idle=False)
    kind(lost, seed, fails, twins).go()


LIKE: list[dict[str, Any]] = [
    {},
    {},
    {"quantity": 3},
    {"categories": ["Artifact"]},
    {"customCmc": 9},
    {"modifier": "Foil"},
    {"modifier": "Foil", "quantity": 4},
    {"label": "Mine,#ff0000"},
    {"label": ",#ff0000"},
]


@pytest.mark.parametrize("seed", ASKED or range(9101, 9109))
def test_removed_rows_that_are_nearly_alike_come_back_one_by_one(lost: Lost, seed: int) -> None:
    pick_one, cards = random.Random(seed), lost.server.ark.decks[42]["cards"]
    own = next(r for r in cards if r["card"]["oracleCard"]["name"] == "Cultivate")
    plain = {"quantity": 1, "categories": ["Sorcery"], "modifier": "Normal", "label": None, "customCmc": None}
    cards[:] = [r for r in cards if r["card"]["oracleCard"]["name"] != "Cultivate"]
    looks = [pick_one.choice(LIKE) for _ in range(pick_one.randint(3, 5))]
    cards += [copy.deepcopy({**own, **plain, **look, "id": 7001 + i}) for i, look in enumerate(looks)]
    lost.server.app.state.gateway.decks._forget_page_decks()
    open_page(lost.page, f"{lost.server.base}/decks/42?view=text", idle=False)
    others: list[Any] = []
    unseen = False
    states, at, story = [_whole_rows(lost)], 0, [str(looks)]
    for step in range(12):
        rels = [r["id"] for r in lost.rows("Cultivate") if r["quantity"] != 7]
        rels = [r for r in rels if lost.page.locator(f'.deckview .row[data-rel="{r}"]').count()]
        did, does = len(story), pick_one.choice(["remove"] * 4 + ["undo"] * 3 + ["redo", "else"])
        if does == "else" and len(others) < 2:
            look = copy.deepcopy({**own, **plain, **pick_one.choice(LIKE), "quantity": 7, "id": 9001 + step})
            look["categories"] = pick_one.choice([[], look["categories"]])
            before = _whole_rows(lost)
            lost.server.ark.decks[42]["cards"].append(look)
            new = _whole_rows(lost)
            for row in before:
                new.remove(row)
            others += new
            unseen = True
            continue
        elif does == "remove" and rels:
            taken = pick_one.sample(rels, min(len(rels), pick_one.choice([1, 1, 2])))
            _pick_rows(lost, *taken)
            left = len(lost.rows("Cultivate")) - len(taken)
            lost.page.locator(".bulktools button", has_text="Remove").click()
            poll(lost.page, lambda n=left: len(lost.rows("Cultivate")) == n)
            _quiet_saves(lost)
            now = _whole_rows(lost)
            for row in others:
                now.remove(row)
            states[at + 1 :] = [now]
            at += 1
            story.append(f"remove {taken}")
        elif does == "undo" and at:
            _undo(lost)
            at -= 1
            story.append("undo")
        elif does == "redo" and at < len(states) - 1:
            _undo(lost, "Redo")
            at += 1
            story.append("redo")
        unseen = unseen and len(story) == did
        assert _whole_rows(lost) == sorted(states[at] + others), (story, others, lost.said())
    if at and pick_one.random() < 0.5:
        gone = list(states[at - 1])
        for row in states[at]:
            gone.remove(row)
        n, category, finish, label, mana, _ = pick_one.choice(gone)
        look = {"quantity": n, "categories": [category], "modifier": finish, "label": label or None}
        lost.server.ark.decks[42]["cards"].append(
            copy.deepcopy({**own, **look, "customCmc": mana or None, "id": 9900})
        )
        story.append(f"the same elsewhere: {look} {mana}")
    for to in range(at - 1, -1, -1):
        _undo(lost)
        assert _whole_rows(lost) == sorted(states[to] + others), (story, others, to, lost.said())
    if at or not unseen:
        _page_is_the_deck(lost)
