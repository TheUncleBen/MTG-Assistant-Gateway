from __future__ import annotations

import pytest

from .test_fixall_g1_boxes_browser import FORMATS
from .test_fixall_g1_points_boxes_browser import SAVE, _box
from .test_popup_layout_browser import _scale, go, pages  # noqa: F401
from .waits import open_page, quiet, redrawn, still

IN_BOX = """(q) => { const box = document.querySelector('.mtgbox-scrim .mtgbox');
  const s = box.classList.contains('flow') ? box : box.querySelector('.body');
  const f = box.querySelector(q).getBoundingClientRect(), b = s.getBoundingClientRect();
  return [f.top - b.top, b.bottom - f.bottom]; }"""


@pytest.mark.parametrize(
    "size,mode",
    [
        ((1280, 800), "browser"),
        ((412, 800), "text"),
        ((360, 800), None),
        ((740, 360), None),
        ((320, 700), "text"),
    ],
)
def test_a_list_opened_by_hand_shows_every_row_whole(go, size: tuple[int, int], mode: str | None) -> None:  # noqa: F811
    page = go("/decks", *size)
    _scale(page, mode)
    page.evaluate("() => { MtgBox.openElement(document.getElementById('newpkg')); }")
    quiet(page)
    redrawn(page)
    page.locator(".mtgbox-scrim .pickm > summary").click()
    redrawn(page)
    quiet(page)
    redrawn(page)
    got = page.evaluate(FORMATS)
    assert got["all"] <= got["high"] + 1, got


@pytest.mark.parametrize("width,mode", [(412, None), (720, "text"), (1280, None), (1280, "browser")])
def test_the_full_stop_stands_right_after_an_address(go, width: int, mode: str | None) -> None:  # noqa: F811
    page = go("/install", width)
    _scale(page, mode)
    still(page)
    redrawn(page)
    gap = page.evaluate(
        """() => { const a = document.querySelector('a.mdaddr'), r = document.createRange(), all = [];
          const words = document.createTreeWalker(a.querySelector('code'), 4);
          for (let n; (n = words.nextNode());) { r.selectNodeContents(n); all.push(...r.getClientRects()); }
          const last = all.filter((q) => q.width > 1).pop();
          const s = a.querySelector('.stop').getBoundingClientRect();
          return s.top > last.bottom ? 99 : s.left - last.right; }"""
    )
    assert gap <= 4


def test_the_field_in_use_stays_in_view_while_the_words_of_a_box_grow(go) -> None:  # noqa: F811
    page = go("/decks", 412, 640)
    _scale(page, "text")
    page.evaluate(
        """() => { const d = document.createElement('div'), p = document.createElement('p');
          p.textContent = 'This deck goes for good. '.repeat(8);
          const f = document.createElement('input'); f.type = 'text'; d.append(p, f);
          MtgBox.open({title: 'Delete the deck?', body: d, actions: [MtgBox.button('Delete', 'danger')]});
          f.focus(); setTimeout(() => { p.textContent += 'Its history goes too. '.repeat(3); }, 60); }"""
    )
    page.wait_for_function("() => document.querySelector('.mtgbox-scrim p').textContent.includes('history')")
    redrawn(page)
    quiet(page)
    redrawn(page)
    top, low = page.evaluate(IN_BOX, "input")
    assert min(top, low) >= 0, (top, low)


def test_a_box_with_a_long_name_keeps_its_buttons_in_view(go) -> None:  # noqa: F811
    page = go("/decks", 412, 800)
    _scale(page, "text")
    got = _box(page, "Clone Commander deck of the long winter nights with friends and family?", 12, SAVE)
    assert not got["flow"], got
    assert max(a["b"] for a in got["acts"]) <= 800, got


