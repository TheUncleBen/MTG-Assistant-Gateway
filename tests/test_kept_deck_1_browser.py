from __future__ import annotations

import json
import re
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest

from mtg_gateway.scan.scryfall import ScryfallClient

from .fake_scryfall import FakeScryfall
from .test_deck_menu_browser import PNG, Server
from .test_scan_browser import _chromium_path
from .waits import expect, frame, open_page, poll

pytest.importorskip("playwright")

EDIT = re.compile(r"/api/v1/decks/42/edit$")
CUSTOM = re.compile(r"/api/v1/decks/42/custom_cards$")
PROPOSAL = re.compile(r"/api/v1/proposals/p1$")
REJECT = re.compile(r"/api/v1/proposals/p1/reject$")
Reply = Callable[[dict], "dict | tuple[int, dict] | None"]


def row(
    name: str, qty: int, zone: str = "main", categories: tuple[str, ...] = (), rel: int | None = None
) -> dict:
    return {"name": name, "qty": qty, "zone": zone, "categories": list(categories), "relation_id": rel}


def applied(*rows: dict) -> dict:
    return {"ok": True, "applied": True, "proposal_id": "p-1", "rows": list(rows)}


def fulfil(route: Any, answer: dict | tuple[int, dict]) -> None:
    status, body = answer if isinstance(answer, tuple) else (200, answer)
    route.fulfill(status=status, content_type="application/json", body=json.dumps(body))


class Deck:
    def __init__(self, page: Any, base: str):
        self.page = page
        self.base = base
        self.errors: list[str] = []
        self.sent: list[dict] = []
        self.held: list[Any] = []
        self.log: list[str] = []
        self.reply: Reply = lambda body: None
        page.on("pageerror", lambda e: self.errors.append(str(e)))
        page.route(EDIT, self._take)
        page.route(CUSTOM, self._take)

    def _take(self, route: Any) -> None:
        body = json.loads(route.request.post_data or "{}")
        self.sent.append(body)
        self.log.append(f"sent {len(self.sent)}")
        answer = self.reply(body)
        if answer is None:
            self.held.append(route)
        else:
            fulfil(route, answer)

    def release(self, answer: dict | tuple[int, dict]) -> None:
        self.wait_sent(len(self.sent) or 1)
        self.log.append("answered")
        fulfil(self.held.pop(0), answer)

    def wait_sent(self, count: int, timeout: float = 8000) -> None:
        poll(self.page, lambda: len(self.sent) >= count, timeout=timeout)

    def open(self, path: str = "/decks/42?view=text") -> None:
        open_page(self.page, self.base + path, idle=False)

    def card(self, name: str) -> Any:
        return self.page.locator(f'.deckview .row[data-card="{name}"]').first

    def menu(self, name: str) -> Any:
        card = self.card(name)
        card.scroll_into_view_if_needed()
        card.click(button="right")
        menu = self.page.locator(".ctxmenu[role=menu]")
        menu.wait_for(timeout=5000)
        return menu

    def plus(self, name: str) -> None:
        self.menu(name).locator(".qtyrow .step").nth(1).click()
        self.page.keyboard.press("Escape")

    def remove(self, name: str) -> None:
        self.menu(name).get_by_role("menuitem", name="Remove from deck").click()

    def move(self, name: str, to: str) -> None:
        menu = self.menu(name)
        menu.get_by_role("menuitem", name="Move to").click()
        menu.locator(".sub button", has_text=to).first.click()

    def note(self) -> Any:
        return self.page.locator(".deck-toast")

    def retry(self) -> Any:
        return self.page.locator(".deck-toast button", has_text="Try again")


@pytest.fixture(scope="module")
def server(tmp_path_factory: pytest.TempPathFactory) -> Iterator[Server]:
    s = Server(Path(tmp_path_factory.mktemp("va03")))
    deck = s.ark.decks[42]
    harmonize = next(c for c in deck["cards"] if c["card"]["oracleCard"]["name"] == "Harmonize")
    deck["cards"].append({**harmonize, "id": 5001, "modifier": "Foil"})
    deck["customCards"] = [
        {"id": 3000 + n, "quantity": 2, "categories": ["Artifact"], "card": _custom(40 + n, name)}
        for n, name in ((1, "Grizzled Mentor"), (2, "Old Ranger"))
    ]
    s.app.state.gateway.scan.scryfall = ScryfallClient(
        "https://scryfall.test", min_interval=0.0, http=FakeScryfall().client()
    )
    s.app.state.gateway.scan.names.set_names(["Cultivate", "Explore"])
    s.start()
    try:
        yield s
    finally:
        s.stop()


def _custom(cid: int, name: str) -> dict:
    return {
        "id": cid,
        "owner": 77,
        "frontName": name,
        "frontTypes": "Creature",
        "frontSubTypes": "Advisor",
        "frontImageUrl": f"https://cdn.example/{cid}.png",
        "hasBack": False,
        "setCode": "CST",
        "collectorNumber": "001",
    }


