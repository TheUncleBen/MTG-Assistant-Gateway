from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager

import pytest

from mtg_gateway import prefs
from mtg_gateway.companion import offline_page

from .kept_browser import borrowed, one_browser  # noqa: F401
from .test_deck_categories import _give_categories
from .test_deck_menu_browser import _chromium, _page
from .test_printing_picker_browser import Server
from .waits import expect, open_page, poll

pytest.importorskip("playwright")

SETTINGS = "/decks/42/settings#categories"
PEOPLE = "/decks/42/settings#collaborators"


@pytest.fixture(scope="module")
def site(tmp_path_factory: pytest.TempPathFactory) -> Iterator:

    _chromium()
    server = Server(tmp_path_factory.mktemp("vb04"))
    deck = server.ark.decks[42]
    _give_categories(server.ark)
    for name in ("Spare", "Gone", "Legends"):
        deck["categories"].append(
            {"name": name, "isPremier": False, "includedInDeck": True, "includedInPrice": True}
        )
    for row in deck["cards"]:
        if row.get("categories") == ["Commander"]:
            row["categories"] = ["Commander", "Legends"]
    server.ark.follows["alice"] = {server.ark.users["amy"]["id"]}
    server.start()
    try:
        sid = server.sign_in_and_link()
        with borrowed() as p:
            yield p, server, sid
    finally:
        server.stop()


@contextmanager
def visit(site: tuple, path: str | None, *, init: str = "", clock: bool = False) -> Iterator:
    p, server, sid = site
    browser, page, errors = _page(p, server, sid, 1280, service_workers="block")
    try:
        if init:
            page.add_init_script(init)
        if clock:
            page.clock.install()
        if path:
            open_page(page, server.base + path)
        yield page, server, errors
    finally:
        browser.close()


def posts(page, ending: str) -> list:
    sent: list = []
    page.on(
        "request",
        lambda r: sent.append(r) if r.method == "POST" and r.url.split("?")[0].endswith(ending) else None,
    )
    return sent


def names_of(server: Server) -> set[str]:
    return {c["name"] for c in server.ark.decks[42]["categories"]}


def test_the_delete_confirmed_in_the_box_sends_which_category_was_pressed(site: tuple) -> None:
    with visit(site, SETTINGS) as (page, server, errors):
        assert "Gone" in names_of(server)
        page.locator("button[name=delete][data-name='Gone']").click()
        with page.expect_navigation():
            page.locator(".mtgbox").get_by_role("button", name="Delete category").click()
        assert "Gone" not in names_of(server)
        assert errors == []


def test_delete_unused_categories_asks_in_the_box_before_anything_is_sent(site: tuple) -> None:
    with visit(site, SETTINGS) as (page, server, errors):
        sent = posts(page, "/categories")
        page.locator("button[form=catunused]").click()
        expect(page.locator(".mtgbox:visible")).to_contain_text("Spare")
        assert sent == []
        assert "Spare" in names_of(server) and errors == []


def test_a_browser_that_names_no_pressed_button_gets_the_gateways_own_question(site: tuple) -> None:
    unnamed = "Object.defineProperty(SubmitEvent.prototype, 'submitter', {get: () => undefined})"
    with visit(site, SETTINGS, init=unnamed) as (page, server, errors):
        with page.expect_navigation():
            page.locator("button[name=delete][data-name='Spare']").click()
        assert page.locator("input[name=confirmed], input[name=move_ok]").count() >= 1
        assert "Spare" in names_of(server) and errors == []


def test_save_categories_asks_first_when_the_commanders_category_is_renamed_before_saving(
    site: tuple,
) -> None:
    with visit(site, None) as (page, server, errors):
        page.route("**/static/decksettings.js*", lambda r: r.abort())
        open_page(page, server.base + SETTINGS)
        sent = posts(page, "/categories")
        page.locator("li[data-cat][data-name='Legends'] input[type=text]").fill("Bosses")
        page.locator("#catform button[value=save]").click()
        expect(page.locator(".mtgbox:visible")).to_contain_text("commander")
        assert sent == []
        assert "Legends" in names_of(server) and errors == []


def test_a_name_not_followed_goes_to_the_gateway_which_says_why_not(site: tuple) -> None:
    with visit(site, PEOPLE) as (page, _server, errors):
        page.set_default_timeout(5000)
        page.locator("#collabname").fill("amy")
        page.locator("#collabname").press("Escape")
        page.locator("#collaborators form.addtag button").click()
        expect(page.locator(".mtgbox:visible")).to_contain_text("amy")
        page.keyboard.press("Escape")
        expect(page.locator(".mtgbox:visible")).to_have_count(0)
        page.locator("#collabname").fill("nobody-here")
        page.locator("#collabname").press("Escape")
        with page.expect_navigation():
            page.locator("#collaborators form.addtag button").click()
        assert "isn't someone you follow" in page.locator("#collaborators-msg").inner_text()
        assert errors == []


