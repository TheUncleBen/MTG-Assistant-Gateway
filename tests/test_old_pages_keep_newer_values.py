from __future__ import annotations

import html
import json
from html.parser import HTMLParser

import pytest

from mtg_gateway import notify, prefs
from mtg_gateway.profile import bio_doc, bio_words

from .conftest import Stack, StackOptions, aged_stamp, stack_with
from .test_approval_modes import SHIPPED
from .test_decks_and_proxy import Browser, linked_user
from .test_kept_prices_proposals_view import _watch_row, _watches
from .test_lists_page import WHO, _seed

stack_options = stack_with(
    StackOptions(settings={**SHIPPED.settings, "watchlists_enabled": True}, scryfall=True)
)
KEPT = "What you typed is still here"


class Forms(HTMLParser):
    def __init__(self, page: str):
        super().__init__()
        self.all: list[dict[str, str]] = []
        self.text = self.pick = ""
        self.feed(page)

    def handle_starttag(self, tag: str, attrs) -> None:
        a = {k: v or "" for k, v in attrs}
        if tag == "form":
            self.all.append({})
        if not self.all:
            return
        now, name = self.all[-1], a.get("name", "")
        if tag == "input" and name and a.get("type") not in ("file", "submit"):
            if a.get("type") not in ("checkbox", "radio") or "checked" in a:
                now[name] = a.get("value", "")
        elif tag == "textarea":
            self.text = name
            now[name] = ""
        elif tag == "select":
            self.pick = name
        elif tag == "option" and self.pick and "selected" in a:
            now[self.pick] = a.get("value", "")

    def handle_endtag(self, tag: str) -> None:
        if tag == "textarea":
            self.text = ""
        if tag == "select":
            self.pick = ""

    def handle_data(self, data: str) -> None:
        if self.text:
            self.all[-1][self.text] += data


@pytest.fixture
async def member(stack: Stack):
    _seed(stack.ark)
    await linked_user(stack)
    b = Browser(stack.h)
    await b.login("/lists")
    try:
        yield b
    finally:
        await b.aclose()


async def _form(b: Browser, href: str, **want: str) -> dict[str, str]:
    r = await b.http.get(href, follow_redirects=True)
    return _in(r.text, **want)


def _in(page: str, **want: str) -> dict[str, str]:
    return next(f for f in Forms(page).all if want.items() <= f.items())


def _said(page: str) -> str:
    return html.unescape(page)


@pytest.mark.parametrize("same", [False, True])
async def test_a_custom_card_keeps_a_text_written_elsewhere(
    member: Browser, stack: Stack, same: bool
) -> None:
    card = stack.ark.account.customs[WHO][0]
    card.update(frontText="old text", frontManaCost="{2}{G}", cmc=3)
    old = await _form(member, "/lists/custom?edit=41", action="edit", was_name="Grizzled Mentor")
    card.update(frontText="new text", frontPower="5")
    typed = {**old, "f_t": "Token Creature", **({"f_x": "my text"} if same else {})}
    r = await member.http.post("/lists/custom", data=typed)
    if not same:
        assert r.status_code == 303, r.text
        now = [card[k] for k in ("frontText", "frontPower", "frontTypes", "cmc")]
        assert now == ["new text", "5", "Token Creature", 3]
        return
    assert r.status_code == 400 and "rules text is now “new text”" in _said(r.text) and KEPT in r.text
    assert card["frontText"] == "new text" and card["frontTypes"] == "Creature"
    again = _in(r.text, action="edit", was_name="Grizzled Mentor")
    assert (again["f_x"], again["f_p"], again["f_t"]) == ("my text", "5", "Token Creature")
    r = await member.http.post("/lists/custom", data=again)
    assert r.status_code == 303, r.text
    assert [card[k] for k in ("frontText", "frontPower", "frontTypes")] == ["my text", "5", "Token Creature"]


async def test_a_renamed_template_keeps_switches_set_elsewhere(member: Browser, stack: Stack) -> None:
    old = await _form(member, "/lists/templates?edit=11", action="edit", was_name="Ramp")
    held = stack.ark.account.templates[WHO][0]
    held.update(includedInDeck=False)
    r = await member.http.post("/lists/templates", data={**old, "name": "Ramp 2"})
    assert r.status_code == 303, r.text
    held = next(t for t in stack.ark.account.templates[WHO] if t["id"] == 11)
    assert (held["name"], held["includedInDeck"], held["includedInPrice"]) == ("Ramp 2", False, True)


