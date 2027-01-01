from __future__ import annotations

import asyncio
import re
import time
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import pytest

from mtg_gateway import settings_page, ui
from mtg_gateway.batch import _line
from mtg_gateway.config import MANAGED_SETTINGS
from mtg_gateway.setup_hub import SECTIONS
from mtg_gateway.waiting_strip import change_summary, change_words, count_stays, row_html

from . import ui_matrix as M
from .test_cardsearch_browser import CATALOG, _chromium
from .test_editor_browser import _link
from .test_suggest_browser import Server
from .test_text_zoom_browser import BROWSER_200, ROOT_200
from .waits import open_page, redrawn, settled

pytest.importorskip("playwright")

LOCKED = "watchlists_enabled"
OLD_DIFF = "+1 Opt\n-1 Card 57"


def test_a_change_of_count_is_told_in_words_and_other_lines_stay() -> None:
    assert change_words("+1 Sol Ring") == "Add 1 Sol Ring"
    assert change_words("-12 Card 57 (maybeboard/sideboard)") == "Remove 12 Card 57 (maybeboard/sideboard)"
    assert change_words("−1 Opt") == "Remove 1 Opt"
    for same in ("Add 1 Sol Ring", "Opt: category Draw -> +1 Counters", "1 -> 2 Opt", "+2 Mace"[1:]):
        assert change_words(same) == same
    lines = "\n".join(f"+{i} Card {i}" for i in range(1, 7))
    assert change_summary(lines) == "Add 1 Card 1, Add 2 Card 2, Add 3 Card 3, Add 4 Card 4 (+2 more)"
    assert count_stays("Add 1 Opt, Remove 2 Ponder") == "Add\u00a01\u00a0Opt, Remove\u00a02\u00a0Ponder"


def test_the_words_of_a_group_apply_name_changes_the_same_way() -> None:
    class Svc:
        def _creator_label(self, _client: Any) -> str:
            return "browser"

    row = {"id": "p1", "deck_id": "42", "diff_text": OLD_DIFF, "rows": []}
    assert _line(Svc(), "u", row)["summary"] == "Add 1 Opt, Remove 1 Card 57"


def test_labels_of_a_waiting_change_are_the_shared_ones() -> None:
    line = {
        "proposal_id": "p1",
        "summary": "Add 1 Opt",
        "status": "waiting",
        "created_at": 0,
        "expires_at": 7200 + 60,
        "version": 2,
    }
    row = row_html({**line, "created_by": "app: Claude (x)"}, now=0)
    assert ui.label("Expires in 2 h", "orange", "hourglass") in row
    assert ui.label("Version 2", "plain", "refresh") in row
    assert "class='st" not in row and " data-app>" in row
    assert "data-app" not in row_html({**line, "created_by": "browser"}, now=0)


def test_a_default_that_waits_for_a_restart_is_not_called_saved() -> None:
    class Running:
        update_check = False

    spec = MANAGED_SETTINGS["update_check"]

    def said(source: str, value: bool) -> str:
        data = {"source": source, "value": value}
        return settings_page._source(data, spec, Running(), lambda _x: "alice", lambda _x: "today")

    assert said("default", True) == "Default: On. The gateway uses Off until it restarts."
    assert said("default", False) == "Default."
    assert "Saved as On; the gateway uses Off until it restarts." in said("dashboard", True)


@pytest.fixture(scope="module")
def browser() -> Iterator[Any]:
    from playwright.sync_api import sync_playwright

    exe = _chromium()
    with sync_playwright() as p:
        b = p.chromium.launch(executable_path=exe, args=["--no-sandbox"])
        yield b
        b.close()


@pytest.fixture(scope="module")
def site(tmp_path_factory: pytest.TempPathFactory) -> Iterator[tuple[Server, str]]:
    server = Server(
        tmp_path_factory.mktemp("boxes"),
        admin_group="mtg-admins",
        env_set=frozenset({LOCKED}),
        writes_enabled=True,
    )
    server.sf.catalog = CATALOG
    server.app.state.gateway.scan.names.set_names(CATALOG)
    server.start()
    try:
        sid = _link(server)
        server.db.upsert_user(
            "user-1",
            email="alice@example.test",
            name="Alice",
            preferred_username="alice",
            groups=["mtg-admins"],
        )
        decks = server.app.state.gateway.decks

        async def propose() -> None:
            from mtg_gateway.decks import BROWSER_CLIENT, current_client

            await decks.propose("user-1", "42", [{"action": "add", "card_name": "Opt"}])
            current_client.set(BROWSER_CLIENT)
            await decks.propose("user-1", "42", [{"action": "add", "card_name": "Arcane Signet"}])

        with ThreadPoolExecutor(1) as other:
            other.submit(asyncio.run, propose()).result()
        with server.db.tx() as c:
            c.execute(
                "UPDATE proposals SET diff_text = ?, expires_at = ? "
                "WHERE deck_id = '42' AND diff_text LIKE '%Opt%'",
                (OLD_DIFF, int(time.time()) + 5 * 3600),
            )
        yield server, sid
    finally:
        server.stop()


