from __future__ import annotations

import pytest

from .kept_browser import borrowed, one_browser  # noqa: F401
from .test_box_browser import BoxServer, _box, _ctx, _exe, _gone, kit  # noqa: F401
from .waits import open_page, quiet, resize, settled

pytest.importorskip("playwright")

LONG_BOX = """() => {
  const body = document.createElement('div');
  for (let i = 0; i < 60; i++) body.appendChild(document.createElement('p')).textContent = 'Line ' + i;
  window.__box = window.MtgBox.open({ title: 'Export the deck', body,
    actions: ['Copy', 'Download', 'Close'].map((t) => window.MtgBox.button(t, 'btn')) });
}"""
PINNED = """() => {
  const p = window.__box.panel, flows = p.classList.contains('flow');
  p.classList.remove('flow');
  const got = { rows: p.querySelector('.bh').offsetHeight + p.querySelector('.acts').offsetHeight,
           all: p.getBoundingClientRect().height - p.querySelector('.body').clientHeight,
           line: parseFloat(getComputedStyle(p.querySelector('.body')).lineHeight),
           flows };
  p.classList.toggle('flow', flows);
  return got;
}"""
TWO_FRAMES = "() => new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(() => r())))"


def _open_long_box(p, server: BoxServer, exe):
    browser, page, errors = _ctx(p, server, server.sign_in(), 360, exe=exe)
    open_page(page, f"{server.base}/box-kit", idle=False)
    page.evaluate(LONG_BOX)
    settled(page)
    return browser, page, errors


def _at_height(page, height: float) -> dict:
    resize(page, {"width": 360, "height": round(height)})
    page.evaluate(TWO_FRAMES)
    page.evaluate(TWO_FRAMES)
    return page.evaluate(PINNED)


def test_title_and_footer_stay_pinned_as_long_as_five_lines_show_between_them(
    kit: BoxServer,  # noqa: F811
) -> None:

    exe = _exe()
    with borrowed() as p:
        browser, page, errors = _open_long_box(p, kit, exe)
        first = page.evaluate(PINNED)
        rows, whole, line = first["rows"], first["all"], first["line"]
        off = 800 - page.evaluate("() => window.__box.panel.getBoundingClientRect().height")
        assert whole > rows + 8 and not first["flows"], first
        assert not _at_height(page, off + whole + 5 * line + 12)["flows"]
        assert _at_height(page, whole + 3 * line)["flows"]
        assert not _at_height(page, 800)["flows"]
        assert errors == []
        browser.close()


def test_a_burst_of_size_changes_fits_the_box_once_a_frame_later_never_inside_the_report(
    kit: BoxServer,  # noqa: F811
) -> None:

    exe = _exe()
    burst = """(n) => new Promise((done) => {
      const body = window.__box.panel.querySelector('.body');
      const real = Object.getOwnPropertyDescriptor(Element.prototype, 'scrollHeight').get;
      let fits = 0;
      Object.defineProperty(body, 'scrollHeight', {configurable: true, get() { fits += 1;
        return real.call(this); }});
      for (let i = 0; i < n; i++) dispatchEvent(new Event('resize'));
      const at_once = fits;
      requestAnimationFrame(() => requestAnimationFrame(() => {
        delete body.scrollHeight; done([at_once, fits]); }));
    })"""
    with borrowed() as p:
        browser, page, errors = _open_long_box(p, kit, exe)
        page.evaluate(TWO_FRAMES)
        one, many = page.evaluate(burst, 1), page.evaluate(burst, 6)
        assert one[0] == 0 and many[0] == 0 and one[1] == many[1] > 0, (one, many)
        assert errors == []
        browser.close()


def test_a_box_opened_over_a_box_replaces_it_and_one_back_closes_it(kit: BoxServer) -> None:  # noqa: F811

    exe = _exe()
    with borrowed() as p:
        browser, page, errors = _ctx(p, kit, kit.sign_in(), 390, exe=exe)
        open_page(page, f"{kit.base}/box-kit", idle=False)
        page.evaluate("() => { window.MtgBox.open({ title: 'Delete the deck' }); }")
        entries = page.evaluate("() => history.length")
        page.evaluate("() => { window.MtgBox.confirm({ title: 'Really delete it?' }); }")
        quiet(page)
        assert page.locator(".mtgbox-scrim").count() == 1
        assert page.locator(".mtgbox-scrim .mtgbox h2").all_inner_texts() == ["Really delete it?"]
        assert page.evaluate("() => history.length") == entries
        page.go_back()
        _gone(page)
        assert page.url == f"{kit.base}/box-kit" and errors == []
        browser.close()