@pytest.fixture(scope="module")
def browser() -> Iterator[Any]:
    from playwright.sync_api import sync_playwright

    exe = _chromium_path()
    if exe == "missing":
        pytest.skip("no Chromium available for Playwright")
    with sync_playwright() as p:
        b = p.chromium.launch(executable_path=exe, args=["--no-sandbox"])
        yield b
        b.close()


@pytest.fixture
def make_deck(browser: Any, server: Server) -> Iterator[Callable[..., Deck]]:
    contexts: list[Any] = []
    sid = server.sign_in_and_link()

    def make(**options: Any) -> Deck:
        ctx = browser.new_context(viewport={"width": 1280, "height": 800}, **options)
        contexts.append(ctx)
        ctx.add_cookies([{"name": "mtg_session", "value": sid, "url": server.base}])
        ctx.route(
            re.compile(r"https://cards\.scryfall\.io/.*"),
            lambda route: route.fulfill(status=200, content_type="image/png", body=PNG),
        )
        return Deck(ctx.new_page(), server.base)

    yield make
    for ctx in contexts:
        ctx.close()


@pytest.fixture
def deck(make_deck: Callable[..., Deck]) -> Deck:
    d = make_deck()
    d.open()
    return d


def _asks_first(body: dict) -> dict:
    return {"ok": True, "needs_confirm": True, "why": "Save this?", "proposal_id": "p1", "version": 1}


def _confirm_box(d: Deck) -> Any:
    d.reply = _asks_first
    d.page.route(REJECT, lambda route: fulfil(route, {"ok": True}))
    d.move("Cultivate", "Maybeboard")
    box = d.page.locator(".mtgbox", has_text="Save this?")
    box.wait_for(timeout=5000)
    return box


def test_enter_on_a_risky_question_keeps_the_deck_because_the_safe_choice_has_the_focus(
    deck: Deck,
) -> None:
    box = _confirm_box(deck)
    expect(box.get_by_role("button", name="Don't save")).to_be_focused()
    with deck.page.expect_request(REJECT):
        deck.page.keyboard.press("Enter")
    expect(deck.page.locator(".mtgbox-scrim")).to_have_count(0)
    assert len(deck.sent) == 1, deck.sent


def test_leaving_with_a_question_up_declines_it_with_a_request_that_outlives_the_page(deck: Deck) -> None:
    _confirm_box(deck)
    deck.page.evaluate(
        "() => { window.__calls = []; const real = window.fetch; window.fetch = (u, o) => {"
        " window.__calls.push([String(u), !!(o && o.keepalive)]); return real(u, o); };"
        " window.dispatchEvent(new PageTransitionEvent('pagehide')); }"
    )
    assert deck.page.evaluate("() => window.__calls") == [["/api/v1/proposals/p1/reject", True]]


def test_a_browser_without_fetch_still_puts_the_card_back_when_a_question_is_declined(deck: Deck) -> None:
    home = deck.card("Cultivate").get_attribute("data-cat")
    box = _confirm_box(deck)
    deck.page.evaluate("() => { window.fetch = undefined; }")
    box.get_by_role("button", name="Don't save").click()
    expect(deck.card("Cultivate")).to_have_attribute("data-cat", home or "")
    assert deck.errors == []


def test_a_decline_that_cannot_be_sent_shows_the_member_no_error(deck: Deck) -> None:
    box = _confirm_box(deck)
    deck.page.unroute(REJECT)
    deck.page.route(REJECT, lambda route: route.abort())
    with deck.page.expect_event("requestfailed", lambda r: bool(REJECT.search(r.url))):
        box.get_by_role("button", name="Don't save").click()
    frame(deck.page)
    expect(deck.page.locator(".deck-toast.error")).to_have_count(0)


def _unanswered(qty: int) -> dict:
    return {
        "ok": False,
        "error": "unavailable",
        "message": "Archidekt did not answer.",
        "may_have_changed": True,
        "rows": [row("Cultivate", qty)],
    }


@pytest.mark.parametrize(
    ("shows", "can_retry"),
    [(2, False), (1, True)],
    ids=["the-write-landed", "the-write-was-not-taken"],
)
def test_an_unanswered_write_draws_the_deck_and_offers_try_again_only_when_it_was_not_taken(
    deck: Deck, shows: int, can_retry: bool
) -> None:
    deck.reply = lambda body: _unanswered(shows)
    deck.plus("Cultivate")
    deck.wait_sent(1)
    expect(deck.page.locator(".deck-toast.warn, .deck-toast.error")).to_have_count(1)
    expect(deck.card("Cultivate")).to_have_attribute("data-qty", str(shows))
    expect(deck.retry()).to_have_count(1 if can_retry else 0)
    expect(deck.page.locator(".deck-toast.warn")).to_have_count(0 if can_retry else 1)


def test_a_companion_switch_the_rows_cannot_show_is_reported_as_not_saved_with_try_again(deck: Deck) -> None:
    deck.reply = lambda body: _unanswered(1)
    deck.menu("Cultivate").get_by_role("menuitemcheckbox", name="Companion").click()
    deck.wait_sent(1)
    expect(deck.page.locator(".deck-toast.error")).to_have_count(1)
    expect(deck.retry()).to_have_count(1)