@pytest.fixture
def visit(browser: Any, site: tuple[Any, str]) -> Iterator[Any]:
    made: list[Any] = []
    s, sid = site

    def go(path: str, display: str = "laptop", text: int = 1, theme: str = "light") -> Any:
        shape = next(d for d in M.DISPLAYS if d.key == display)
        ctx = browser.new_context(**shape.context(), reduced_motion="reduce", service_workers="block")
        made.append(ctx)
        ctx.add_cookies(
            [
                {"name": "mtg_session", "value": sid, "url": s.base},
                {"name": "mtg_theme", "value": theme, "url": s.base},
            ]
        )
        page = ctx.new_page()
        open_page(page, s.base + path)
        if text == 2:
            page.evaluate(ROOT_200)
        settled(page)
        redrawn(page)
        return page

    yield go
    for ctx in made:
        ctx.close()


SWITCHES = """() => [...document.querySelectorAll('.set-row.sw')].filter(r => r.checkVisibility()).map(r => {
  const box = r.querySelector('.set-ctl').getBoundingClientRect(), row = r.getBoundingClientRect();
  const name = document.createRange(); name.selectNodeContents(r.querySelector('.set-label'));
  return [r.id, Math.round(row.right - box.right), box.bottom > name.getClientRects()[0].top + 1]; })"""


@pytest.mark.parametrize("display", ["phone", "fold-cover", "app", "laptop"])
@pytest.mark.parametrize("text", [1, 2])
def test_every_switch_of_the_settings_ends_at_the_right_and_never_over_its_name(
    visit: Any, display: str, text: int
) -> None:
    page = visit("/admin/settings", display, text)
    page.evaluate("document.querySelectorAll('details').forEach(d => d.open = true)")
    redrawn(page)
    rows = page.evaluate(SWITCHES)
    assert len(rows) > 5 and f"s-row-{LOCKED}" in [r[0] for r in rows]
    assert [r for r in rows if abs(r[1]) > 1 or not r[2]] == []


def test_the_note_of_a_locked_setting_has_no_brackets(visit: Any) -> None:
    page = visit("/admin/settings", "phone")
    said = page.locator(f"#s-{LOCKED} .set-lock").inner_text().replace("\u200b", "")
    assert said.startswith("Set in your stack as MTG_WATCHLISTS_ENABLED, so it can't be changed here."), said


EDGE = """() => {
  const s = document.querySelector('.inst details > summary');
  const lum = c => { const [r, g, b] = c.match(/[\\d.]+/g).slice(0, 3).map(v => { v /= 255;
    return v <= .04045 ? v / 12.92 : ((v + .055) / 1.055) ** 2.4; });
    return .2126 * r + .7152 * g + .0722 * b; };
  const on = getComputedStyle(document.body).backgroundColor;
  const width = e => parseFloat(getComputedStyle(e).borderTopWidth);
  const edged = width(s) ? s : s.parentElement;
  const [a, b] = [lum(getComputedStyle(edged).borderTopColor), lum(on)].sort((x, y) => y - x);
  return (a + .05) / (b + .05); }"""


@pytest.mark.parametrize("theme", ["light", "dark"])
@pytest.mark.parametrize("app", [k for k in SECTIONS if k != "android"])
def test_the_edge_of_steps_for_can_be_seen(visit: Any, theme: str, app: str) -> None:
    assert visit(f"/install?for={app}", theme=theme).evaluate(EDGE) >= 3


