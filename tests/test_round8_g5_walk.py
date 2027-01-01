from __future__ import annotations

import copy
import html
import random
import re
from typing import Any

import pytest

from .conftest import Stack
from .test_collection_page import _seed as seed_binder
from .test_collection_page import linked
from .test_lists_page import WHO, _member, _post, _seed
from .test_old_pages_keep_newer_values import _form, _in
from .test_one_binder import SUB, _watch_row
from .test_watchlist import _browser, stack_options  # noqa: F401
from .test_watchlist import _post as _post_watch

SEEDS = range(12)


def _said(page: str) -> str:
    found = re.findall(r"<div class='notice[^>]*>(.*?)</div>", page, re.S)
    return re.sub(r"\s+", " ", " ".join(html.unescape(re.sub(r"<[^>]+>", " ", x)) for x in found))


async def _go(b: Any, r: Any) -> str:
    assert r.status_code in (200, 303), _said(r.text)
    if r.status_code == 200:
        return r.text
    return (await b.http.get(r.headers["location"], follow_redirects=True)).text


class Lists:
    def __init__(self, stack: Stack, tab: str, at: str, item: dict[str, Any], fields: dict[str, tuple]):
        self.stack, self.tab, self.at, self.item, self.fields = stack, tab, at, item, fields

    async def form(self, b: Any) -> dict[str, str]:
        return await _form(b, self.at, action="edit")

    async def save(self, b: Any, form: dict[str, str], name: str, value: str) -> str:
        typed = {**form, name: value}
        if not value and name in ("in_deck", "in_price"):
            del typed[name]
        return await _go(b, await _post(b, self.tab, **typed))

    def stored(self, name: str) -> str:
        got = self.item[self.fields[name][0]]
        return "1" if got is True else str(got or "")

    async def undo(self, b: Any, page: str) -> str:
        return await _go(b, await _post(b, self.tab, **_in(page, action="undo")))


def _lists(stack: Stack, tab: str) -> Lists:
    a = stack.ark.account
    return {
        "templates": lambda: Lists(
            stack,
            tab,
            "/lists/templates?edit=11",
            a.templates[WHO][0],
            {
                "name": ("name", "Ramp", "Mana", "Rocks"),
                "in_price": ("includedInPrice", "1", ""),
                "in_deck": ("includedInDeck", "1", ""),
            },
        ),
        "tags": lambda: Lists(
            stack,
            tab,
            "/lists/tags?edit=21",
            a.tags[WHO][0],
            {"name": ("name", "Cut", "Maybe", "Gone"), "color": ("color", "#ff4d4f", "#00aa00", "#0000aa")},
        ),
        "custom": lambda: Lists(
            stack,
            tab,
            "/lists/custom?edit=41",
            a.customs[WHO][0],
            {
                "f_x": ("frontText", "", "Flying", "Trample"),
                "f_p": ("frontPower", "2", "5", "7"),
                "f_tg": ("frontToughness", "3", "4", "9"),
                "f_st": ("frontSubTypes", "Human Advisor", "Elf", "Human"),
                "f_a": ("frontArtistName", "", "Ann", "Bo"),
            },
        ),
    }[tab]()


def _other(rng: random.Random, values: tuple, now: str) -> str:
    return rng.choice([v for v in values if v != now])


@pytest.mark.parametrize("seed", SEEDS)
@pytest.mark.parametrize("tab", ["templates", "tags", "custom"])
async def test_walk_lists_keep_the_other_pages_field(stack: Stack, tab: str, seed: int) -> None:
    rng = random.Random(f"{tab}{seed}")
    _seed(stack.ark)
    b = await _member(stack)
    try:
        for card in stack.ark.account.customs[WHO]:
            card.setdefault("frontText", None)
            card.setdefault("frontArtistName", None)
        at = _lists(stack, tab)
        mine, theirs = rng.sample(sorted(at.fields), 2)
        first, second = await at.form(b), await at.form(b)
        was = at.stored(mine)
        made = _other(rng, at.fields[mine][1:], was)
        page = await at.save(b, first, mine, made)
        now, kept, put = made, at.stored(theirs), False
        for step in range(rng.randint(5, 8)):
            if (step == 1 and not put) or rng.random() < 0.3:
                form = second if not put else await at.form(b)
                kept, put = _other(rng, at.fields[theirs][1:], kept), True
                await at.save(b, form, theirs, kept)
            else:
                page = await at.undo(b, page)
                now = was if now == made else made
                assert "Undone" in _said(page) and "changed in another place" not in _said(page), step
            assert (at.stored(mine), at.stored(theirs)) == (now, kept), (mine, theirs, step)
        third = _other(rng, (*at.fields[mine][1:], *(("Third", "#123456")[mine == "color"],)), now)
        if third not in (was, made) and at.fields[mine][1:] != ("1", ""):
            await at.save(b, await at.form(b), mine, third)
            r = await _post(b, tab, **_in(page, action="undo"))
            assert r.status_code != 303 and "Nothing was put back" in _said(r.text)
            assert (at.stored(mine), at.stored(theirs)) == (third, kept)
    finally:
        await b.aclose()


@pytest.mark.parametrize("tab", ["templates", "tags", "custom"])
async def test_a_page_older_than_a_rename_still_finds_its_entry(stack: Stack, tab: str) -> None:
    _seed(stack.ark)
    b = await _member(stack)
    try:
        at = _lists(stack, tab)
        name, other = {
            "templates": ("name", "in_price"),
            "tags": ("name", "color"),
            "custom": ("f_n", "f_p"),
        }[tab]
        at.fields.setdefault("f_n", ("frontName",))
        first, second = await at.form(b), await at.form(b)
        await at.save(b, first, name, "Newer")
        r = await _post(b, tab, **{**second, name: "Third"})
        assert r.status_code == 400 and "Nothing was saved" in r.text and at.stored(name) == "Newer"
        value = at.fields[other][-1]
        await at.save(b, second, other, value)
        assert (at.stored(name), at.stored(other)) == ("Newer", value)
    finally:
        await b.aclose()