@pytest.mark.parametrize(
    "width,mode", [(320, None), (412, "text"), (720, None), (1280, None), (1280, "text")]
)
@pytest.mark.parametrize("words", [["Cancel", "Create deck"], ["Keep it", "Delete this custom card"]])
def test_the_buttons_of_a_box_have_one_width(go, width: int, mode: str | None, words: list[str]) -> None:  # noqa: F811
    page = go("/decks", width)
    _scale(page, mode)
    acts = _box(page, "Go on?", 1, [[words[0], "btn"], [words[1], "primary"]])["acts"]
    main = page.locator(".mtgbox-scrim .acts > *").evaluate_all(
        "(all) => all.findIndex((b) => b.classList.contains('primary'))"
    )
    no, yes = acts[1 - main], acts[main]
    assert no["w"] == pytest.approx(yes["w"], abs=1), (no, yes)
    if width >= 720 and mode is None:
        beside = yes["l"] >= no["r"] and no["w"] < 260
        assert beside or yes["b"] <= no["t"] and yes["l"] == pytest.approx(no["l"], abs=1), (no, yes)


def test_the_buttons_of_a_small_page_have_one_width(go) -> None:  # noqa: F811
    page = go("/reports", 1280)
    open_page(page, page.url.replace("/reports", "/no-such-page"))
    wide = page.evaluate(
        "() => [...document.querySelectorAll('.sio-p > .ui-actions > .btn')].map((b) => b.offsetWidth)"
    )
    assert len(wide) == 2 and abs(wide[0] - wide[1]) <= 1, wide


NOT_SAVED = "Removal not saved. Archidekt did not answer. "
SAY = """([text, words]) => { const b = words.map((w) => { const x = document.createElement('button');
    x.type = 'button'; x.className = 'btn'; x.textContent = w; return x; });
  window.MtgMenu.toast(text, {error: true, actions: b}); }"""
LOW = """() => { const t = document.querySelector('.cards-toast'), T = t.getBoundingClientRect();
  const over = [...t.querySelectorAll('.btn')].map((b) => b.getBoundingClientRect());
  return {flow: t.classList.contains('flow'), top: T.top, low: innerHeight - T.bottom,
    over: over.map((b) => Math.max(b.bottom - T.bottom, T.top - b.top))}; }"""


@pytest.mark.parametrize("size", [(720, 480), (740, 360), (884, 412), (1280, 500)])
@pytest.mark.parametrize("times", [1, 4])
def test_both_buttons_of_a_message_are_in_view_in_a_low_window(go, size: tuple[int, int], times: int) -> None:  # noqa: F811
    page = go("/cards?q=a", *size)
    _scale(page, "browser")
    page.evaluate(SAY, [NOT_SAVED * times, ["Try again", "Open the watchlist"]])
    redrawn(page)
    quiet(page)
    redrawn(page)
    got = page.evaluate(LOW)
    assert not got["flow"] and max(got["over"]) <= 0 and got["top"] >= 0, got


def test_a_message_over_an_open_keyboard_stays_on_the_screen(go) -> None:  # noqa: F811
    page = go("/cards?q=a", 360, 320)
    _scale(page, "browser")
    page.evaluate(SAY, ["Removal not saved. Archidekt did not answer. " * 4, ["Try again"]])
    redrawn(page)
    quiet(page)
    redrawn(page)
    assert page.evaluate(LOW)["top"] >= 0


@pytest.mark.parametrize("tag", ["p", "span", "div"])
def test_the_reason_beside_the_buttons_of_a_box_stands_above_them(go, tag: str) -> None:  # noqa: F811
    page = go("/decks", 412)
    _box(page, "Request deck help", 2, SAVE)
    page.evaluate(
        """(tag) => { const a = document.querySelector('.mtgbox-scrim .acts');
          const w = document.createElement(tag);
          w.id = 'why'; w.textContent = 'No deck tags'; a.prepend(w); }""",
        tag,
    )
    redrawn(page)
    low, first = page.evaluate(
        """() => [document.getElementById('why').getBoundingClientRect().bottom,
          Math.min(...[...document.querySelectorAll('.mtgbox-scrim .acts button')].map((b) =>
            b.getBoundingClientRect().top))]"""
    )
    assert low <= first