def test_the_box_fades_in_from_its_drawn_state(kit: BoxServer) -> None:  # noqa: F811

    exe = _exe()
    with borrowed() as p:
        browser, page, errors = _ctx(p, kit, kit.sign_in(), 1280, exe=exe)
        open_page(page, f"{kit.base}/box-kit", idle=False)
        page.evaluate(
            "() => { window.__moved = []; document.addEventListener('transitionrun',"
            " (e) => window.__moved.push(String(e.target.className)), true);"
            " window.MtgBox.open({ title: 'Rename' }); }"
        )
        _box(page)
        settled(page)
        assert any("mtgbox-scrim" in c for c in page.evaluate("() => window.__moved"))
        assert errors == []
        browser.close()


def test_a_box_the_address_opened_takes_no_history_entry_and_a_pressed_one_does(
    kit: BoxServer,  # noqa: F811
) -> None:

    exe = _exe()
    layer = "() => !!(history.state && history.state.mtglayer)"
    with borrowed() as p:
        browser, page, errors = _ctx(p, kit, kit.sign_in(), 390, exe=exe)
        open_page(page, f"{kit.base}/box-kit/open", idle=False)
        _box(page)
        assert page.evaluate(layer) is False
        open_page(page, f"{kit.base}/box-kit", idle=False)
        page.locator("[data-box-open='export']").click()
        _box(page)
        assert page.evaluate(layer) is True and errors == []
        browser.close()


def test_a_box_that_asks_for_it_starts_on_the_safe_button_not_in_its_field(
    kit: BoxServer,  # noqa: F811
) -> None:

    exe = _exe()
    ask = (
        "(focus) => { const field = document.createElement('input');"
        " window.MtgBox.confirm({ title: 'Delete?', body: field, ok: 'Delete', cancel: 'Keep it', focus }); }"
    )
    focused = "() => document.activeElement.tagName + ' ' + document.activeElement.textContent"
    with borrowed() as p:
        browser, page, errors = _ctx(p, kit, kit.sign_in(), 1280, exe=exe)
        open_page(page, f"{kit.base}/box-kit", idle=False)
        page.evaluate(ask, None)
        assert page.evaluate(focused) == "INPUT "
        page.evaluate(ask, "cancel")
        assert page.evaluate(focused) == "BUTTON Keep it"
        assert errors == []
        browser.close()


def test_escape_from_outside_never_closes_a_box_locked_for_a_running_job(
    kit: BoxServer,  # noqa: F811
) -> None:

    exe = _exe()
    with borrowed() as p:
        browser, page, errors = _ctx(p, kit, kit.sign_in(), 1280, exe=exe)
        open_page(page, f"{kit.base}/box-kit", idle=False)
        page.evaluate(
            "() => { window.__box = window.MtgBox.open({ title: 'Importing' }); window.__box.lock(true);"
            " document.activeElement.blur(); }"
        )
        page.keyboard.press("Escape")
        assert page.evaluate("() => window.MtgBox.isOpen()") is True
        page.evaluate("() => window.__box.lock(false)")
        page.keyboard.press("Escape")
        _gone(page)
        assert errors == []
        browser.close()


def test_a_drop_down_gives_back_its_history_entry_before_the_box_it_opens_takes_one(
    kit: BoxServer,  # noqa: F811
) -> None:

    exe = _exe()
    calls = (
        "window.__history = []; ['pushState', 'back'].forEach((n) => { const real = history[n];"
        " history[n] = function () { window.__history.push(n); return real.apply(this, arguments); }; });"
    )
    with borrowed() as p:
        browser, page, errors = _ctx(p, kit, kit.sign_in(), 390, exe=exe)
        page.add_init_script(calls)
        open_page(page, f"{kit.base}/box-kit", idle=False)
        page.evaluate(
            "() => document.querySelector('main').insertAdjacentHTML('afterbegin',"
            " \"<details class='dd' id='kept'><summary>More</summary><div class='menu'>"
            "<button type='button' data-box-open='export'>Export</button></div></details>\")"
        )
        page.locator("#kept summary").click()
        page.wait_for_function("() => window.__history.length === 1")
        page.locator("#kept button").click()
        _box(page)
        quiet(page)
        assert page.evaluate("() => window.__history") == ["pushState", "back", "pushState"]
        assert page.locator("#kept[open]").count() == 0 and errors == []
        browser.close()
