from __future__ import annotations

import copy
import io
import re
from collections.abc import Iterator

import pytest
from PIL import Image

from .test_kept_companion_settings_deck_extras_browser import box, chromium
from .test_printing_picker_browser import PNG, Server
from .waits import expect, open_page, redrawn, sized

pytest.importorskip("playwright")

__all__ = ["chromium"]

LONG_NAME = "Asmoranomardicadaistinaculdacarasmoranomardicadaistinaculdacar"[:64]
LONG_CARD = "Asmoranomardicadaistinaculdacar"
THEIRS = 61
LONG_OWNED = 62


def _seed(ark) -> None:
    ark.users[LONG_NAME] = {**ark.users["amy"], "id": 990}
    for i, user in enumerate(("bo", "cy", "di")):
        ark.votes[(user, 300042)] = 1
        ark.votes[(user, 300000 + THEIRS)] = 1 if i else -1
    for card in ark.decks[42]["cards"]:
        card["card"]["oracleCard"]["salt"] = 1.5
    for did, owner in ((THEIRS, "amy"), (LONG_OWNED, LONG_NAME)):
        other = copy.deepcopy(ark.decks[42])
        other.update(id=did, owner={"username": owner})
        ark.decks[did] = other
    for card in ark.decks[42]["cards"]:
        if "Commander" in (card.get("categories") or []):
            card["card"] = copy.deepcopy(card["card"])
            card["card"]["oracleCard"]["name"] = LONG_CARD


@pytest.fixture(scope="module")
def site(tmp_path_factory: pytest.TempPathFactory) -> Iterator[tuple[Server, str]]:
    server = Server(tmp_path_factory.mktemp("banner"), writes=True)
    _seed(server.ark)
    server.start()
    try:
        yield server, server.sign_in_and_link()
    finally:
        server.stop()


@pytest.fixture
def visit(site, chromium) -> Iterator[object]:
    server, sid = site
    opened = []

    def go(path: str, width: int, text: float = 14, scripts: bool = True, dense: int = 1):
        kw = {"has_touch": True, "is_mobile": True} if width < 600 else {}
        ctx = chromium.new_context(
            viewport={"width": width, "height": 900},
            service_workers="block",
            java_script_enabled=scripts,
            device_scale_factor=dense,
            **kw,
        )
        opened.append(ctx)
        ctx.add_cookies([{"name": "mtg_session", "value": sid, "url": server.base}])
        ctx.route(
            re.compile(r"https://cards\.scryfall\.io/.*"),
            lambda route: route.fulfill(status=200, content_type="image/png", body=PNG),
        )
        page = ctx.new_page()
        open_page(page, server.base + path)
        if text != 14:
            page.evaluate(
                sized("t => document.documentElement.style.setProperty('font-size', t + 'px', 'important')"),
                text,
            )
            page.evaluate("() => window.dispatchEvent(new Event('resize'))")
            redrawn(page)
        return page

    yield go
    for ctx in opened:
        ctx.close()


def game(visit, width: int, text: float = 14):
    page = visit("/decks/42/goldfish", width, text)
    expect(page.locator(".gf-card").first).to_be_visible()
    redrawn(page)
    return page


def test_the_solo_test_words_take_the_spare_width_and_its_buttons_keep_their_own(visit) -> None:
    page = game(visit, 1280)
    line = box(page.locator(".gf-solo"))
    words = box(page.locator(".gf-solo > span").first)
    buttons = box(page.locator(".gf-solo .gf-acts"))
    assert words["w"] > line["w"] * 0.6 and buttons["w"] < line["w"] * 0.3, (line, words, buttons)


def test_the_game_buttons_of_a_phone_share_a_line_they_all_fit_on(visit) -> None:
    page = game(visit, 599, 12)
    buttons = page.locator(".gf-controls > button:visible")
    seen = [box(buttons.nth(i)) for i in range(buttons.count())]
    size = box(page.locator(".gf-controls .gf-size"))
    assert len(seen) >= 3 and {round(s["y"]) for s in seen} == {round(size["y"])}, (seen, size)
    for i, taken in enumerate(seen):
        own = buttons.nth(i).evaluate(
            "b => { const c = b.cloneNode(true); c.style.cssText = 'position:absolute;width:max-content;"
            "flex:none'; b.parentElement.appendChild(c); const w = c.getBoundingClientRect().width;"
            " c.remove(); return w; }"
        )
        assert taken["w"] > own + 8, (i, own, taken)