@pytest.mark.parametrize(("display", "text"), [("phone", 1), ("phone", 2), ("laptop", 1)])
def test_steps_for_opens_a_list_as_wide_as_itself_and_marks_the_chosen_app(
    visit: Any, display: str, text: int
) -> None:
    page = visit("/install?for=chatgpt", display, text)
    page.locator(".stepsfor > summary").click()
    redrawn(page)
    own, menu = page.evaluate(
        "() => ['.stepsfor > summary', '.stepsfor .menu'].map(s => { const r ="
        " document.querySelector(s).getBoundingClientRect(); return [r.left, r.right]; })"
    )
    assert abs(own[0] - menu[0]) <= 1 and abs(own[1] - menu[1]) <= 1, (own, menu)
    chosen = page.locator(".stepsfor .menu a[aria-current=true]")
    assert chosen.count() == 1 and chosen.inner_text() == SECTIONS["chatgpt"]
    page.locator(".stepsfor .menu a", has_text="Codex").click()
    page.wait_for_url("**/install?for=codex")


MIDDLE = """() => [...document.querySelectorAll('.copyline > .copyval:not(.copytext)')].map(v => {
  const r = document.createRange(); r.selectNodeContents(v);
  const t = r.getBoundingClientRect(), b = v.getBoundingClientRect();
  return Math.abs((t.top + t.bottom) - (b.top + b.bottom)) / 2; })"""


@pytest.mark.parametrize("display", ["phone", "laptop"])
@pytest.mark.parametrize("text", [1, 2])
def test_the_words_of_a_copy_box_stand_in_its_middle(visit: Any, display: str, text: int) -> None:
    off = visit("/install?for=chatgpt", display, text).evaluate(MIDDLE)
    assert off and max(off) <= 1.5, off


def test_the_whole_address_of_the_plain_text_version_is_underlined(visit: Any) -> None:
    lines = visit("/install?for=claude").evaluate(
        "() => [...document.querySelectorAll('.inst a.mdaddr, .inst a.mdaddr *')]"
        ".filter(e => e.matches('a') ? !e.matches('.ends') : e.matches('.under')"
        " || getComputedStyle(e).display === 'inline-block')"
        ".map(e => [e.tagName + '.' + e.className,"
        " getComputedStyle(e).textDecorationLine])"
    )
    assert len(lines) >= 2 and {x[1] for x in lines} == {"underline"}, lines


def test_the_setup_page_does_not_promise_that_every_change_waits(visit: Any) -> None:
    words = visit("/install?for=claude").locator("main").inner_text()
    assert "applied only after you approve" not in words
    assert "asks you before it changes a deck, unless you choose another approval mode" in words


def _box(visit: Any, display: str = "laptop") -> Any:
    page = visit("/decks/42", display)
    page.click("a.soc.prop")
    page.locator(".propbox .wrow").first.wait_for()
    return page


@pytest.mark.parametrize("display", ["phone", "laptop"])
def test_the_box_of_a_deck_names_older_changes_in_words(visit: Any, display: str) -> None:
    page = _box(visit, display)
    words = page.locator(".propbox").inner_text().replace("\u00a0", " ")
    assert "Add 1 Opt, Remove 1 Card 57" in words
    assert not re.search(r"[+−-]\d+ \S", words), words
    names = [b.inner_text().strip() for b in page.locator(".propbox .wbar button[name=action]").all()]
    assert [n.split()[0] for n in names] == ["Reject", "Apply"], names


@pytest.mark.parametrize(("own", "hint"), [(True, None), (False, "Your assistant sees this")])
def test_the_reject_box_speaks_of_an_assistant_only_for_a_change_of_an_app(
    visit: Any, own: bool, hint: str | None
) -> None:
    page = _box(visit)
    page.evaluate(
        "() => document.querySelectorAll('.propbox input[name=pick]')[0].setAttribute('data-app', '')"
    )
    page.locator(".propbox input[name=pick]").nth(1 if own else 0).check()
    page.locator(".propbox .wbar button[value=reject]").click()
    box = page.locator(".mtgbox", has=page.locator("#reject-reason"))
    box.wait_for()
    words = box.inner_text()
    assert "it would have to be proposed again" in words and "assistant" not in words
    assert page.locator("#reject-reason").get_attribute("placeholder") == hint
    page.keyboard.press("Escape")


@pytest.mark.parametrize("display", ["app", "laptop"])
def test_revoking_your_own_sign_ins_names_no_browser(visit: Any, display: str) -> None:
    page = visit("/admin/users", display)
    page.locator(".au .ui-table .tr.mem[data-you] .kebab").click()
    page.locator(".ctxmenu [role=menuitem]", has_text="Revoke tokens and sessions…").click()
    box = page.locator(".mtgbox:visible")
    box.wait_for()
    assert "You are signed out here too" in box.inner_text()
    assert "this browser" not in box.inner_text()