async def test_a_renamed_tag_keeps_a_color_set_elsewhere(member: Browser, stack: Stack) -> None:
    old = await _form(member, "/lists/tags?edit=21", action="edit", was_name="Cut")
    stack.ark.account.tags[WHO][0]["color"] = "#112233"
    r = await member.http.post("/lists/tags", data={**old, "name": "Cuts"})
    assert r.status_code == 303, r.text
    held = stack.ark.account.tags[WHO][0]
    assert (held["name"], held["color"]) == ("Cuts", "#112233")


async def test_default_categories_set_elsewhere_are_not_put_back(member: Browser, stack: Stack) -> None:
    account = stack.ark.account
    old = await _form(member, "/lists/defaults?edit=9003", action="set")
    account.defaults[WHO][9003] = ["Commander"]
    data = {**old, "cat": ["Ramp", "Commander"], "main": "Ramp"}
    r = await member.http.post("/lists/defaults", data=data)
    assert r.status_code == 400 and "is now “Commander (main)”" in _said(r.text), r.text[-3000:]
    assert account.defaults[WHO][9003] == ["Commander"]


@pytest.mark.parametrize("field", ["quantity", "notes"])
async def test_a_pin_changed_elsewhere_is_not_set_back(member: Browser, stack: Stack, field: str) -> None:
    pin = stack.ark.account.pins[WHO][0]
    page = "/collection/wants"
    old = next(
        f
        for f in Forms((await member.http.get(page)).text).all
        if f.get("pin_id") == "31" and field in f["seen"]
    )
    pin.update(quantity=5, notes="written elsewhere")
    typed = {**old, field: "2" if field == "quantity" else "mine"}
    r = await member.http.post("/lists/pins", data=typed, headers={"Accept": "application/json"})
    got = r.json()
    assert r.status_code == 400 and got["now"]["quantity"] == 5, got
    assert "Copies is 5 now" in got["message"] if field == "quantity" else KEPT in got["message"]
    assert (pin["quantity"], pin["notes"]) == (5, "written elsewhere")
    r = await member.http.post("/lists/pins", data=typed)
    assert r.status_code == 400
    if field == "notes":
        assert ">mine</textarea>" in r.text
    pin.update(quantity=1, notes="for Meren")
    r = await member.http.post("/lists/pins", data=typed)
    assert r.status_code == 303 and str(pin[field]) == typed[field]


async def test_a_new_name_keeps_a_bio_written_elsewhere(member: Browser, stack: Stack) -> None:
    me = stack.ark.account.profile(WHO)
    old = await _form(member, "/account/details/profile", action="profile")
    old["shown"] = aged_stamp(stack.h.settings, "press:user-1")
    me["profile"]["bio"] = bio_doc("written elsewhere")
    r = await member.http.post("/account/profile", data={**old, "bio": "mine", "username": "alice2"})
    assert r.status_code == 400 and "the bio is now “written elsewhere”" in _said(r.text)
    again = _in(r.text, action="profile")
    assert "written elsewhere" in again["seen"] and "mine" not in again["seen"]
    assert again["bio"] == "mine" and again["username"] == "alice2" and me["username"] == "alice"
    assert bio_words(me["profile"]["bio"]) == "written elsewhere"
    r = await member.http.post("/account/profile", data={**old, "username": "alice2"})
    assert r.status_code == 303, r.text
    assert me["username"] == "alice2" and bio_words(me["profile"]["bio"]) == "written elsewhere"


async def test_a_price_alert_set_elsewhere_stays(member: Browser, stack: Stack) -> None:
    _watch_row(stack, "w_1", "Sol Ring")

    async def save(form: dict[str, str], **typed: str):
        return await member.http.post("/watchlist", data={**form, **typed})

    def alerts() -> tuple:
        (w,) = _watches(stack)
        return w["alert_drop_pct"], w["alert_below"]

    old = await _form(member, "/watchlist?open=w_1", action="alerts")
    assert (await save(old, alert_drop="10", alert_below="2.5")).status_code == 303
    assert alerts() == (10, 2.5)
    page_a = await _form(member, "/watchlist?open=w_1", action="alerts")
    assert (await save(page_a, alert_below="3.5")).status_code == 303
    assert (await save(page_a, alert_drop="15")).status_code == 303
    assert alerts() == (15, 3.5)
    r = await save(page_a, alert_below="4", alert_rise="20")
    assert r.status_code == 400 and "is now “3.5”" in _said(r.text)
    assert alerts() == (15, 3.5)
    again = _in(r.text, action="alerts")
    assert (again["alert_below"], again["alert_drop"], again["alert_rise"]) == ("4", "15", "20")
    assert (await save(again)).status_code == 303 and alerts() == (15, 4)


