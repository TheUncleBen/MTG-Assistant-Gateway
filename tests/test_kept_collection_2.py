from __future__ import annotations

import asyncio
import re
from typing import Any

import httpx
import pytest

from mtg_gateway import collection

from .conftest import COLLECTION, Stack, stack_with
from .test_binder_correctness import _held, _rows, _then_down
from .test_binder_prices import _record
from .test_browse_collection import NAV, api, linked
from .waits import sized

stack_options = stack_with(COLLECTION)


async def test_one_add_call_takes_100_cards_and_refuses_101(stack: Stack) -> None:
    b = await linked(stack)
    try:
        csrf = await b.csrf("/collection")
        many = {"items": [{"name": "Sol Ring"}] * 101}
        r = await api(b, "POST", "/collection/api/add", many, csrf=csrf)
        assert r.status_code == 400 and not stack.ark.collection_posts, r.text[:300]
        r = await api(b, "POST", "/collection/api/add", {"items": [{"name": "Sol Ring"}] * 100}, csrf=csrf)
        assert r.status_code == 200, r.text[:300]
    finally:
        await b.aclose()


async def test_one_press_of_select_takes_200_rows_and_refuses_201(stack: Stack) -> None:
    b = await linked(stack)
    try:
        csrf = await b.csrf("/collection")

        async def press(n: int) -> str:
            sel = [f"{900000 + i} Sol Ring" for i in range(n)]
            data = {"csrf": csrf, "action": "bulk", "do": "finish", "finish": "foil", "sel": sel}
            r = await b.http.post("/collection", data=data)
            return (await b.http.get(r.headers["location"], headers=NAV)).text

        assert "cards at a time" in await press(201)
        assert "cards at a time" not in await press(200)
    finally:
        await b.aclose()


