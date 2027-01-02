from __future__ import annotations

import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import pytest

from .test_cardsearch_browser import CATALOG, _chromium
from .test_deck_menu_browser import PNG
from .test_editor_browser import _link
from .test_suggest_browser import Server
from .waits import frame, open_page, settled

pytest.importorskip("playwright")

LONG_WORD = "Asmoranomardicadaistinaculdacarissimus"
SHORT = ["Opt", "Sol Ring"]
BOXES = """(sel) => [...document.querySelectorAll(sel)].filter(e => e.getClientRects().length).map(e => {
  const r = e.getBoundingClientRect();
  return {x: r.left, y: r.top, r: r.right, b: r.bottom, w: r.width, h: r.height};
})"""


def build(tmp: Path) -> Server:
    s = Server(tmp, watchlists_enabled=True, admin_group="mtg-admins")
    s.sf.catalog = CATALOG
    s.app.state.gateway.scan.names.set_names(s.sf.catalog)
    object.__setattr__(s.app.state.gateway.settings, "writes_enabled", True)
    return s


def sign_in(s: Server) -> str:
    sid = _link(s)
    s.db.upsert_user(
        "user-1",
        email="alice@example.test",
        name="Alice",
        preferred_username="alice",
        groups=["mtg-admins"],
    )
    return sid


@contextmanager
def serving(s: Server) -> Iterator[Server]:
    s.start()
    try:
        yield s
    finally:
        s.stop()


@pytest.fixture(scope="module")
def chromium() -> Iterator[Any]:
    from playwright.sync_api import sync_playwright

    exe = _chromium()
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=exe, args=["--no-sandbox"])
        yield browser
        browser.close()


def opener(chromium: Any, s: Server, sid: str) -> Callable[..., Any]:
    @contextmanager
    def at(path: str, width: int, *, zoom: int = 100, height: int = 860, pictures: bool = True):
        ctx = chromium.new_context(viewport={"width": width, "height": height})
        ctx.add_cookies([{"name": "mtg_session", "value": sid, "url": s.base}])
        ctx.route(
            "https://cards.scryfall.io/**",
            lambda r: r.fulfill(content_type="image/png", body=PNG) if pictures else r.abort(),
        )
        if zoom != 100:
            ctx.add_init_script(
                "addEventListener('DOMContentLoaded', () => "
                f"document.documentElement.style.setProperty('font-size', '{zoom * 0.14}px', 'important'))"
            )
        page = ctx.new_page()
        try:
            open_page(page, f"{s.base}{path}")
            settled(page)
            frame(page)
            yield page
        finally:
            ctx.close()

    return at


def boxes(page: Any, selector: str) -> list[dict[str, float]]:
    return page.evaluate(BOXES, selector)


def box(page: Any, selector: str) -> dict[str, float]:
    found = boxes(page, selector)
    assert found, selector
    return found[0]


def _seed(s: Server) -> None:
    now = int(time.time())
    with s.db.tx() as c:
        for i, name in enumerate([*SHORT, f"{LONG_WORD} the Unbroken"]):
            c.execute(
                "INSERT INTO watch_cards (id, sub, name, set_code, collector_number, finish, scryfall_id, "
                "created_at) VALUES (?, 'user-1', ?, 'cmm', ?, 'nonfoil', ?, 0)",
                (f"w{i}", name, str(100 + i), f"id-{i}"),
            )
            for d in range(1 if name in SHORT else 9):
                c.execute(
                    "INSERT INTO price_points (scryfall_id, day, usd) VALUES (?, date('now', ?), ?)",
                    (f"id-{i}", f"-{d} day", (1.5 if name in SHORT else 1234.5) + d),
                )
    for cid, client, redirect in (
        ("c-claude", "Claude", "https://claude.ai/api/mcp/auth_callback"),
        ("c-gpt", "ChatGPT", "https://chatgpt.com/connector_platform_oauth_redirect"),
    ):
        s.db.save_client(cid, {"client_name": client, "redirect_uris": [redirect]})
        s.db.note_assistant("user-1", "claude" if "claude.ai" in redirect else "openai", cid)
        s.db.save_token(
            f"tok-{cid}",
            kind="access",
            client_id=cid,
            sub="user-1",
            scopes=["mtg"],
            resource=None,
            family=f"f-{cid}",
            expires_at=now + 3600,
        )
    s.db.put_card_model("kenrith, the returned king", "Kenrith, the Returned King", "{}", "user-1", now - 60)


