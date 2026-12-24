from __future__ import annotations

from collections.abc import Iterator

import pytest

from .kept_browser import borrowed, one_browser  # noqa: F401
from .test_cardsearch_browser import _chromium, _page
from .test_suggest_browser import Server
from .test_text_zoom_browser import ROOT_200
from .waits import open_page, redrawn

pytest.importorskip("playwright")

ROWS = """() => [...document.querySelectorAll('.ygrp .yrow')].filter(r => r.getClientRects().length)
  .map(r => {
    const line = r.matches('details') ? r.querySelector(':scope > summary') : r;
    const box = e => e && e.getClientRects().length ? e.getBoundingClientRect().toJSON() : null;
    const part = s => box(line.querySelector(':scope > ' + s));
    return {name: line.querySelector('.lbl').textContent, link: r.matches('a'), row: box(line),
      pad: parseFloat(getComputedStyle(line).paddingRight), icon: part('svg.i'), label: part('.lbl'),
      value: part('.val'), chevron: part('.ch svg.i')};
  })"""

FILL = """([label, value]) => {
  const row = [...document.querySelectorAll('.ygrp .yrow')].find(r => r.querySelector('.val'));
  const lbl = row.querySelector('.lbl'), val = row.querySelector('.val');
  lbl.textContent = label;
  val.textContent = value;
  window.dispatchEvent(new Event('resize'));
}"""

FILLED = """() => {
  const row = [...document.querySelectorAll('.ygrp .yrow')].find(r => r.querySelector('.val'));
  const lbl = row.querySelector('.lbl'), val = row.querySelector('.val');
  const lines = e => { const r = document.createRange(); r.selectNodeContents(e);
    return new Set([...r.getClientRects()].map(q => Math.round(q.top))).size; };
  return {labelLines: lines(lbl), valueLines: lines(val),
    valueCut: val.scrollWidth - val.clientWidth,
    label: lbl.getBoundingClientRect().toJSON(), value: val.getBoundingClientRect().toJSON()};
}"""

LONG_VALUE = "Ask me every time before an assistant changes a deck, a list or the binder on this account"


@pytest.fixture(scope="module")
def server(tmp_path_factory: pytest.TempPathFactory) -> Iterator[Server]:
    s = Server(tmp_path_factory.mktemp("vc00"))
    s.start()
    try:
        yield s
    finally:
        s.stop()


@pytest.fixture(scope="module")
def account(server: Server) -> Iterator:

    exe = _chromium()
    sid = server.sign_in()
    with borrowed() as p:
        browser, page, errors = _page(p, server, sid, 1280, "light", exe)

        def show(width: int, *, large: bool = False, path: str = "/account"):
            page.set_viewport_size({"width": width, "height": 860})
            open_page(page, f"{server.base}{path}")
            if large:
                page.evaluate(ROOT_200)
                redrawn(page)
            return page

        yield show
        browser.close()
    assert errors == []


def rows_of(page) -> list[dict]:
    rows = page.evaluate(ROWS)
    assert len(rows) >= 6
    return rows


def mid(box: dict) -> float:
    return box["y"] + box["height"] / 2


def test_the_account_groups_stack_in_one_column_on_a_wide_screen(account) -> None:
    page = account(1280)
    boxes = [g.bounding_box() for g in page.locator(".ygrp:visible").all()]
    assert len(boxes) >= 2
    assert len({(round(b["x"]), round(b["width"])) for b in boxes}) == 1, boxes
    assert all(a["y"] + a["height"] <= b["y"] for a, b in zip(boxes, boxes[1:], strict=False)), boxes


@pytest.mark.parametrize(
    "width,large,under", [(375, True, True), (1280, False, False)], ids=["200-percent-phone", "wide"]
)
def test_the_name_goes_under_the_picture_only_when_there_is_little_room_beside_it(
    account, width: int, large: bool, under: bool
) -> None:
    page = account(width, large=large)
    picture = page.locator(".yme img").bounding_box()
    name = page.locator(".yme .who").bounding_box()
    assert (name["y"] >= picture["y"] + picture["height"]) is under, (picture, name)