async def test_an_entry_found_on_a_later_page_of_its_name_is_added_to_not_doubled(
    stack: Stack, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(collection, "WHOLE_READ_SIZE", 5)
    _record(stack, 1, 9007)
    for rid in range(2, 14):
        _record(stack, rid, 9007, condition=2 + rid % 3, language=2 + rid % 4)
    b = await linked(stack)
    try:
        csrf = await b.csrf("/collection")
        name = stack.ark.collections["alice"][1]["card"]["oracleCard"]["name"]
        r = await api(b, "POST", "/collection/api/add", {"items": [{"name": name}]}, csrf=csrf)
        assert r.status_code == 200, r.text[:300]
        assert r.json()["added"][0]["went_to"] == "existing", r.text[:300]
        assert stack.ark.collections["alice"][1]["quantity"] == 2
    finally:
        await b.aclose()


async def test_an_import_just_under_2_mb_of_quotes_is_not_refused_for_its_encoded_size(
    stack: Stack,
) -> None:
    note = '"' + '""' * 60_000 + '"'
    text = "Quantity,Name,Notes\n" + f"1,Sol Ring,{note}\n" * 16
    assert 1_900_000 < len(text) <= 2_000_000
    b = await linked(stack)
    try:
        csrf = await b.csrf("/collection")
        r = await b.http.post("/collection", data={"csrf": csrf, "action": "import", "text": text})
        assert r.status_code == 303 and "err=" not in r.headers["location"], (r.status_code, r.headers)
        for _ in range(500):
            if (await b.http.get(r.headers["location"])).status_code == 303:
                break
            await asyncio.sleep(0.02)
    finally:
        await b.aclose()


async def test_the_held_binder_counts_every_added_card_though_it_shows_only_the_newest(
    stack: Stack, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(collection, "HELD_ADDED_ROWS", 2)
    _record(stack, 1, 9007)
    newest = "/collection?view=list&sort=added&dir=desc"
    items = [{"name": n} for n in ("Sol Ring", "Opt", "Swamp", "Forest", "Island")]
    b, ids = await _then_down(stack, (newest,), items)
    try:
        held = await _held(stack, b, newest)
        assert [i for i, _ in _rows(held.text)][:2] == ids[::-1][:2]
        every = len(stack.ark.collections["alice"])
        assert every > 3 and f"Archidekt collection <span class='cn'>{every}</span></h1>" in held.text
    finally:
        monkeypatch.setattr(stack.gw.decks.client.pacer, "_open_until", 0)
        await b.aclose()


async def test_a_landed_write_whose_entry_is_gone_is_shown_as_the_write_left_it(
    stack: Stack, monkeypatch: pytest.MonkeyPatch
) -> None:
    _record(stack, 1, 9007)
    stack.ark.collections["alice"][1]["quantity"] = 2
    name = stack.ark.collections["alice"][1]["card"]["oracleCard"]["name"]
    b = await linked(stack)
    orig = stack.ark.transport.handler

    async def handler(req: httpx.Request) -> Any:
        resp = orig(req)
        if req.method != "GET" and "/api/collection/" in req.url.path:
            stack.ark.collections["alice"].clear()
            raise httpx.ReadTimeout("no answer", request=req)
        return await resp if asyncio.iscoroutine(resp) else resp

    try:
        csrf = await b.csrf("/collection")
        monkeypatch.setattr(stack.ark.transport, "handler", handler)
        r = await api(b, "POST", "/collection/api/add", {"items": [{"name": name}]}, csrf=csrf)
        assert r.status_code == 200, r.text[:300]
        row = r.json()["added"][0]
        assert (row["quantity"], row["previous_quantity"], row["added_quantity"]) == (3, 2, 1), row
    finally:
        monkeypatch.setattr(stack.ark.transport, "handler", orig)
        await b.aclose()


async def test_an_imported_phyrexian_card_is_added_in_a_language_archidekt_takes(stack: Stack) -> None:
    b = await linked(stack)
    try:
        csrf = await b.csrf("/collection")
        text = "Quantity,Name,Language\n1,Sol Ring,PH\n"
        r = await b.http.post("/collection", data={"csrf": csrf, "action": "import", "text": text})
        assert r.status_code == 303, r.text[:300]
        for _ in range(500):
            if (await b.http.get(r.headers["location"])).status_code == 303:
                break
            await asyncio.sleep(0.02)
        assert [p["language"] for p in stack.ark.collection_posts] == [1], stack.ark.collection_posts
    finally:
        await b.aclose()


async def test_the_stepper_column_is_only_as_wide_as_the_stepper_at_large_text(stack: Stack) -> None:
    pytest.importorskip("playwright")
    from playwright.async_api import async_playwright

    from .test_scan_browser import _chromium_path

    _record(stack, 1, 9007)
    b = await linked(stack)
    try:
        html = (await b.http.get("/collection?view=list")).text
        for tag, href in re.findall(r"(<link rel='stylesheet' href='([^']+)'>)", html):
            html = html.replace(tag, f"<style>{(await b.http.get(href)).text}</style>")
    finally:
        await b.aclose()
    measure = """() => {
      const row = document.querySelector("li.tr.row[data-id]");
      const out = row.querySelector("output[aria-label='Copies']");
      const form = out.closest('form');
      const track = parseFloat(getComputedStyle(row).gridTemplateColumns.split(' ')[1]);
      const used = [...form.querySelectorAll('button, output')].map(e => e.getBoundingClientRect());
      return [track, Math.max(...used.map(r => r.right)) - Math.min(...used.map(r => r.left))];
    }"""
    async with async_playwright() as p:
        browser = await p.chromium.launch(executable_path=await asyncio.to_thread(_chromium_path))
        page = await browser.new_page(viewport={"width": 900, "height": 700})
        await page.set_content(html)
        await page.evaluate(sized("document.documentElement.style.fontSize = '200%'"))
        column, stepper = await page.evaluate(measure)
        await browser.close()
    assert column - stepper <= 24, (column, stepper)