@pytest.mark.parametrize("seed", SEEDS)
async def test_walk_pins_keep_copies_and_note_apart(stack: Stack, seed: int) -> None:
    rng = random.Random(f"pins{seed}")
    _seed(stack.ark)
    b = await _member(stack)
    pin = stack.ark.account.pins[WHO][0]
    try:
        page = await _go(b, await _post(b, "pins", action="edit", pin_id="31", notes="first"))
        was, made, notes, copies = "for Meren", "first", "first", pin["quantity"]
        for step in range(8):
            if rng.random() < 0.4:
                copies += 1
                await _go(b, await _post(b, "pins", action="edit", pin_id="31", quantity=str(copies)))
            else:
                page = await _go(b, await _post(b, "pins", **_in(page, action="undo")))
                notes = was if notes == made else made
                assert "Undone" in _said(page)
            assert (pin["notes"], pin["quantity"]) == (notes, copies), step
    finally:
        await b.aclose()


COLUMNS = {
    "alert_drop": "alert_drop_pct",
    "alert_rise": "alert_rise_pct",
    "alert_pct": "alert_pct",
    "alert_above": "alert_above",
    "alert_below": "alert_below",
}


@pytest.mark.parametrize("seed", SEEDS)
async def test_walk_watched_cards_keep_the_other_pages_alert(stack: Stack, seed: int) -> None:
    rng = random.Random(f"watch{seed}")
    b = await _browser(stack)
    svc = stack.gw.prices
    with stack.gw.db.tx() as c:
        _watch_row(c, "w1", "s-w1", name="Sol Ring", drop=10.0, rise=20.0, list="A")
        names = {r[1] for r in c.execute("PRAGMA table_info(watch_cards)").fetchall()}
    fields = {k: v for k, v in COLUMNS.items() if v in names}
    for name in "AB":
        svc.create_list(SUB, name)

    def stored() -> dict[str, Any]:
        with stack.gw.db.tx() as c:
            r = dict(c.execute("SELECT * FROM watch_cards WHERE id = 'w1'").fetchone())
        return {**{k: r[v] for k, v in fields.items()}, "list": r["list_name"]}

    async def hub(**data: str) -> str:
        form = {"keys": "w:w1", "back": "/binder", **data}
        return await _go(b, await _post_watch(b, "/binder", form))

    try:
        stale = await _form(b, "/watchlist?open=w1", action="alerts")
        before = stored()
        page = await hub(action="list", list="B")
        model = {**before, "list": "B"}
        assert stored() == model
        for step in range(8):
            if step == 1 or rng.random() < 0.35:
                form = stale or await _form(b, "/watchlist?open=w1", action="alerts")
                stale = {}
                name = rng.choice(sorted(fields))
                value = rng.randint(1, 80)
                await _go(b, await b.http.post("/watchlist", data={**form, name: str(value)}))
                model[name] = value
            else:
                page = await _go(b, await b.http.post("/binder", data=_in(page, action="undo")))
                model["list"] = "A" if model["list"] == "B" else "B"
                assert "Undone" in _said(page)
            assert stored() == model, step
    finally:
        await b.aclose()


@pytest.mark.parametrize("seed", SEEDS)
async def test_walk_binder_undo_of_a_removal_keeps_copies_added_since(stack: Stack, seed: int) -> None:
    rng = random.Random(f"binder{seed}")
    b = await linked(stack)
    try:
        seed_binder(stack, 3)
        rows = stack.ark.collections["alice"]
        rid, row = next(iter(rows.items()))
        card, modifier, condition = row["card"]["id"], row["modifier"], row["condition"]
        name = row["card"]["oracleCard"]["name"]

        def copies() -> dict[tuple, int]:
            out: dict[tuple, int] = {}
            for r in rows.values():
                key = (r["card"]["id"], r["modifier"], r["condition"])
                out[key] = out.get(key, 0) + r["quantity"]
            return out

        model = copies()
        for _ in range(4):
            rid = next(
                i
                for i, r in rows.items()
                if (r["card"]["id"], r["modifier"], r["condition"]) == (card, modifier, condition)
            )
            page = (await b.http.get("/collection")).text
            if rng.random() < 0.5:
                form = _in(page, id=str(rid))
                for _send in range(rng.randint(1, 3)):
                    await b.http.post("/collection", data={**form, "action": "inc"})
                model[card, modifier, condition] += 1
                assert copies() == model
            row, held = copy.deepcopy(rows[rid]), rows[rid]["quantity"]
            csrf = await b.csrf("/collection")
            sel = [f"{rid}:{held} {name}"]
            r = await b.http.post(
                "/collection", data={"csrf": csrf, "action": "bulk", "do": "remove", "sel": sel}
            )
            page = (await b.http.get(r.headers["location"])).text
            model[card, modifier, condition] -= held
            assert {k: v for k, v in model.items() if v} == copies()
            if rng.random() < 0.5:
                more = rng.randint(1, 3)
                new = max(rows, default=9000) + 1000
                rows[new] = {**copy.deepcopy(row), "id": new, "quantity": more}
                model[card, modifier, condition] += more
                assert copies() == model
            form = _in(page, action="bulk_restore")
            for _send in range(rng.randint(1, 3)):
                r = await b.http.post("/collection", data=form)
            model[card, modifier, condition] += held
            assert copies() == model
    finally:
        await b.aclose()