FORM = """() => { const f = document.createElement('form'); f.method = 'get'; f.action = '/reports';
  f.innerHTML = '<textarea name=words></textarea><button>Send</button>';
  document.querySelector('main').append(f);
  window.MtgDraft.keep(f, 'probe'); const t = f.querySelector('textarea'); t.value = 'My long comment';
  t.dispatchEvent(new Event('input', {bubbles: true})); }"""
LEFT = (
    "() => Object.keys(localStorage).filter((k) => k.startsWith('mtg_draft:') && k.endsWith(':probe')).length"
)


def test_words_that_were_sent_do_not_come_back(go) -> None:  # noqa: F811
    page = go("/account", 1280)
    page.evaluate(FORM)
    assert page.evaluate(LEFT) == 1
    with page.expect_navigation():
        page.get_by_role("button", name="Send", exact=True).last.click()
    open_page(page, page.url.split("/reports")[0] + "/account")
    assert page.evaluate(LEFT) == 0


def test_words_sent_after_the_sign_in_ended_are_kept(go) -> None:  # noqa: F811
    page = go("/account", 1280)
    page.evaluate(FORM)
    page.evaluate(
        """() => { const k = Object.keys(localStorage).find((x) => x.endsWith(':probe'));
          const d = JSON.parse(localStorage[k]); d.sent = Date.now(); d.by = 7;
          localStorage[k] = JSON.stringify(d);
          sessionStorage.setItem('mtg_draft_sent', JSON.stringify({key: k, by: 7})); }"""
    )
    open_page(page, page.url)
    assert page.evaluate(LEFT) == 1


def test_a_copy_holds_no_hidden_words_and_whole_addresses(go) -> None:  # noqa: F811
    page = go("/reports", 1280)
    got = page.evaluate(
        """() => { const p = document.createElement('p'); document.querySelector('main').append(p);
          p.innerHTML = 'Will\\u2011o <span style="display:none">short</span>'
            + '<a href="/decks/42">the deck</a>';
          getSelection().selectAllChildren(p); const d = new DataTransfer();
          p.dispatchEvent(new ClipboardEvent('copy', {clipboardData: d, bubbles: true, cancelable: true}));
          return [d.getData('text/plain'), d.getData('text/html'), p.innerHTML]; }"""
    )
    assert got[0].startswith("Will-o") and "short" not in got[1] and "uncopied" not in "".join(got), got
    assert "://" in got[1] and "/decks/42" in got[1], got


@pytest.mark.parametrize("path", ["/", "/decks/42"])
def test_no_button_of_a_tile_leaves_its_room(go, path: str) -> None:  # noqa: F811
    page = go(path, 320)
    _scale(page, "browser")
    still(page)
    redrawn(page)
    out = page.evaluate(
        """() => [...document.querySelectorAll('.wdg .go > *, .ui-need .go .btn')]
          .filter((b) => b.offsetWidth)
          .map((b) => {
          const w = b.closest('.wdg, .ui-need'), s = getComputedStyle(w);
          return [b.textContent.trim(), b.getBoundingClientRect().right - (w.getBoundingClientRect().right
            - parseFloat(s.paddingRight))]; }).filter((x) => x[1] > 2)"""
    )
    assert out == []


@pytest.mark.parametrize("group", ["more", "acts"])
def test_the_ring_of_a_viewer_button_is_drawn_inside_it(go, group: str) -> None:  # noqa: F811
    page = go("/reports", 884)
    page.evaluate(
        """(k) => { const d = document.createElement('div'); d.className = 'cardview'; d.id = 'probe';
          d.style.cssText = 'display:block;position:static';
          d.innerHTML = `<div class="${k}"><button type="button">Add</button>
          <button type="button" class="next">Next</button></div>`; document.querySelector('main').prepend(d);
          d.querySelector('button').focus(); }""",
        group,
    )
    page.keyboard.press("Tab")
    held = page.evaluate(
        "() => { const e = document.activeElement;"
        " return [e.className, parseFloat(getComputedStyle(e).outlineOffset)]; }"
    )
    assert held == ["next", -3]