def test_card_size_on_its_own_line_of_a_phone_fills_it_with_its_switch(visit) -> None:
    page = game(visit, 390)
    cell = box(page.locator(".gf-size"))
    label = box(page.locator(".gf-size .lbl"))
    switch = box(page.locator(".gf-size .sizeseg"))
    assert cell["w"] >= box(page.locator(".gf-controls"))["w"] - 1, cell
    assert switch["x"] - label["r"] <= 12 and abs(switch["r"] - cell["r"]) <= 1, (cell, label, switch)


def test_card_size_takes_the_rest_of_its_line_from_the_last_game_button_to_the_end(visit) -> None:
    page = game(visit, 1280)
    controls = box(page.locator(".gf-controls"))
    last = max((box(b) for b in page.locator(".gf-controls > button:visible").all()), key=lambda b: b["r"])
    label = box(page.locator(".gf-size .lbl"))
    switch = box(page.locator(".gf-size .sizeseg"))
    assert abs(label["y"] + label["h"] / 2 - (last["y"] + last["h"] / 2)) <= 2, (last, label)
    assert label["x"] >= last["r"] and abs(switch["r"] - controls["r"]) <= 1, (last, label, switch)


INSIDE = """c => { const card = c.getBoundingClientRect(), out = [];
  for (const e of c.querySelectorAll('.ph .nm, .ph .ty')) {
    const range = document.createRange(); range.selectNodeContents(e);
    for (const r of range.getClientRects())
      if (r.left < card.left - 1 || r.right > card.right + 1 || r.top < card.top - 1
          || r.bottom > card.bottom + 1) out.push([e.textContent, Math.round(r.right - card.right),
                                                  Math.round(r.bottom - card.bottom)]); }
  return {out, w: card.width, h: card.height, right: card.right}; }"""


def test_a_card_without_a_picture_keeps_all_its_words_inside_it_at_200_percent_text(visit) -> None:
    page = game(visit, 320, 28)
    card = page.locator(".gf-card", has=page.locator(".ph .nm", has_text=LONG_CARD)).first
    seen = card.evaluate(INSIDE)
    assert seen["out"] == [], seen
    assert abs(seen["h"] - seen["w"] * 88 / 63) <= 1, seen
    assert seen["right"] <= 320, seen


HITS = """m => [...m.querySelectorAll('a, button')].map(a => {
  const r = a.getBoundingClientRect();
  const hit = document.elementFromPoint(r.left + 20, r.top + r.height / 2);
  return !!hit && m.contains(hit); })"""


@pytest.mark.parametrize("width", [390, 1280])
def test_an_open_banner_menu_shows_every_item_over_what_lies_below_the_banner(visit, width: int) -> None:
    page = visit("/decks/42", width, scripts=False)
    page.locator(".banner details.deckmore > summary").click()
    menu = page.locator(".banner details.deckmore .menu")
    expect(menu).to_be_visible()
    assert box(menu)["b"] > box(page.locator(".banner"))["b"] + 100
    assert box(menu)["b"] > box(page.locator(".toolbar"))["y"] + 50
    hits = menu.evaluate(HITS)
    assert hits and all(hits), hits


def _lum(rgb: list[float]) -> float:
    def one(v: float) -> float:
        v /= 255
        return v / 12.92 if v <= 0.04045 else ((v + 0.055) / 1.055) ** 2.4

    return 0.2126 * one(rgb[0]) + 0.7152 * one(rgb[1]) + 0.0722 * one(rgb[2])


def pixels(shot: bytes) -> tuple[int, list[tuple[int, int, int]]]:
    with Image.open(io.BytesIO(shot)) as img:
        rgb = img.convert("RGB")
        return rgb.width, [rgb.getpixel((x, y)) for y in range(rgb.height) for x in range(rgb.width)]