@pytest.fixture(scope="module")
def at(chromium: Any, tmp_path_factory: pytest.TempPathFactory) -> Iterator[Callable[..., Any]]:
    s = build(tmp_path_factory.mktemp("vd00"))
    with serving(s):
        sid = sign_in(s)
        _seed(s)
        yield opener(chromium, s, sid)


def test_openais_mark_is_drawn_larger_for_the_clear_space_in_its_file_in_the_same_slot(
    at: Callable[..., Any],
) -> None:
    with at("/account/assistants", 1280) as page:
        claude = box(page, ".yrow.app .alogo:not(.oa) img")
        openai = box(page, ".yrow.app .alogo.oa img")
        slots = boxes(page, ".yrow.app .alogo")
        slot = box(page, ".yrow.app .alogo.oa")
        assert openai["w"] >= claude["w"] * 1.4 and openai["h"] >= claude["h"] * 1.4
        assert len(slots) == 2 and len({(s["w"], s["h"]) for s in slots}) == 1
        assert abs((openai["x"] + openai["r"]) - (slot["x"] + slot["r"])) <= 1


@pytest.mark.parametrize("path", ["/account/assistants", "/account/assistants/claude"])
def test_the_disconnect_button_at_the_foot_spans_the_column(at: Callable[..., Any], path: str) -> None:
    with at(path, 1280) as page:
        column = box(page, ".ydisc")
        button = box(page, ".ydisc .btn")
        assert column["w"] > 320
        assert abs(button["w"] - column["w"]) <= 1


def test_the_menu_dots_stand_beside_the_cards_name_on_a_closed_fold(at: Callable[..., Any]) -> None:
    with at("/admin/models", 344, zoom=200) as page:
        row = ".amo .ui-table .tr.model"
        name = box(page, f"{row} .title .t")
        menu = box(page, f"{row} .kebab")
        line = page.locator(f"{row} .title .t").first.evaluate(
            "(e) => parseFloat(getComputedStyle(e).lineHeight)"
        )
        middle = (menu["y"] + menu["b"]) / 2
        assert menu["x"] >= name["r"] - 1 and abs(middle - name["y"] - line / 2) <= 6, (name, menu, line)
        assert menu["r"] <= 344


def test_a_narrow_admin_table_gives_the_cards_name_the_whole_first_line(at: Callable[..., Any]) -> None:
    with at("/admin/models", 320, zoom=200) as page:
        row = ".amo .ui-table .tr.model"
        name = box(page, f"{row} .title .t")
        menu = box(page, f"{row} .kebab")
        assert name["r"] >= menu["r"] - 1
        assert menu["y"] >= name["b"] - 1


TOOLS = "form.bn-tools"


def test_select_ends_the_sort_row_on_a_screen_where_form_buttons_are_full_width(
    at: Callable[..., Any],
) -> None:
    with at("/binder?show=all", 520) as page:
        form = box(page, TOOLS)
        sort = box(page, f"{TOOLS} > .ui-sort")
        select = box(page, f"{TOOLS} .bn-select")
        assert select["y"] < sort["b"] and sort["y"] < select["b"]
        assert abs(select["r"] - form["r"]) <= 1
        assert select["w"] < sort["w"] * 0.6


@pytest.mark.parametrize(("width", "zoom"), [(344, 100), (390, 200)], ids=["phone", "large-text"])
def test_a_row_too_narrow_for_sort_and_select_stacks_them_each_full_width(
    at: Callable[..., Any], width: int, zoom: int
) -> None:
    with at("/binder?show=all", width, zoom=zoom) as page:
        form = box(page, TOOLS)
        sort = box(page, f"{TOOLS} > .ui-sort")
        select = box(page, f"{TOOLS} .bn-select")
        assert select["y"] >= sort["b"] - 1
        assert abs(sort["w"] - form["w"]) <= 1 and abs(select["w"] - form["w"]) <= 1