def test_the_new_deck_tile_initial_is_that_of_the_name_it_shows(site: tuple) -> None:
    with visit(site, "/decks/new") as (page, _server, errors):
        name, initial = page.locator(".nd-pt"), page.locator(".ndtile .ini")
        for typed in ("", "goblins", ""):
            page.locator("#name").fill(typed)
            assert initial.text_content() == name.text_content()[0].upper()
        assert errors == []


def test_a_missing_deck_name_is_said_beside_the_box_and_nothing_is_sent(site: tuple) -> None:
    with visit(site, "/decks/new") as (page, _server, errors):
        sent = posts(page, "/decks/new")
        note = page.locator("#newdeck .field-err")
        expect(note).to_be_hidden()
        page.locator("[form=ndf][data-busy-label]").click()
        expect(note).to_be_visible()
        assert page.locator("#name").get_attribute("aria-invalid") == "true"
        assert sent == [] and errors == []


def test_the_busy_create_button_changes_its_words_and_keeps_its_icon(site: tuple) -> None:
    with visit(site, "/decks/new") as (page, _server, errors):
        go = page.locator("[form=ndf][data-busy-label]")
        before = go.inner_text().strip()
        assert go.locator("svg").count() == 1
        page.evaluate("() => addEventListener('submit', e => e.preventDefault())")
        page.locator("#name").fill("Goblins")
        go.click()
        expect(go).to_have_attribute("aria-busy", "true")
        assert go.inner_text().strip() == go.get_attribute("data-busy-label") != before
        assert go.locator("svg").count() == 1
        assert errors == []


@pytest.mark.parametrize(
    "name,keywords,at_fault", [("", "staples", "np-name"), ("Staples", " ", "np-kw")], ids=["name", "keyword"]
)
def test_each_missing_package_field_is_explained_in_the_box_before_sending(
    site: tuple, name: str, keywords: str, at_fault: str
) -> None:
    with visit(site, "/decks/new-package") as (page, _server, errors):
        sent = posts(page, "/decks/new-package")
        page.locator("#np-name").fill(name)
        page.locator("#np-kw").fill(keywords)
        page.evaluate(
            "() => document.querySelectorAll('#npf [required], #np-name, #np-kw')"
            ".forEach(e => e.required = false)"
        )
        page.locator("[form=npf][data-busy-label]").click()
        expect(page.locator(".field-err:visible")).to_have_count(1)
        assert page.evaluate("() => document.activeElement.id") == at_fault
        assert sent == [] and errors == []


def test_the_offline_page_stops_reloading_itself_after_a_few_tries(site: tuple) -> None:
    with visit(site, None) as (page, server, errors):
        loads: list[str] = []

        def offline(route) -> None:
            loads.append(route.request.url)
            route.fulfill(content_type="text/html", body=offline_page("Deck site"))

        page.route("**/away", offline)
        page.route("**/healthz", lambda r: r.abort())
        open_page(page, f"{server.base}/away", idle=False)
        count = "() => (JSON.parse(sessionStorage.getItem('mtg-offline-reloads')) || {n: 0}).n"
        stopped = False
        for _ in range(20):
            before = page.evaluate(count)
            after = page.evaluate(
                f"() => {{ window.stale = true; dispatchEvent(new Event('online')); return ({count})(); }}"
            )
            if after == before:
                stopped = True
                break
            page.wait_for_function("() => !window.stale && document.readyState === 'complete'")
        assert stopped, loads
        assert 2 <= len(loads) <= 10
        assert errors == []


def open_theme(page) -> None:
    page.locator("details.yrow:has(form[action='/theme']) summary").click()


def pick_theme(page, value: str) -> None:
    page.locator(f"form[action='/theme'] button[value={value}]").click()


def themed(page, value: str) -> None:
    expect(page.locator("html")).to_have_attribute("data-theme", value)


def test_a_theme_press_is_sent_as_the_forms_own_urlencoding_and_saved(site: tuple) -> None:
    with visit(site, "/account") as (page, _server, errors):
        sent = posts(page, "/theme")
        open_theme(page)
        with page.expect_navigation():
            pick_theme(page, "dark")
        themed(page, "dark")
        assert [r.headers["content-type"].split(";")[0] for r in sent] == [
            "application/x-www-form-urlencoded"
        ]
        assert errors == []


def test_back_after_a_theme_change_leaves_the_account_page(site: tuple) -> None:
    with visit(site, "/decks") as (page, server, errors):
        open_page(page, f"{server.base}/account")
        page.evaluate("() => history.replaceState(null, '', '/account#main')")
        open_theme(page)
        with page.expect_navigation():
            pick_theme(page, "dark")
        page.go_back()
        page.wait_for_url("**/decks")
        assert errors == []