def test_a_rows_icon_grows_with_its_words(account) -> None:
    small = [r["icon"]["width"] for r in rows_of(account(1280))]
    big = [r["icon"]["width"] for r in rows_of(account(1280, large=True))]
    assert all(b >= 1.8 * s for s, b in zip(small, big, strict=True)), (small, big)


def test_every_wide_rows_chevron_stays_at_the_rows_end(account) -> None:
    linked = [r for r in rows_of(account(1280)) if r["chevron"]]
    assert linked
    for r in linked:
        gap = r["row"]["right"] - r["chevron"]["right"]
        assert abs(gap - r["pad"]) <= 1.5, r


def test_a_long_trailing_value_never_breaks_the_labels_words(account) -> None:
    page = account(1280)
    page.evaluate(FILL, ["Notifications", " ".join([LONG_VALUE] * 2)])
    redrawn(page)
    got = page.evaluate(FILLED)
    assert got["labelLines"] == 1, got


def test_a_long_trailing_value_shows_whole_on_more_lines(account) -> None:
    page = account(1280)
    page.evaluate(FILL, ["Notifications", " ".join([LONG_VALUE] * 2)])
    redrawn(page)
    got = page.evaluate(FILLED)
    assert got["valueLines"] > 1 and got["valueCut"] <= 1, got


def test_a_390px_phones_rows_stack_so_a_long_value_shows_whole_under_its_label(account) -> None:
    page = account(390)
    page.evaluate(FILL, ["Notifications", LONG_VALUE])
    redrawn(page)
    got = page.evaluate(FILLED)
    assert got["value"]["y"] >= got["label"]["y"] + got["label"]["height"] - 1, got
    assert got["valueCut"] <= 1, got


def test_a_large_text_phone_row_keeps_the_icon_beside_the_words_and_the_value_under_them(account) -> None:
    rows = rows_of(account(375, large=True))
    valued = [r for r in rows if r["value"]]
    assert valued
    for r in valued:
        assert r["value"]["y"] >= r["label"]["y"] + r["label"]["height"] - 1, r
    for r in rows:
        assert r["icon"]["right"] <= r["label"]["x"] + 1, r
        assert not r["chevron"] or r["chevron"]["x"] >= r["label"]["right"] - 1, r


def test_a_stacked_row_with_no_value_centres_its_label_on_the_icon(account) -> None:
    bare = [r for r in rows_of(account(360)) if not r["value"]]
    assert bare
    for r in bare:
        assert abs(mid(r["label"]) - mid(r["icon"])) <= 1.5, r


def test_a_narrow_rows_icon_is_as_large_as_a_wide_rows_and_the_chevron_smaller(account) -> None:
    wide = rows_of(account(1280, large=True))[0]["icon"]["width"]
    for r in rows_of(account(375, large=True)):
        assert r["icon"]["width"] == pytest.approx(wide, abs=0.5), r
        assert not r["chevron"] or r["chevron"]["width"] < r["icon"]["width"] - 3, r


@pytest.mark.parametrize(
    "width,shown",
    [(360, True), (320, False)],
    ids=["360px-at-200-percent-keeps-the-chevron", "320px-at-200-percent-gives-its-room-to-the-label"],
)
def test_only_rows_narrower_than_a_360px_phone_at_200_percent_drop_the_chevron(
    account, width: int, shown: bool
) -> None:
    links = [r for r in rows_of(account(width, large=True)) if r["link"]]
    assert links
    assert all(bool(r["chevron"]) is shown for r in links), links


def test_a_narrow_column_on_a_wide_screen_stacks_its_rows_as_a_phone_does(account) -> None:
    page = account(1280, path="/binder")
    assert page.locator(".ygrp .rows").first.bounding_box()["width"] < 28 * 14
    page.evaluate(FILL, ["Notifications", LONG_VALUE])
    redrawn(page)
    got = page.evaluate(FILLED)
    assert got["value"]["y"] >= got["label"]["y"] + got["label"]["height"] - 1, got
