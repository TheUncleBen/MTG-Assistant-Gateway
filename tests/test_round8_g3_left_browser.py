from __future__ import annotations

import pytest

from .round8_g3_measure import faults, page_at, printings_of, served

pytest.importorskip("playwright")


@pytest.fixture(scope="module")
def site(tmp_path_factory):
    with served(tmp_path_factory.mktemp("answers")) as s:
        yield s


COVERED = """
const on = [];
for (const h of all(".deckview .stackhead")) {
  const k = one(".kebab", h), a = box(k), w = document.createTreeWalker(h, NodeFilter.SHOW_TEXT);
  ask(a.b - a.t >= 44 && a.r - a.l >= 43.5, "room to press", a.r - a.l, a.b - a.t);
  for (let t = w.nextNode(); t; t = w.nextNode()) {
    if (!t.data.trim() || k.contains(t)) continue;
    const r = document.createRange();
    r.selectNodeContents(t);
    for (const q of r.getClientRects())
      if (q.right > a.l + 1 && q.left < a.r - 1 && q.bottom > a.t + 1 && q.top < a.b - 1)
        on.push(t.data.trim());
  }
  const list = box(h.nextElementSibling);
  ask(a.b <= list.t + 1, "dots over the cards", a.b, list.t);
}
ask(!on.length, "the dots cover letters of: " + on.join(", "));
"""


@pytest.mark.parametrize("deck", [42, 50])
def test_the_dots_of_a_category_cover_no_letters(site, deck: int) -> None:
    sizes = [(360, 200), (884, 200), (1280, 200), (360, 100), (1280, 100)]
    assert faults(site, f"/decks/{deck}?view=stacks", sizes, COVERED) == []


def test_enter_in_the_name_of_a_copy_clones_the_deck(site) -> None:
    with page_at(site, "/decks/42", 1280, 100) as page:
        page.route("**/decks/42/clone", lambda route: route.fulfill(status=204, body=""))
        page.evaluate("window.MtgBox.openElement('clone')")
        page.locator("#clone-name").fill("Second copy")
        with page.expect_request("**/decks/42/clone", timeout=5000) as sent:
            page.locator("#clone-name").press("Enter")
        assert sent.value.method == "POST" and "Second+copy" in (sent.value.post_data or "")


def test_at_large_text_every_cost_stands_under_its_name(site) -> None:
    js = """
    const t = all(".deckview .c > .ph > .t").filter((x) => one(".mana .pip", x));
    const beside = t.filter((x) => box(one(".mana", x)).t < box(one(".nm", x)).b - 4);
    ask(t.length > 20 && !beside.length, "costs beside a name", beside.length, t.length);
    """
    for view in ("grid", "scroll"):
        assert faults(site, f"/decks/42?view={view}", [(360, 200), (720, 200), (1280, 200)], js) == []


def test_printings_on_a_wide_screen_keep_their_height_while_one_picks_and_filters(site) -> None:
    js = """
    const b = one(".ppbox"), search = one("input[type=search]", b), seen = new Set([b.offsetHeight]);
    for (const t of all(".pptile", b)) { t.click(); await drawn(); seen.add(b.offsetHeight); }
    for (const q of ["zzzz", ""]) {
      search.value = q; search.dispatchEvent(new Event("input", { bubbles: true }));
      for (let i = 0; i < 300 && !!q === !!all(".pptile", b).length; i++) await drawn();
      await drawn();
      seen.add(b.offsetHeight);
    }
    ask(seen.size === 1, "heights of the box", ...seen);
    """
    for size in ((1920, 100), (1280, 100)):
        before = printings_of("Sol Ring")
        assert faults(site, "/decks/42?view=table", [size], js, before=before, height=1080) == []