def test_a_slow_save_that_fails_shows_what_the_deck_holds_now(deck: Deck) -> None:
    rel = int(deck.card("Cultivate").get_attribute("data-rel"))
    deck.reply = lambda body: (
        {"ok": True, "rows": [row("Cultivate", 3, rel=rel)]}
        if body.get("refresh")
        else (202, {"ok": True, "proposal_id": "p1"})
    )
    failed = {"ok": True, "state": "failed", "result": {"detail": "Archidekt refused it."}}
    deck.page.route(PROPOSAL, lambda route: fulfil(route, failed))
    deck.plus("Cultivate")
    deck.wait_sent(2, timeout=10_000)
    expect(deck.page.locator(".deck-toast.error")).to_have_count(1)
    expect(deck.card("Cultivate")).to_have_attribute("data-qty", "3")


def test_signed_out_a_failed_save_offers_sign_in_and_no_try_again(deck: Deck) -> None:
    deck.reply = lambda body: (401, {"ok": False})
    deck.plus("Cultivate")
    expect(deck.page.locator(".deck-toast.error a", has_text="Sign in")).to_have_count(1)
    expect(deck.retry()).to_have_count(0)


def test_try_again_is_offered_only_for_failures_that_could_go_through_a_second_time(deck: Deck) -> None:
    cases = {
        "unavailable": 1,
        "invalid": 0,
        "forbidden": 0,
        "unknown_cards": 0,
        "too_large": 0,
        "not_linked": 0,
        "not_found": 0,
    }
    rel = int(deck.card("Cultivate").get_attribute("data-rel"))
    for code, offered in cases.items():
        refused = {"ok": False, "error": code, "message": f"Refused {code}."}
        now = {"ok": True, "rows": [row("Cultivate", 1, rel=rel)]}
        deck.reply = lambda body, no=refused, now=now: now if body.get("refresh") else no
        deck.plus("Cultivate")
        expect(deck.page.locator(".deck-toast.error .msg")).to_contain_text(f"Refused {code}")
        expect(deck.retry()).to_have_count(offered)
        deck.page.locator(".deck-toast .close").click()


def test_a_custom_card_change_kept_for_review_opens_the_review_page(deck: Deck) -> None:
    deck.reply = lambda body: {"ok": True, "proposal_id": "p1"}
    deck.page.route(
        re.compile(r"/proposals/p1$"),
        lambda route: route.fulfill(status=200, content_type="text/html", body="<p>review</p>"),
    )
    with deck.page.expect_request(re.compile(r"/proposals/p1$"), timeout=8000):
        deck.remove("Grizzled Mentor")


def test_custom_card_changes_are_sent_one_at_a_time_in_the_order_made(deck: Deck) -> None:
    deck.remove("Grizzled Mentor")
    deck.wait_sent(1)
    deck.remove("Old Ranger")
    frame(deck.page)
    deck.release({"ok": True, "applied": True})
    deck.wait_sent(2)
    assert deck.log == ["sent 1", "answered", "sent 2"]
    assert [b["changes"][0]["custom_card_id"] for b in deck.sent] == [41, 42]


def test_a_custom_cards_menu_offers_no_category_lock_which_a_printed_card_has(deck: Deck) -> None:
    lock = deck.page.get_by_role("menuitem", name="Lock categories…")
    deck.menu("Cultivate")
    expect(lock).to_have_count(1)
    deck.page.keyboard.press("Escape")
    expect(deck.page.locator(".ctxmenu[role=menu]")).to_have_count(0)
    menu = deck.menu("Grizzled Mentor")
    expect(menu.get_by_role("menuitem", name="Mana value…")).to_have_count(1)
    expect(lock).to_have_count(0)


def test_a_custom_picture_that_failed_before_the_script_ran_is_taken_away(
    make_deck: Callable[..., Deck],
) -> None:
    d = make_deck()
    d.page.route(
        re.compile(r".*"),
        lambda route: (
            route.fulfill(status=404, body="")
            if route.request.resource_type == "image" and "custom" in route.request.url
            else route.fallback()
        ),
    )
    script: list[Any] = []
    d.page.route(re.compile(r"/deck\.js"), lambda route: script.append(route))
    d.page.goto(f"{d.base}/decks/42?view=brewer", wait_until="commit")
    poll(d.page, lambda: bool(script))
    pictures = d.page.locator(".deckview [data-custom-id] img.art")
    pictures.first.wait_for(state="attached")
    pictures.first.scroll_into_view_if_needed()
    d.page.wait_for_function(
        "() => { const i = document.querySelector('.deckview [data-custom-id] img.art');"
        " return i.complete && i.naturalWidth === 0 && !!i.currentSrc; }"
    )
    before = pictures.count()
    script[0].continue_()
    poll(d.page, lambda: pictures.count() < before)