@pytest.mark.parametrize("stored", ["two  spaces", "line one\nline two", " plain "])
async def test_a_note_archidekt_keeps_as_written_can_be_changed(
    member: Browser, stack: Stack, stored: str
) -> None:
    pin = stack.ark.account.pins[WHO][0]
    pin["notes"] = stored
    csrf = await member.csrf("/collection/wants")

    async def save(**typed: str) -> dict:
        seen = {"notes": now[0], "quantity": pin["quantity"]}
        data = {"csrf": csrf, "action": "edit", "pin_id": "31", "seen": json.dumps(seen), **typed}
        r = await member.http.post("/lists/pins", data=data, headers={"Accept": "application/json"})
        return r.json()

    now = [stored]
    got = await save(notes=stored, quantity="3")
    assert got["ok"] and (pin["quantity"], pin["notes"]) == (3, stored), got
    got = await save(notes="mine")
    assert got["ok"] and pin["notes"] == "mine", got
    pin["notes"] = stored
    now = ["mine"]
    got = await save(notes="mine again")
    assert not got["ok"] and KEPT in got["message"] and pin["notes"] == stored
    now = [got["now"]["notes"]]
    got = await save(notes="mine again")
    assert got["ok"] and pin["notes"] == "mine again", got


@pytest.mark.parametrize("page", ["/watchlist", "/binder/settings"])
async def test_alert_defaults_saved_elsewhere_are_not_put_back(
    member: Browser, stack: Stack, page: str
) -> None:
    db, sub = stack.h.db, "user-1"

    async def form() -> dict[str, str]:
        if page == "/watchlist":
            return await _form(member, "/watchlist?box=defaults", action="defaults")
        r = await member.http.get(page)
        return next(f for f in Forms(r.text).all if "alert_floor" in f)

    old = await form()
    assert prefs.save(db, sub, prefs.WATCH_ALERTS, {"drop": 25.0, "rise": 20.0, "floor": 0.75})
    r = await member.http.post(page, data={**old, "alert_rise": "40"})
    assert r.status_code == 303, r.text
    assert prefs.alert_defaults(db, sub) == {"drop": 25.0, "rise": 40.0, "floor": 0.75}
    r = await member.http.post(page, data={**old, "alert_drop": "5"})
    if page == "/binder/settings":
        r = await member.http.get(r.headers["location"])
    assert "is now “25”" in _said(r.text), _said(r.text)[-3000:]
    assert prefs.alert_defaults(db, sub) == {"drop": 25.0, "rise": 40.0, "floor": 0.75}
    now = await form()
    r = await member.http.post(page, data={**now, "alert_drop": ""})
    assert r.status_code == 303
    assert prefs.alert_defaults(db, sub) == {"rise": 40.0, "floor": 0.75}


async def test_notification_choices_saved_elsewhere_are_not_put_back(member: Browser, stack: Stack) -> None:
    state, sub = stack.h.app.state.gateway, "user-1"
    page = "/account/details/notifications"
    old = await _form(member, page, action="notify_save")
    kinds = [k for k in old if k.startswith("deliver_")]
    first, second = kinds[:2]
    was = notify.prefs(state.db, sub)["deliver"]
    new = {k: "off" if old[k] != "off" else "list" for k in (first, second)}
    r = await member.http.post("/account", data={**old, first: new[first]})
    assert r.headers["location"].split("ok=")[1].startswith("notify"), r.headers["location"]
    r = await member.http.post("/account", data={**old, second: new[second]})
    assert "ok=notify" in r.headers["location"], r.headers["location"]
    held = notify.prefs(state.db, sub)["deliver"]
    assert {k: held[k.removeprefix("deliver_")] for k in new} == new, (was, held)
    r = await member.http.post("/account", data={**old, first: new[first]})
    assert "ok=notify" in r.headers["location"]
    third = "list" if old[first] == "push" else "push"
    r = await member.http.post("/account", data={**old, first: third})
    held = notify.prefs(state.db, sub)["deliver"]
    assert held[first.removeprefix("deliver_")] == new[first]