@pytest.mark.parametrize("width", [390, 1280])
def test_the_orange_figures_on_the_banner_read_at_4_5_to_1(visit, width: int) -> None:
    page = visit("/decks/42", width)
    figure = page.locator(".banner .row b.orange:visible").first
    expect(figure).to_be_visible()
    ink = [float(v) for v in re.findall(r"[\d.]+", figure.evaluate("e => getComputedStyle(e).color"))[:3]]
    figure.evaluate("e => e.style.setProperty('color', 'transparent', 'important')")
    behind = pixels(figure.screenshot())[1]
    worst = min((max(_lum(ink), _lum(p)) + 0.05) / (min(_lum(ink), _lum(p)) + 0.05) for p in behind)
    assert worst >= 4.5, (ink, worst)


LINES = """g => { const lines = new Map();
  for (const e of g.children) { const r = e.getBoundingClientRect(); if (!r.width) continue;
    const at = Math.round(r.top);
    lines.set(at, Math.max(lines.get(at) || 0, r.right)); }
  return {end: g.getBoundingClientRect().right, lines: [...lines.values()]}; }"""


@pytest.mark.parametrize(("width", "text"), [(1280, 14), (653, 28), (884, 28)])
def test_every_line_of_social_buttons_is_shared_out_to_its_end(visit, width: int, text: int) -> None:
    page = visit(f"/decks/{THEIRS}", width, text)
    seen = page.locator(".banner .social").evaluate(LINES)
    assert seen["lines"] and all(abs(end - seen["end"]) <= 1 for end in seen["lines"]), seen


WORD_LINES = """g => [...g.querySelectorAll('.soc:not([data-social=follow]) > span:not(.nb)')].map(e => {
  const range = document.createRange(); range.selectNodeContents(e);
  return [e.textContent, new Set([...range.getClientRects()].map(r => Math.round(r.top))).size]; })"""


@pytest.mark.parametrize("width", [390, 520])
def test_a_one_word_social_button_keeps_its_word_on_one_line(visit, width: int) -> None:
    page = visit("/decks/42", width)
    seen = page.locator(".banner .social").evaluate(WORD_LINES)
    assert [w for w, _ in seen] == ["Like", "Bookmark", "Comments", "Proposals"], seen
    assert all(lines == 1 for _, lines in seen), seen


def test_social_buttons_have_the_corners_and_height_of_the_banners_other_buttons(visit) -> None:
    page = visit("/decks/42", 1280)
    look = "e => [getComputedStyle(e).borderTopLeftRadius, e.getBoundingClientRect().height]"
    usual = page.locator(".banner .controls .primary .deckmenu").evaluate(look)
    buttons = page.locator(".banner .social .soc:visible")
    assert buttons.count() >= 4
    assert [buttons.nth(i).evaluate(look) for i in range(buttons.count())] == [usual] * buttons.count()


def ink_rows(shot: bytes) -> tuple[int, int]:
    width, seen = pixels(shot)
    base = seen[0]
    rows = [
        i // width for i, p in enumerate(seen) if sum(abs(a - b) for a, b in zip(p, base, strict=True)) > 150
    ]
    return min(rows), max(rows)


@pytest.mark.parametrize("text", [21, 35])
def test_the_like_count_of_a_phone_sits_level_with_the_heart(visit, text: int) -> None:
    page = visit("/decks/42", 390, text, dense=4)
    like = page.locator(".banner .soc[data-social=vote]")
    like.scroll_into_view_if_needed()
    expect(like.locator(".n")).to_have_text("3")
    heart = box(like.locator("svg"))
    at = box(like.locator(".n"))
    drawn = like.locator("svg").evaluate(
        "(e) => { const r = [...e.children].map((c) => c.getBoundingClientRect());"
        " return (Math.min(...r.map((q) => q.top)) + Math.max(...r.map((q) => q.bottom))) / 2; }"
    )
    middles = []
    for part in (at, heart):
        clip = {"x": part["x"], "y": at["y"] - 8, "width": part["w"], "height": at["h"] + 16}
        middles.append(sum(ink_rows(page.screenshot(clip=clip))) / 8)
    level = middles[1] - (drawn - heart["y"] - heart["h"] / 2)
    assert abs(middles[0] - level) <= 0.6, (middles, level, heart)