def test_a_field_picked_while_a_box_fades_keeps_the_focus(go) -> None:  # noqa: F811
    page = go("/cards?q=a", 1280)
    page.emulate_media(reduced_motion="no-preference")
    held = page.evaluate(
        """async () => { const o = document.querySelector('main button'), f = document.createElement('input');
          document.querySelector('main').prepend(f); o.focus();
          const b = MtgBox.open({title: 'Go on?', body: document.createElement('p'),
            actions: [MtgBox.button('OK', 'primary')]});
          await new Promise((r) => setTimeout(r, 350)); b.close(); f.focus();
          await new Promise((r) => setTimeout(r, 500)); return document.activeElement === f; }"""
    )
    assert held


@pytest.mark.parametrize("width", [412, 900, 1280])
def test_the_main_one_of_three_buttons_never_stands_below_the_others(go, width: int) -> None:  # noqa: F811
    page = go("/decks", width)
    acts = [["Remove from the binder", "btn"], ["Cancel", "btn"], ["Save", "primary"]]
    got = _box(page, "Details", 2, acts)["acts"]
    main = page.locator(".mtgbox-scrim .acts > *").evaluate_all(
        "(all) => all.findIndex((b) => b.classList.contains('primary'))"
    )
    got.append(got.pop(main))
    assert got[0]["w"] == pytest.approx(got[1]["w"], abs=1) or width < 600, got
    assert got[2]["w"] == pytest.approx(got[1]["r"] - got[0]["l"], abs=1) or width < 600, got
    assert got[2]["b"] <= min(a["b"] for a in got) + 1, got


def test_the_room_between_two_groups_of_buttons_stays(go) -> None:  # noqa: F811
    page = go("/decks", 1280)
    _box(page, "Your help request", 2, [["Take it off", "btn"], ["Close", "btn"], ["Save", "primary"]])
    page.evaluate(
        """() => { const s = document.createElement('span'); s.className = 'dx-gap';
          s.style.flex = '1 1 auto';
          document.querySelector('.mtgbox-scrim .acts button').after(s); }"""
    )
    redrawn(page)
    first, last, row = page.evaluate(
        """() => { const a = document.querySelector('.mtgbox-scrim .acts'), b = a.querySelectorAll('button');
          const at = (e) => { const r = e.getBoundingClientRect(); return [r.left, r.right, r.top]; };
          return [at(b[0]), at(b[2]), at(a)]; }"""
    )
    assert first[2] != last[2] or abs(last[1] - row[1]) <= 2, (first, last, row)


def test_a_box_that_was_scrolled_is_never_pulled_back(go) -> None:  # noqa: F811
    page = go("/decks", 412, 640)
    _scale(page, "text")
    page.evaluate(
        """() => { const d = document.createElement('div'), p = document.createElement('p');
          p.id = 'said'; p.textContent = 'This deck goes for good. '.repeat(20);
          const f = document.createElement('input'); f.type = 'text'; d.append(p, f);
          MtgBox.open({title: 'Delete the deck?', body: d,
            actions: [MtgBox.button('Delete', 'danger')]}); }"""
    )
    redrawn(page)
    quiet(page)
    page.evaluate(
        "() => { const b = document.querySelector('.mtgbox-scrim .mtgbox');"
        " (b.classList.contains('flow') ? b : b.querySelector('.body')).scrollTop = 0; }"
    )
    redrawn(page)
    page.evaluate("() => { document.getElementById('said').append(' Its history goes too.'); }")
    redrawn(page)
    quiet(page)
    at = page.evaluate(
        "() => { const b = document.querySelector('.mtgbox-scrim .mtgbox');"
        " return (b.classList.contains('flow') ? b : b.querySelector('.body')).scrollTop; }"
    )
    assert at == 0