def test_a_narrow_binder_list_puts_the_price_under_the_name_beside_the_picture(
    at: Callable[..., Any],
) -> None:
    with at("/binder?show=all&q=Sol", 390, zoom=200) as page:
        name = box(page, ".bn-open .nm")
        price = box(page, ".bn-open .pr")
        picture, line = box(page, ".bn-open .pic"), box(page, ".bn-open")
        assert price["y"] >= name["b"] - 1
        assert abs(price["r"] - line["r"]) <= 1 and price["x"] >= name["x"] >= picture["r"]


def test_a_narrow_binder_list_gives_its_rows_side_padding_to_the_name(at: Callable[..., Any]) -> None:
    def padding(width: int, zoom: int) -> float:
        with at("/binder?show=all&q=Sol", width, zoom=zoom) as page:
            pixels = page.eval_on_selector(".bn-row", "e => parseFloat(getComputedStyle(e).paddingRight)")
            return pixels / (14 * zoom / 100)

    narrow, roomy = padding(390, 200), padding(520, 100)
    assert narrow <= 0.5 < 0.8 <= roomy, (narrow, roomy)


def test_a_name_whose_longest_word_has_no_room_beside_the_price_has_the_price_under_it(
    at: Callable[..., Any],
) -> None:
    with at("/binder?show=all&q=Unbroken", 400) as page:
        assert box(page, ".bn-rows")["w"] > 22 * 16
        name = box(page, ".bn-open .nm")
        price = box(page, ".bn-open .pr")
        assert price["y"] >= name["b"] - 1
        assert abs(price["r"] - box(page, ".bn-open")["r"]) <= 1


def test_a_binder_cards_picture_keeps_its_size_at_any_text_size(at: Callable[..., Any]) -> None:
    sizes = []
    for zoom in (100, 200):
        with at("/binder?show=all&q=Sol", 840, zoom=zoom) as page:
            picture = box(page, ".bn-open .pic")
            sizes.append((picture["w"], box(page, ".bn-open .nm")["h"]))
    assert abs(sizes[0][0] - sizes[1][0]) <= 0.5
    assert sizes[1][1] > sizes[0][1] * 1.5


def test_every_alert_default_box_has_one_size_and_place_with_a_dollar_or_a_percent(
    at: Callable[..., Any],
) -> None:
    with at("/binder/settings", 1280) as page:
        inputs = boxes(page, ".bn-num input")
        assert len(inputs) == 6
        for side in ("x", "w"):
            assert max(b[side] for b in inputs) - min(b[side] for b in inputs) <= 0.5, inputs


def test_a_field_with_its_unit_lines_up_with_its_label_when_it_wraps_under_it(
    at: Callable[..., Any],
) -> None:
    with at("/binder?show=all", 390, zoom=200) as page:
        page.evaluate("() => MtgBox.openElement(document.getElementById('bn-alerts'))")
        page.locator("#bn-alerts input[value=own]").check()
        settled(page)
        field = "#bn-alerts .bn-num:has([name=alert_drop])"
        label = box(page, f"{field} > span:first-child")
        entry = box(page, f"{field} input")
        unit = box(page, f"{field} .unit")
        assert entry["y"] >= label["b"] - 1
        assert abs(entry["x"] - label["x"]) <= 1.5
        assert (
            entry["x"] < unit["x"]
            and unit["r"] <= entry["r"]
            and entry["y"] < unit["y"] < unit["b"] < entry["b"]
        )


def test_the_binder_settings_fields_are_shown_though_their_group_has_no_rows(at: Callable[..., Any]) -> None:
    with at("/binder/settings", 1280) as page:
        assert len(boxes(page, ".bn-set .ygrp.bn-keep input[inputmode=decimal]")) == 6


def test_the_binder_settings_save_sits_at_the_right_end_of_its_row(at: Callable[..., Any]) -> None:
    with at("/binder/settings", 1280) as page:
        row = box(page, ".bn-save")
        save = box(page, ".bn-save button")
        assert abs(save["r"] - row["r"]) <= 1 and save["x"] > row["x"] + row["w"] / 2


@pytest.mark.parametrize("width", [1366, 924])
def test_the_binder_shows_both_its_panes_one_below_the_other_at_large_text(
    at: Callable[..., Any], width: int
) -> None:
    with at("/binder", width, zoom=200) as page:
        assert box(page, ".bn > .bn-main")["y"] >= box(page, ".bn > .bn-lib")["b"]