def test_the_owner_floats_beside_the_title_and_leaves_the_rows_the_whole_banner(visit) -> None:
    for width, text in ((1280, 14), (884, 28)):
        page = visit("/decks/42", width, text)
        content = box(page.locator(".banner .content"))
        owner = box(page.locator(".banner .owner"))
        title = box(page.locator(".banner h1.deckname"))
        info = box(page.locator(".banner .info"))
        assert title["y"] < owner["b"] and owner["y"] < title["b"], (owner, title)
        assert abs(owner["r"] - content["r"]) <= 1 and owner["x"] > content["x"] + content["w"] / 2, owner
        assert abs(info["w"] - content["w"]) <= 1, (info, content)


def test_a_phone_banner_names_the_owner_in_the_facts_and_drops_the_large_block(visit) -> None:
    wide = visit("/decks/42", 1280)
    expect(wide.locator(".banner .owner")).to_be_visible()
    phone = visit("/decks/42", 390)
    expect(phone.locator(".banner .rows .owner-sm")).to_be_visible()
    expect(phone.locator(".banner .owner")).to_be_hidden()


def test_a_phones_facts_flow_on_as_one_text_across_their_rows(visit) -> None:
    page = visit("/decks/42", 390)
    owner = box(page.locator(".banner .rows .owner-sm"))
    fmt = box(page.locator(".banner .rows .fmt"))
    assert abs((owner["y"] + owner["h"] / 2) - (fmt["y"] + fmt["h"] / 2)) <= 4, (owner, fmt)


PARTS = """rows => { const edge = rows.getBoundingClientRect(), out = [];
  for (const e of rows.querySelectorAll('.row > *')) {
    if (!e.getClientRects().length || e.matches('.legal, .owner-sm')) continue;
    const range = document.createRange(); range.selectNodeContents(e);
    const lines = new Set([...range.getClientRects()].filter(r => r.width).map(r => Math.round(r.top)));
    const r = e.getBoundingClientRect();
    out.push([e.textContent, lines.size, Math.round(r.right - edge.right)]); }
  return out; }"""


@pytest.mark.parametrize("width", [320, 360, 390, 430])
def test_a_phones_facts_break_between_their_parts_at_200_percent_text(visit, width: int) -> None:
    page = visit("/decks/42", width, 28)
    seen = page.locator(".banner .rows").evaluate(PARTS)
    assert len(seen) >= 3 and all(over <= 1 for _, _, over in seen), seen
    assert all(lines == 1 for words, lines, _ in seen if len(words) <= 12), seen
    assert page.evaluate("() => document.documentElement.scrollWidth") <= width


@pytest.mark.parametrize(("width", "text"), [(320, 14), (390, 28)])
def test_a_one_word_owner_name_of_64_letters_stays_inside_the_phone(visit, width: int, text: int) -> None:
    page = visit(f"/decks/{LONG_OWNED}", width, text)
    name = page.locator(".banner .rows .owner-sm")
    expect(name).to_have_text(LONG_NAME)
    assert box(name)["r"] <= width and box(name)["x"] >= 0, box(name)
    assert page.evaluate("() => document.documentElement.scrollWidth") <= width


def test_the_owners_name_is_a_44_px_target_that_adds_nothing_to_the_facts_line(visit) -> None:
    page = visit("/decks/42", 390)
    name = box(page.locator(".banner .rows .owner-sm"))
    fmt = box(page.locator(".banner .rows .fmt"))
    reach = page.locator(".banner .rows .owner-sm").evaluate(
        "e => Math.max(e.offsetWidth, parseFloat(getComputedStyle(e, '::after').width))"
    )
    assert name["h"] >= 44 and reach >= 44, (name, reach)
    rows = box(page.locator(".banner .rows"))
    assert name["y"] < fmt["y"] < name["b"], (name, fmt)
    assert fmt["y"] - rows["y"] <= 5, (rows, fmt)
