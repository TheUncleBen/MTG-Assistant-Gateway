from __future__ import annotations

from typing import Any

import pytest

from .test_kept_searchpanel_select_browser import BASE, PHONE, WIDE, browser, visit  # noqa: F401
from .test_settings_page_browser import _admin, server  # noqa: F401
from .test_suggest_browser import Server
from .waits import frame, open_page, page_ready, quiet

pytest.importorskip("playwright")

FOLDED_OPEN = "() => document.body.classList.contains('search-open')"
BOX = ".topbar .topsearch input"


def unfold(page: Any) -> None:
    page.locator(".topbar .searchbtn").click()
    page.wait_for_function(f"() => document.activeElement.matches('{BOX}')")
    quiet(page)


def test_the_phones_back_folds_the_search_box_and_stays_on_the_page(visit) -> None:  # noqa: F811
    page = visit("")
    unfold(page)
    page.evaluate("() => history.back()")
    page.wait_for_function("() => !document.body.classList.contains('search-open')", timeout=3000)
    assert page.url == f"{BASE}/p"


def test_escape_in_the_search_box_folds_it_only_once_it_is_empty(visit) -> None:  # noqa: F811
    page = visit("")
    unfold(page)
    page.locator(BOX).fill("sol")
    page.keyboard.press("Escape")
    frame(page)
    assert page.evaluate(FOLDED_OPEN)
    page.locator(BOX).fill("")
    page.keyboard.press("Escape")
    page.keyboard.press("Escape")
    page.wait_for_function("() => !document.body.classList.contains('search-open')")


def test_escape_leaves_the_search_box_open_under_something_opened_over_it(visit) -> None:  # noqa: F811
    page = visit("")
    unfold(page)
    page.evaluate(
        "() => { document.activeElement.blur();"
        " window.__over = window.MtgLayers.open({name: 'over', entry: false, close() {}}); }"
    )
    page.keyboard.press("Escape")
    frame(page)
    assert page.evaluate(FOLDED_OPEN)
    page.evaluate("() => window.MtgLayers.release(window.__over)")
    page.keyboard.press("Escape")
    page.wait_for_function("() => !document.body.classList.contains('search-open')")


def test_a_window_widened_past_the_fold_ends_the_unfolded_box_and_its_layer(visit) -> None:  # noqa: F811
    page = visit("")
    unfold(page)
    assert page.evaluate("() => window.MtgLayers.top().name") == "topsearch"
    page.set_viewport_size({"width": 1280, "height": 800})
    page.wait_for_function("() => !window.MtgLayers.top()", timeout=3000)
    assert not page.evaluate(FOLDED_OPEN)


SHORTEN = """hint => { const i = document.querySelector('.topbar .topsearch input');
  i.setAttribute('data-ph-full', hint); i.removeAttribute('data-ph'); i.setAttribute('placeholder', 'S');
  window.dispatchEvent(new Event('resize')); }"""
FOLD = "() => document.body.classList.contains('search-fold')"


def test_the_search_box_folds_when_its_whole_hint_would_not_fit_though_a_shorter_one_would(
    visit,  # noqa: F811
) -> None:
    page = visit("", how=WIDE)
    frame(page)
    assert not page.evaluate(FOLD)
    page.evaluate(SHORTEN, "Cards and decks " * 12)
    page.wait_for_function(FOLD, timeout=3000)


ROOM = """spare => { const i = document.querySelector('.topbar .topsearch input');
  const folded = document.body.classList.contains('search-fold');
  document.body.classList.remove('search-fold');
  const cs = getComputedStyle(i), ctx = document.createElement('canvas').getContext('2d');
  ctx.font = cs.fontStyle + ' ' + cs.fontWeight + ' ' + cs.fontSize + ' ' + cs.fontFamily;
  const want = ctx.measureText(i.getAttribute('data-ph-full') || i.placeholder).width + spare;
  const room = () => i.clientWidth - parseFloat(cs.paddingLeft) - parseFloat(cs.paddingRight);
  let width = 200;
  for (let n = 0; n < 20; n++) {
    i.style.width = i.style.minWidth = width + 'px';
    if (Math.abs(room() - want) <= 1) break;
    width += want - room();
  }
  const got = room() - want + spare;
  document.body.classList.toggle('search-fold', folded);
  window.dispatchEvent(new Event('resize'));
  return got; }"""


def test_a_folded_box_unfolds_only_with_room_to_spare_so_it_never_flickers(visit) -> None:  # noqa: F811
    page = visit("", how=WIDE)

    def folded_with(spare: int) -> bool:
        assert abs(page.evaluate(ROOM, spare) - spare) <= 1
        frame(page)
        frame(page)
        return page.evaluate(FOLD)

    assert folded_with(1) is False
    assert folded_with(-6) is True
    assert folded_with(1) is True
    assert folded_with(12) is False


def test_a_refused_saves_confirmation_keeps_the_servers_sentence_until_the_value_changes(
    browser,  # noqa: F811
    server: Server,  # noqa: F811
) -> None:
    ctx = browser.new_context(**WIDE)
    ctx.add_cookies([{"name": "mtg_session", "value": _admin(server), "url": server.base}])
    page = ctx.new_page()
    try:
        open_page(page, f"{server.base}/admin/settings")
        page.fill("#f-archidekt_backup_copies", "05")
        page.locator("#g-backups button.primary").click()
        page_ready(page, idle=True)
        said = page.locator("#s-row-archidekt_backup_copies .set-confirm .said")
        assert said.inner_text() == "You lowered this from 10 to 5."
        page.fill("#f-archidekt_backup_copies", "4")
        assert said.inner_text() == "You lowered this from 10 to 4."
    finally:
        ctx.close()


OLD_ENGINE = "String.prototype.normalize = undefined;"
SUGGEST = (
    "<label for='w'>Card</label><input id='w' data-suggest='static' "
    'data-options=\'["Sol Ring", "Arcane Signet"]\'>'
)


def test_an_engine_without_normalize_still_suggests_and_marks_the_typed_words(visit) -> None:  # noqa: F811
    page = visit(SUGGEST, how=WIDE, before=OLD_ENGINE)
    page.locator("#w").press_sequentially("ring")
    page.locator(".suggest-list [role=option]").first.wait_for(timeout=3000)
    assert page.locator(".suggest-list [role=option] mark").all_inner_texts() == ["Ring"]
    assert page.errors == []
