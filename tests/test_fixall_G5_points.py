from __future__ import annotations

import csv
import html
import io
import re

from .conftest import Stack
from .test_binder_release3 import _seed, _tags
from .test_browse_collection import NAV, import_list, linked
from .test_fixall_G5_binder import _bulk, _rows, _sel


async def test_setting_no_tag_says_that_the_tags_are_cleared(stack: Stack) -> None:
    b = await linked(stack)
    try:
        tag = _tags(stack, "trade")
        ids = _seed(stack, 3, tags=list(tag.values()))
        csrf = await b.csrf("/collection")
        page = await _bulk(b, csrf, _sel(stack, ids), do="tags")
        assert "Tags cleared on 3 cards." in page and "Tags set" not in page
        assert not any(r["tags"] for r in _rows(stack).values())
        page = await _bulk(b, csrf, _sel(stack, ids), do="tags", tags="trade")
        assert "Tags set on 3 cards." in page
        page = (await b.http.get("/collection?view=list", headers=NAV)).text
        assert "Tick none to clear all tags." in page and "clear their tags" not in page
    finally:
        await b.aclose()


async def test_the_binders_csv_ends_with_tags_and_price_paid(stack: Stack) -> None:
    b = await linked(stack)
    try:
        tags = list(_tags(stack, "trade", "blue deck").values())
        ids = _seed(stack, 3, tags=tags, price=2.5)
        _rows(stack)[ids[1]].update(tags=[], purchasePrice=None)
        _rows(stack)[ids[2]].update(tags=tags[:1], purchasePrice=0.0)
        text = (await b.http.get("/collection/export.csv")).text
        rows = list(csv.DictReader(io.StringIO(text)))
        assert list(rows[0])[-3:] == ["Date Added", "Tags", "Price Paid"]
        got = sorted((r["Tags"], r["Price Paid"]) for r in rows)
        assert got == sorted([("trade,blue deck", "2.50"), ("", ""), ("trade", "0.00")])
        page = (await b.http.get("/collection", headers=NAV)).text
        assert "<th scope='row'>Tags</th><td>Labels (CSV)</td>" in page
        assert "<th scope='row'>Price Paid</th><td>Purchase Price</td>" in page
    finally:
        await b.aclose()


async def test_an_import_names_twenty_missing_cards_and_offers_the_rest_as_a_file(stack: Stack) -> None:
    b = await linked(stack)
    try:
        csrf = await b.csrf("/collection")
        for n, more in ((20, False), (23, True)):
            text = "1 Sol Ring\n" + "".join(f"2 Nosuchcard {i:02d}\n" for i in range(n))
            r = await import_list(b, {"csrf": csrf, "action": "import", "text": text})
            page = html.unescape((await b.http.get(r.headers["location"], headers=NAV)).text)
            said = page[page.index("Not found, so not imported") :].split("</li>")[0]
            assert said.count("Nosuchcard") == 20, said
            assert ("and 3 more." in said and "Download all 23 as CSV" in said) is more, said
            if not more:
                assert "download" not in said
                continue
            link = re.search(r"href='([^']+)'", said).group(1)
            for _ in range(2):
                got = await b.http.get(link)
                assert got.status_code == 200 and "attachment" in got.headers["content-disposition"]
            rows = list(csv.DictReader(io.StringIO(got.text)))
            assert [r["Name"] for r in rows] == [f"Nosuchcard {i:02d}" for i in range(23)]
            assert {r["Quantity"] for r in rows} == {"2"} and rows[0]["Line"] == "2"
        gone = await b.http.get("/collection/not-imported/nothere.csv")
        assert gone.status_code == 303
    finally:
        await b.aclose()
