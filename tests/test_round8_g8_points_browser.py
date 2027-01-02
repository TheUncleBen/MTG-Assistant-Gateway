from __future__ import annotations

import pytest

from mtg_gateway import guide

from .test_look_points_browser import site as site
from .test_look_points_browser import visit as visit
from .test_round8_g8_browser import screen as screen
from .waits import redrawn, settled

LINES = """() => [...document.querySelectorAll('.copyline')].filter(l => l.getClientRects().length).map(l => {
  const v = l.querySelector('.copyval').getBoundingClientRect(), b = l.querySelector('.btn');
  if (!b) return null; const r = b.getBoundingClientRect();
  return {beside: r.left >= v.right, tops: r.top - v.top, heights: r.height - v.height,
    gap: r.top - v.bottom};
}).filter(Boolean)"""


@pytest.mark.parametrize("client", ["chatgpt", "codex", "skill"])
@pytest.mark.parametrize("key", ["phone", "app", "fold-600", "laptop"])
def test_a_copy_button_is_as_tall_as_the_box_beside_it(screen, client: str, key: str) -> None:
    lines = screen(f"/install?for={client}", key).evaluate(LINES)
    assert lines or client == "skill"
    for line in lines:
        if line["beside"]:
            assert abs(line["tops"]) < 1 and abs(line["heights"]) < 1, line
        else:
            assert 7 <= line["gap"] <= 9, line


@pytest.mark.parametrize(("key", "text"), [("phone", 1), ("phone", 2), ("laptop", 1)])
def test_copy_stands_above_a_long_text(screen, key: str, text: float) -> None:
    page = screen("/install?for=skill", key, text)
    button = page.locator("[data-copy=gpt-text]").bounding_box()
    box = page.locator("#gpt-text").bounding_box()
    assert button["y"] + button["height"] <= box["y"] <= button["y"] + button["height"] + 12
    assert button["x"] + button["width"] <= box["x"] + box["width"] + 1


@pytest.mark.parametrize(
    ("key", "text", "full"), [("phone", 1, True), ("fold-600", 1, False), ("laptop", 1, False)]
)
def test_the_lone_download_in_a_step_is_full_width_on_a_phone_only(
    screen, key: str, text: float, full: bool
) -> None:
    got = screen("/install?for=skill", key, text).evaluate(
        """() => { const b = document.querySelector('.setup .actions > .btn'), r = b.getBoundingClientRect(),
        p = b.parentNode.getBoundingClientRect(); return [r.left - p.left, r.width / p.width]; }"""
    )
    assert abs(got[0]) < 1 and (got[1] > 0.99) == full and (full or got[1] < 0.7), got


@pytest.mark.parametrize("key", ["tablet", "between", "fold-open", "fold-600", "laptop", "phone"])
def test_the_left_column_of_the_contents_is_never_the_shorter_one(screen, key: str) -> None:
    got = screen("/guide", key).evaluate(
        """() => [...document.querySelectorAll('.gtoc')].map(u => { const n = {};
        for (const l of u.children) { const x = Math.round(l.getBoundingClientRect().left);
          n[x] = (n[x] || 0) + 1; } 
          return Object.keys(n).map(Number).sort((a, b) => a - b).map(x => n[x]); })"""
    )
    for columns in got:
        assert len(columns) == 1 or 0 <= columns[0] - columns[1] <= 1, got


@pytest.mark.parametrize("key", ["tablet", "fold-884"])
def test_the_two_end_buttons_share_a_row_where_their_words_fit(screen, key: str) -> None:
    page = screen("/guide/tut-connect", key, 2)
    one, two = (page.locator(".gturn .btn").nth(i).bounding_box() for i in (0, 1))
    assert one["y"] == two["y"] and two["x"] > one["x"] + one["width"]


@pytest.mark.parametrize("topic", [sid for *_rest, topics in guide.PARTS for sid, _ic, _label in topics])
@pytest.mark.parametrize("key", ["phone", "fold-cover", "app"])
def test_large_text_keeps_the_contents_beside_the_search_name(screen, key: str, topic: str) -> None:
    page = screen(f"/guide/{topic}", key, 2)
    button = page.locator("details.gnav > summary")
    name, field = (page.locator(s).bounding_box() for s in (".gsearch label", ".gsearch .ui-search"))
    at = button.bounding_box()
    assert at["y"] >= name["y"] - 1 and at["y"] + at["height"] <= field["y"] + 1
    assert at["width"] >= 44 and at["height"] >= 44
    assert button.inner_text().strip() == "Contents"
    first = page.evaluate(
        "() => [document.querySelector('.gmain .ui-head + *').getBoundingClientRect().top,"
        " document.querySelector('.tabbar').getBoundingClientRect().top]"
    )
    assert first[0] + 38 <= first[1], first
    button.click()
    redrawn(page)
    assert page.locator(".gnav nav").is_visible()


@pytest.mark.parametrize(("width", "text"), [(360, 2), (912, 2), (412, 1)])
def test_the_example_to_type_stays_in_one_piece(visit, width: int, text: float) -> None:
    page = visit("/guide/how-add-cards", width, text, touch=True)
    rows = page.evaluate(
        """() => { const c = [...document.querySelectorAll('.gmain code')]
          .find(e => e.textContent === '3 sol ring');
        const g = document.createRange(); g.selectNodeContents(c); return g.getClientRects().length; }"""
    )
    assert rows == 1


def _scroll(page, y: int) -> bool:
    page.evaluate("y => window.scrollTo(0, y)", y)
    redrawn(page)
    settled(page)
    return page.locator(".gtop").is_visible()


def test_back_to_top_waits_for_a_scroll_up_on_a_phone(screen) -> None:
    page = screen("/guide/exp-approvals", "phone", 2)
    assert not _scroll(page, 1500)
    assert not _scroll(page, 1490)
    assert _scroll(page, 1400)
    assert _scroll(page, 1410)
    assert not _scroll(page, 1600)
    assert not _scroll(page, 100)
    page.evaluate("() => window.scrollTo(0, 1e6)")
    assert not page.locator(".gtop").is_visible()


def test_back_to_top_shows_on_the_way_down_on_a_wide_page(screen) -> None:
    page = screen("/guide", "tablet", 2)
    assert _scroll(page, 2500)


@pytest.mark.parametrize("key", ["phone", "laptop"])
@pytest.mark.parametrize("path", ["/guide", "/guide/how-approve", "/guide/search"])
def test_found_topics_start_level_with_the_search_field(screen, key: str, path: str) -> None:
    page = screen(path, key)
    page.locator("#guide-q").fill("snapshot")
    page.locator("#guide-results a").first.wait_for(state="visible")
    got = page.evaluate(
        """() => ['.gsearch .ui-search', '#guide-results li a'].map(
        s => { const r = document.querySelector(s).getBoundingClientRect(); return [r.left, r.right]; })"""
    )
    assert abs(got[0][0] - got[1][0]) <= 1 and abs(got[0][1] - got[1][1]) <= 1, got