def test_a_theme_change_redraws_an_account_address_that_has_gained_a_hash(site: tuple) -> None:
    with visit(site, "/account") as (page, _server, errors):
        page.evaluate("() => { location.hash = 'main' }")
        open_theme(page)
        pick_theme(page, "dark")
        themed(page, "dark")
        assert errors == []


def test_a_theme_save_that_cannot_be_fetched_posts_the_form_with_the_pressed_value(site: tuple) -> None:
    with visit(site, "/account") as (page, _server, errors):
        page.route(
            "**/theme",
            lambda r: r.abort() if r.request.resource_type == "fetch" else r.continue_(),
        )
        open_theme(page)
        with page.expect_navigation():
            pick_theme(page, "dark")
        themed(page, "dark")
        assert errors == []


def test_the_history_entry_keeps_its_state_when_the_set_search_changes_the_address(site: tuple) -> None:
    with visit(site, "/precons") as (page, _server, errors):
        page.evaluate("() => history.replaceState({kept: 7}, '')")
        page.locator("#pre-q").fill("zz")
        page.wait_for_url("**q=zz*")
        assert page.evaluate("() => history.state && history.state.kept") == 7
        assert errors == []


def test_the_set_search_looks_pending_at_once_and_asks_once_typing_pauses(site: tuple) -> None:
    with visit(site, "/precons", clock=True) as (page, _server, errors):
        sent: list[str] = []
        page.on("request", lambda r: sent.append(r.url) if "/precons/api/sets" in r.url else None)
        busy = page.evaluate(
            "() => { const q = document.querySelector('#pre-q'), seen = [];"
            " for (const v of ['z', 'zz']) { q.value = v; q.dispatchEvent(new Event('input'));"
            " seen.push(document.querySelector('main').getAttribute('aria-busy')); } return seen; }"
        )
        assert busy == ["true", "true"]
        assert sent == []
        page.clock.run_for(1000)
        page.wait_for_url("**q=zz*")
        assert len(sent) == 1 and errors == []


def test_a_save_that_hangs_is_given_up_within_a_minute_so_the_next_one_goes(site: tuple) -> None:
    with visit(site, "/account", clock=True) as (page, _server, errors):
        held: list = []
        page.route(
            "**/api/v1/prefs",
            lambda r: held.append(r) if not held else (held.append(r), r.fulfill(json={"ok": True})),
        )
        page.evaluate(
            "() => { MtgPrefs.set('card.size.deck', 's'); MtgPrefs.set('card.size.deck', 'l'); return 1; }"
        )
        poll(page, lambda: len(held) == 1)
        for _second in range(60):
            if len(held) == 2:
                break
            page.clock.run_for(1000)
        assert len(held) == 2
        assert held[1].request.post_data_json["set"] == {"card.size.deck": "l"}
        assert errors == []


def test_a_save_still_on_its_way_when_the_member_leaves_the_page_arrives(site: tuple) -> None:
    with visit(site, "/account") as (page, server, errors):
        server.db.set_pref("user-1", "card.size.deck", "s")
        held: list = []
        page.route("**/api/v1/prefs", lambda r: held.append(r))
        page.evaluate("() => { MtgPrefs.set('card.size.deck', 'l'); return 1; }")
        poll(page, lambda: len(held) == 1)
        open_page(page, f"{server.base}/decks")
        held[0].continue_()
        poll(page, lambda: server.db.get_pref("user-1", "card.size.deck") == "l")
        assert errors == []


@pytest.mark.parametrize("nothing", ["null", "undefined"])
def test_setting_a_choice_to_nothing_sends_null_so_the_gateway_forgets_it(site: tuple, nothing: str) -> None:
    with visit(site, "/account") as (page, server, errors):
        sent = posts(page, "/api/v1/prefs")
        page.evaluate("() => MtgPrefs.set('card.size.deck', 'l')")
        assert server.db.get_pref("user-1", "card.size.deck") == "l"
        page.evaluate(f"() => MtgPrefs.set('card.size.deck', {nothing})")
        assert sent[-1].post_data_json["set"] == {"card.size.deck": None}
        assert server.db.get_pref("user-1", "card.size.deck") is None
        assert errors == []


def test_an_old_device_choice_is_never_shown_after_forget_my_view_choices(site: tuple) -> None:
    old = "localStorage.setItem('mtg.edhplay.steps', '1')"
    shown = "() => MtgPrefs.get('edhplay.steps')"
    _p, server, _sid = site
    with visit(site, "/decks/42", init=old) as (page, _server, _errors):
        assert page.evaluate(shown) is True
    prefs.forget(server.db, "user-1")
    with visit(site, "/decks/42", init=old) as (page, _server, errors):
        assert page.evaluate(shown) is None
        assert errors == []