def test_the_field_in_use_stays_in_view_when_only_a_look_changes(go) -> None:  # noqa: F811
    page = go("/decks", 360, 640)
    _scale(page, "browser")
    page.evaluate(
        """() => { const d = document.createElement('div'), p = document.createElement('p');
          p.id = 'said'; p.textContent = 'Where the cards go'; const f = document.createElement('input');
          const q = document.createElement('p'); q.textContent = 'More. '.repeat(60);
          f.type = 'text'; d.append(p, f, q); p.style.height = '60px';
          MtgBox.open({title: 'Add cards', body: d,
            actions: [MtgBox.button('Add', 'primary')]}); f.focus(); }"""
    )
    redrawn(page)
    page.evaluate("() => { document.getElementById('said').style.height = '230px'; }")
    redrawn(page)
    quiet(page)
    redrawn(page)
    top, low = page.evaluate(IN_BOX, "input")
    assert min(top, low) >= 0, (top, low)


@pytest.mark.parametrize("size", [(720, 480), (740, 360)])
def test_a_message_in_a_low_window_keeps_off_the_side(go, size: tuple[int, int]) -> None:  # noqa: F811
    page = go("/cards?q=a", *size)
    _scale(page, "browser")
    page.evaluate(SAY, [NOT_SAVED, ["Try again"]])
    redrawn(page)
    quiet(page)
    left = page.locator(".cards-toast").evaluate("(e) => e.getBoundingClientRect().left")
    rail = page.evaluate(
        """() => { const r = document.querySelector('.tabbar').getBoundingClientRect();
          return r.height > innerHeight / 2 && r.left <= 0 ? r.right : 0; }"""
    )
    assert left >= rail + 8


@pytest.mark.parametrize("size", [(360, 320), (412, 300)])
def test_the_button_of_a_message_over_a_keyboard_is_in_view(go, size: tuple[int, int]) -> None:  # noqa: F811
    page = go("/cards?q=a", *size)
    _scale(page, "browser")
    page.evaluate(SAY, [NOT_SAVED * 2, ["Try again"]])
    redrawn(page)
    quiet(page)
    got = page.evaluate(LOW)
    assert max(got["over"]) <= 0 and got["top"] >= 0, got


def test_a_page_that_offers_the_draft_keeps_it(go) -> None:  # noqa: F811
    page = go("/account", 1280)
    page.evaluate(FORM)
    page.evaluate(
        """() => { const k = Object.keys(localStorage).find((x) => x.endsWith(':probe'));
          sessionStorage.setItem('mtg_draft_sent', JSON.stringify({key: k, by: 1})); }"""
    )
    page.route(
        "**/account",
        lambda r: (
            lambda a: r.fulfill(
                response=a, body=a.text().replace("</main>", "<a href='/x?draft=1'>L</a></main>")
            )
        )(r.fetch()),
    )
    open_page(page, page.url)
    assert page.evaluate(LEFT) == 1
    assert page.evaluate("() => sessionStorage.getItem('mtg_draft_sent') !== null")


def test_a_button_of_a_box_never_takes_a_row_only_because_it_wrapped_once(go) -> None:  # noqa: F811
    page = go("/decks", 1280)
    _box(page, "Add a package", 2, [["Cancel", "btn"], ["Review the cards", "primary btn"]])
    page.evaluate(
        """() => { const b = [...document.querySelectorAll('.mtgbox-scrim .acts button')].pop();
          b.style.whiteSpace = 'normal'; b.style.width = '60px'; b.style.flex = 'none';
          dispatchEvent(new Event('resize')); }"""
    )
    redrawn(page)
    quiet(page)
    assert page.locator(".mtgbox-scrim .acts .btn-row").count() == 0