def test_the_style_of_the_box_has_no_label_of_its_own() -> None:
    from mtg_gateway import setup_hub, waiting_strip

    assert not re.search(r"(?m)^\.st\{", waiting_strip.LIST_CSS)
    assert ".drop" not in setup_hub.INSTALL_CSS
    assert "align-content:start" in setup_hub.INSTALL_CSS


def test_a_locked_apply_button_in_a_box_looks_locked() -> None:
    from mtg_gateway.waiting_strip import LIST_CSS

    assert ".ui-box button[data-guard][aria-disabled=true]{opacity:.5;cursor:wait}" in LIST_CSS


def test_two_line_choices_of_steps_for_stand_apart(visit: Any) -> None:
    page = visit("/install?for=chatgpt", "phone", 2)
    page.locator(".stepsfor > summary").click()
    redrawn(page)
    room = page.evaluate("""() => [...document.querySelectorAll('.stepsfor .menu a')].map(a => {
      const r = document.createRange(), b = a.getBoundingClientRect(); r.selectNodeContents(a);
      const q = [...r.getClientRects()].filter(x => x.width);
      return Math.min(q[0].top - b.top, b.bottom - q[q.length - 1].bottom); })""")
    assert len(room) > 3 and min(room) >= 5, room


def test_no_text_promises_that_every_change_waits_in_every_approval_mode() -> None:
    root = Path(__file__).parents[1]
    said = 0
    for path in [
        root / "README.md",
        *(root / "docs").glob("*.md"),
        *(root / "src" / "mtg_gateway").glob("*.py"),
    ]:
        words = re.sub(r'"\s*"|\s+', " ", path.read_text())
        assert not re.search(
            r"never changes? one without|only after you approve(?!, unless you choose)",
            re.sub(r" +", " ", words),
        ), path.name
        said += "unless you choose another approval mode" in re.sub(r" +", " ", words)
    assert said >= 3


@pytest.mark.parametrize(("display", "text"), [("phone", 1), ("phone", 2), ("fold-673", 1), ("laptop", 1)])
def test_steps_for_keeps_its_distance_from_what_follows(visit: Any, display: str, text: int) -> None:
    gap = visit("/install?for=chatgpt", display, text).evaluate("""() => {
      const s = document.querySelector('.stepsfor'); let n = s;
      while (!n.nextElementSibling) n = n.parentElement;
      return n.nextElementSibling.getBoundingClientRect().top - s.getBoundingClientRect().bottom; }""")
    assert gap >= 12, gap


@pytest.mark.parametrize(
    ("path", "title", "words"),
    [
        ("/install?for=skill", ".inst .card h2", "and ChatGPT)"),
        ("/skill", "main h2", "and ChatGPT)"),
    ],
)
def test_the_last_two_words_of_a_long_title_stay_together(
    visit: Any, path: str, title: str, words: str
) -> None:
    text = visit(path, "phone", 2).locator(title).first.text_content() or ""
    assert text.strip().endswith(words.replace(" ", "\u00a0")), text


def test_no_word_of_an_event_breaks_in_the_activity_log_at_the_narrowest(browser: Any, site: Any) -> None:
    s, sid = site
    ctx = browser.new_context(viewport={"width": 320, "height": 860}, reduced_motion="reduce")
    ctx.add_cookies([{"name": "mtg_session", "value": sid, "url": s.base}])
    page = ctx.new_page()
    open_page(page, s.base + "/admin/activity")
    page.evaluate(BROWSER_200)
    redrawn(page)
    broken = page.evaluate(
        """() => {
          const cut = (n, m) => { const r = document.createRange();
            r.setStart(n, m.index); r.setEnd(n, m.index + m[0].length);
            return new Set([...r.getClientRects()].map(x => Math.round(x.top))).size > 1; };
          return [...document.querySelectorAll('.act-table .tr.ev .cel *')].flatMap(e => [...e.childNodes])
            .filter(n => n.nodeType === 3)
            .flatMap(n => [...n.data.matchAll(/[A-Za-z]+/g)].filter(m => cut(n, m)).map(m => m[0])); }"""
    )
    ctx.close()
    assert broken == []
