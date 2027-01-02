from __future__ import annotations

import re
import time
from typing import Any
from urllib.parse import quote

import pytest

from mtg_gateway import account_hub, pages, proposals_view
from mtg_gateway.pages import _apply_box_html, _confirm_body, _reject_confirm, proposal_heading

from .test_setup_settings_boxes_browser import OLD_DIFF, browser, site, visit
from .waits import quiet, redrawn, reload_page, settled

pytest.importorskip("playwright")

__all__ = ["browser", "site", "visit"]

SIGNED = re.compile(r"(?<![\w.])[+−-]\d+ (?=[A-Z])")
SMALL = ["phone", "fold-cover", "app"]
ADMIN = ["", "/users", "/activity", "/metrics", "/settings", "/models", "/scanner"]


@pytest.mark.parametrize("make", [_apply_box_html, _confirm_body])
def test_a_plan_with_nothing_to_send_says_so_once(make: Any) -> None:
    from mtg_gateway.batch import DELETE_ALONE

    line = {"proposal_id": "p1", "board_no": 1, "summary": "Delete Goblins", "why": DELETE_ALONE}
    plan = {"count": 0, "rows": 0, "decks": [], "skipped": [line]}
    out = make(plan, "c", "s", {}, "/proposals", True)
    assert "0 change" not in out and "None of these" not in out and out.count("Not sent") == 1
    assert "href='/proposals/p1'" in out and "deleting a deck is approved only on its own review page" in out
    if make is _apply_box_html:
        assert "Nothing to apply here" in out and ">Close<" in out and ">Cancel<" not in out


def test_the_reject_page_without_scripts_speaks_of_an_assistant_only_for_its_changes() -> None:
    own = _reject_confirm(["p1"], {}, "/proposals", "c", from_app=False)
    assert "assistant" not in own and "it would have to be proposed again" in own
    assert "Your assistant sees this" in _reject_confirm(["p1"], {}, "/proposals", "c", from_app=True)


def test_an_older_change_is_told_in_words_and_its_number_stands_apart() -> None:
    p = {"kind": "edit", "deck_name": "Goblins", "diff": OLD_DIFF, "state": "pending"}
    head = proposal_heading(p, 15)
    assert "#15</span> Add\u00a01\u00a0Opt, Remove\u00a01\u00a0Card 57" in head
    assert proposals_view._summary(OLD_DIFF) == "Add\u00a01\u00a0Opt, Remove\u00a01\u00a0Card 57"
    assert proposals_view._summary("") == "(no changes listed)"


@pytest.fixture(scope="module", autouse=True)
def filled(site: Any) -> None:
    s, _sid = site
    now = int(time.time())
    top = 1000 + s.ark.users["alice"]["id"]
    s.ark.folders["alice"] = [
        {"id": 501 + i, "name": n, "private": False, "parentFolder": top}
        for i, n in enumerate(("Brews", "Cube"))
    ]
    for sub, name in (("user-2", "bob"), ("user-3", "a-member-with-a-long-name")):
        s.db.upsert_user(sub, email=None, name=None, preferred_username=name, groups=[])
        s.db.audit("archidekt_linked", sub=sub, detail={"username": name})
        s.db.audit("tokens_refreshed", sub=sub, client_id="claude-app", detail={})
    s.db.upsert_user(
        "user-1",
        email="alice@example.test",
        name="Alexandrina Montgomery",
        preferred_username="alice",
        groups=["mtg-admins"],
    )
    s.db.audit("login", sub="user-1", detail={})
    s.db.audit("tokens_refreshed", sub="user-1", client_id="claude-app", detail={})
    s.db.put_card_model("sol ring", "Sol Ring", "{}", "user-2", now)
    for i, name in enumerate(("Bloodthirsty Adversary Two", "Ghalta and Mavren", "Orcish Lumberjack")):
        s.db.put_card_model(f"m{i}", name, "{}", "user-1", now)
    s.db.put_card_model("newest", "Opt", "{}", "user-1", now + 5)
    s.db.put_card_model("long", "Asmoranomardicadaistinaculdacar of the Dungeon", "{}", "user-1", now)
    with s.db.tx() as c:
        c.execute("UPDATE proposals SET created_by_client = 'claude-app' WHERE diff_text = ?", (OLD_DIFF,))
    day = time.strftime("%Y-%m-%d", time.gmtime())
    s.db.metrics_increment(day, None, "api", "GET /decks", 3)


@pytest.mark.parametrize("part", ADMIN)
def test_an_admin_title_does_not_repeat_its_switch_and_the_purpose_follows(visit: Any, part: str) -> None:
    page = visit(f"/admin{part}")
    title, chosen, order = page.evaluate("""() => {
      const h = document.querySelector('main h1'), n = document.querySelector('.adm-nav');
      const line = n.nextElementSibling;
      const top = e => e.getBoundingClientRect().top;
      return [h.textContent.trim(), n.querySelector('[aria-current]').textContent.trim(),
        line.matches('.ui-sub') && top(h) < top(n) && top(n) < top(line)]; }""")
    assert title == "Admin" and chosen.lower() not in title.lower() and order
    assert chosen.lower() in page.title().lower()


@pytest.mark.parametrize("display", SMALL)
@pytest.mark.parametrize("text", [1, 2])
def test_the_menu_of_an_activity_row_never_covers_its_words(visit: Any, display: str, text: int) -> None:
    page = visit("/admin/activity", display, text)
    met = page.evaluate("""() => [...document.querySelectorAll('.act-admin .tr.ev')].flatMap(row => {
      const b = row.querySelector('.c-btns').getBoundingClientRect();
      return [...row.querySelectorAll('.c-ev, .c-who, .c-when, .c-det')].filter(c => {
        const r = document.createRange(); r.selectNodeContents(c);
        return [...r.getClientRects()].some(q => q.width && q.right > b.left + .5 && q.left < b.right
          && q.bottom > b.top + .5 && q.top < b.bottom - .5); }).map(c => c.className); })""")
    assert page.locator(".act-admin .tr.ev").count() >= 3 and met == []


@pytest.mark.parametrize("path", ["/admin/activity", "/activity"])
def test_the_tiles_count_the_events_that_the_list_shows(visit: Any, path: str) -> None:
    page = visit(path)
    listed = page.locator(".ui-chips [aria-current] .n").first.inner_text()
    tiles = page.evaluate("""() => [...document.querySelectorAll('.wdg')].flatMap(w => {
      const big = w.querySelector('.big'); return big && /events?/.test(big.textContent)
        ? [big.textContent.match(/\\d+/)[0]] : []; })""")
    assert tiles and set(tiles) == {listed}


def test_the_member_filter_names_all_members_the_same_way(visit: Any) -> None:
    for path in ("/admin/activity", "/admin/models"):
        first = visit(path).locator("select[aria-label=Member], select[name=sub], select[name=member]").first
        assert first.locator("option").first.text_content() == "Every member", path


@pytest.mark.parametrize("display", SMALL)
def test_a_row_without_an_app_starts_at_its_edge(visit: Any, display: str) -> None:
    off = visit("/activity", display).evaluate("""() => [...document.querySelectorAll('.act-member .tr.ev')]
      .filter(r => r.querySelector('.cel.bare')).map(r => {
        const left = q => r.querySelector(q).getBoundingClientRect().left;
        return Math.round(left('.c-det') - left('.c-ev')); })""")
    assert off and set(off) == {0}


def test_models_that_were_only_added_are_not_called_changed(visit: Any) -> None:
    said = visit("/admin/models").locator(".adm").text_content().replace("\u00a0", " ")
    assert "Added or changed in 7 days" in said and "Newest first" in said and "Newest: " in said
    assert "Changed in 7 days" not in said and "recently changed" not in said and "change:" not in said


@pytest.mark.parametrize("path", ["/admin/users", "/admin/models"])
@pytest.mark.parametrize("text", [1, 2])
def test_the_time_in_a_tile_follows_its_words(visit: Any, path: str, text: int) -> None:
    page = visit(path, "laptop", text)
    quiet(page)
    gaps = page.evaluate("""() => 
      [...document.querySelectorAll('.wdg .det .ui-when')].map(w => {
        const r = document.createRange(), before = w.previousSibling;
        if (!before || before.nodeType !== 3) return 99;
        r.selectNodeContents(before);
        const a = [...r.getClientRects()].pop(), b = w.getClientRects()[0];
        const em = parseFloat(getComputedStyle(w).fontSize);
        return b.top > a.bottom - 2 ? 0 : (b.left - a.right) / em; })""")
    assert gaps and [g for g in gaps if g >= 0.45] == []


@pytest.mark.parametrize("display", [*SMALL, "fold-600"])
def test_a_narrow_metrics_row_names_its_numbers(visit: Any, display: str) -> None:
    rows = visit("/admin/metrics", display).evaluate(
        "() => [...document.querySelectorAll('.tr.mrow')].map(r => r.innerText)"
    )
    assert rows and all(re.search(r"count\s", r, re.I) and re.search(r"share\s", r, re.I) for r in rows)


@pytest.mark.parametrize("display", ["fold-600", "fold-673"])
def test_the_dots_of_a_card_model_start_beside_its_name(visit: Any, display: str) -> None:
    under = visit("/admin/models", display, 2).evaluate("""() =>
      [...document.querySelectorAll('.tr.model')].filter(r => {
        const a = r.querySelector('.act').getBoundingClientRect();
        return (a.top + a.bottom) / 2 > r.querySelector('.title .t').getBoundingClientRect().bottom; })
      .map(r => r.querySelector('.title .t').textContent)""")
    assert under == []


@pytest.mark.parametrize(("display", "text"), [("phone", 1), ("phone", 2), ("app", 2), ("laptop", 2)])
def test_home_has_its_purpose_line_right_under_the_title(visit: Any, display: str, text: int) -> None:
    page = visit("/", display, text)
    title, line, new = page.evaluate("""() => ['main h1', 'main .ui-sub', '[data-box-open=newdeck]']
      .map(s => { const r = document.querySelector(s).getBoundingClientRect();
        return [r.top, r.bottom]; })""")
    beside = new[0] < title[1]
    assert line[0] >= title[1] - 1 and (beside or new[0] >= line[1] - 1)


@pytest.mark.parametrize("display", SMALL)
@pytest.mark.parametrize("text", [1, 2])
def test_the_strip_of_decks_on_home_is_filled_and_clear_of_its_fade(
    visit: Any, display: str, text: int
) -> None:
    page = visit("/", display, text)
    page.locator(".home .recent .cover").first.wait_for()
    strips = page.evaluate("""() => [...document.querySelectorAll('.home .recent > *')].map(t => {
      const c = t.querySelector('.cover') || t; return Math.round(t.getBoundingClientRect().width
        - c.getBoundingClientRect().width); })""")
    assert max(strips) <= 2, strips
    first = page.evaluate("""async () => { const r = document.querySelector('.home .recent');
      for (let i = 0; i < 5; i++) r.append(r.children[0].cloneNode(true));
      r.style.scrollBehavior = 'auto'; r.scrollLeft = r.children[1].offsetLeft - r.offsetLeft;
      await new Promise(f => setTimeout(f, 250));
      const left = r.getBoundingClientRect().left, em = parseFloat(getComputedStyle(document.documentElement)
        .fontSize);
      if (r.scrollLeft < 5) return 99;
      return ([...r.children].map(c => c.getBoundingClientRect().left - left).find(x => x >= -1)) / em; }""")
    assert first >= 2.4, first


def test_new_deck_offers_the_same_folders_on_home_and_on_decks(visit: Any) -> None:
    def offered(path: str) -> list[str]:
        return visit(path).locator("#nd-folder option").all_text_contents()

    decks = offered("/decks")
    assert len(decks) > 1 and offered("/") == decks


@pytest.mark.parametrize("display", ["laptop", "app"])
def test_the_profile_is_saved_with_the_main_button(visit: Any, display: str) -> None:
    page = visit("/account/details/profile", display)
    save = page.locator("#profile .form-save button")
    assert "primary" in (save.get_attribute("class") or "").split()
    assert save.inner_text().split() == ["Save", "profile"]
    if display == "app":
        above = page.evaluate("""() => { const p = document.querySelector('#profile');
          const top = p.querySelector('.form-save button').getBoundingClientRect().top;
          return [...p.querySelectorAll('a, button, input, textarea')].filter(e => e.checkVisibility()
            && e.getBoundingClientRect().bottom <= top).map(e => e.outerHTML); }""")
        assert above == []


@pytest.mark.parametrize("display", ["fold-600", "app"])
def test_an_upload_button_alone_on_its_row_takes_the_row(visit: Any, display: str) -> None:
    row, end, button = visit("/account/details/profile", display, 2).evaluate("""() => {
      const m = document.querySelector('#profile .pr-me'), b = m.querySelector('.ui-actions > *');
      const r = b.getBoundingClientRect(), i = m.querySelector('.big').getBoundingClientRect();
      return [m.clientWidth, i.bottom <= r.top + 1, r.width]; }""")
    assert not end or abs(row - button) <= 2


def test_without_push_the_choices_of_alerts_keep_a_name_that_is_true(visit: Any) -> None:
    page = visit("/account/details/notifications")
    names = [n for n in page.locator(".form-save button").all_inner_texts() if n]
    assert "Save choices" in names and not [n for n in names if "push" in n.lower()]


def test_signing_out_everywhere_is_told_with_the_same_words(visit: Any) -> None:
    assert pages.SIGN_OUT_ALL in visit("/logout").locator("main").inner_text()
    assert pages.SIGN_OUT_ALL in visit("/account/details").locator("#signout").text_content()
    assert account_hub.DRAFTS_CLEARED in visit("/account/details").locator("#signout").text_content()


@pytest.mark.parametrize("path", ["/", "/proposals", "/decks/42", "one"])
def test_no_change_is_named_with_a_sign(visit: Any, site: Any, path: str) -> None:
    s, _sid = site
    if path == "one":
        row = next(r for r in s.db.pending_board("user-1") if r["diff_text"] == OLD_DIFF)
        path = f"/proposals/{row['id']}"
    page = visit(path)
    redrawn(page)
    said = page.evaluate("""() => { const m = document.querySelector('main').cloneNode(true);
      m.querySelectorAll('pre, script, style').forEach(e => e.remove());
      return m.textContent + [...m.querySelectorAll('[aria-label], [title]')].map(e =>
        ' ' + e.getAttribute('aria-label') + ' ' + e.title).join(''); }""")
    assert SIGNED.findall(said) == []


def test_the_menu_of_a_change_parts_its_number_from_its_name(visit: Any) -> None:
    page = visit("/proposals")
    heads = [" ".join(t.split()) for t in page.locator(".pr-table .title .t").all_text_contents()]
    assert heads and all(re.match(r"#\d+ \S", t) for t in heads), heads
    marked = page.locator("input[name=pick][data-app]").count()
    assert 0 < marked < page.locator("input[name=pick]").count()


@pytest.mark.parametrize(
    "path",
    [
        "/admin/users?q=zzz",
        "/admin/models?q=zzz",
        "/admin/activity?q=zzz",
        "/admin/scanner",
        "/activity?q=zzz",
        "/proposals?q=zzz",
    ],
)
def test_an_empty_list_is_told_the_shared_way(visit: Any, path: str) -> None:
    page = visit(path)
    assert page.locator(".ui-empty .t").count() == 1 and page.locator(".ui-empty .d").count() == 1
    if "zzz" in path:
        assert page.locator(".ui-empty .go a").count() == 1


def test_home_still_opens_when_the_folders_break(visit: Any, site: Any, monkeypatch: Any) -> None:
    def broken(*_a: Any, **_k: Any) -> None:
        raise ValueError("odd tree")

    s, _sid = site
    monkeypatch.setattr(s.app.state.gateway.decks, "_flatten_folders", broken)
    page = visit("/")
    assert page.locator("main h1").inner_text().startswith("Hi ")
    assert page.locator("#nd-folder option").all_text_contents() == ["No folder"]


@pytest.mark.parametrize("display", ["laptop", "phone"])
def test_the_apply_button_stays_in_place_when_it_unlocks(visit: Any, display: str) -> None:
    page = visit("/proposals", display)
    page.locator("input[name=pick]").first.check()
    page.locator(".ui-bar button[value=apply]").click()
    button = page.locator("#apply-box button[value=apply]")
    button.wait_for()
    redrawn(page)
    settled(page)
    shut, free = button.evaluate("""b => [false, true].map(open => {
      const h = document.querySelector('#apply-wait'), was = h.hidden; h.hidden = open;
      const r = b.getBoundingClientRect(), seen = getComputedStyle(h).visibility; h.hidden = was;
      return [Math.round(r.top), Math.round(r.height), seen]; })""")
    assert shut[:2] == free[:2] and shut[2] == "visible" and free[2] == "hidden"
    assert button.get_attribute("aria-describedby") == "apply-wait"


def test_a_search_finds_a_change_by_the_words_the_list_shows(visit: Any) -> None:
    for words in ("Remove 1 Card 57", "-1 Card 57"):
        assert visit(f"/proposals?q={quote(words)}").locator(".pr-table input[name=pick]").count() == 1, words


@pytest.mark.parametrize("show", ["applied", "all"])
def test_an_empty_search_among_answered_changes_keeps_the_list(visit: Any, show: str) -> None:
    page = visit(f"/proposals?show={show}&q=zzz")
    assert "waits" not in page.locator(".ui-empty").inner_text()
    assert page.locator(".ui-empty .go a").get_attribute("href") == f"/proposals?show={show}"


def test_an_answered_change_uses_the_whole_row_on_a_phone_at_large_text(visit: Any, site: Any) -> None:
    page = visit("/proposals?show=all", "phone", 2)
    rows = page.locator(".pr-table .tr:not(:has(.chk)):not(.th)")
    assert rows.count()
    for title, row in rows.evaluate_all(
        "a => a.map(e => [e.querySelector('.title').getBoundingClientRect().width, e.clientWidth])"
    ):
        assert title >= row * 0.7, (title, row)


@pytest.mark.parametrize("display", ["phone", "fold-673", "laptop"])
def test_the_scanner_purpose_takes_two_lines_at_most(visit: Any, display: str) -> None:
    sub = visit("/admin/scanner", display).locator("main .ui-sub").first
    assert sub.evaluate("e => e.offsetHeight / parseFloat(getComputedStyle(e).lineHeight)") <= 2.1


def test_the_words_of_empty_states_end_alike(visit: Any) -> None:
    for path in ("/admin/activity?q=zzz", "/activity?q=zzz", "/proposals?q=zzz", "/admin/users?q=zzz"):
        page = visit(path)
        assert not page.locator(".ui-empty .t").inner_text().endswith("."), path
        assert page.locator(".ui-empty .d").inner_text().endswith("."), path


def test_new_deck_on_home_reads_the_folders_only_when_its_box_opens(visit: Any, site: Any) -> None:
    decks = visit("/decks").locator("#nd-folder option").all_text_contents()
    trees = site[0].app.state.gateway.decks.folder_trees
    trees.forget("user-1")
    page = visit("/")
    asked: list[str] = []
    page.on("request", lambda r: asked.append(r.url) if "/api/folders" in r.url else None)
    quiet(page)
    assert trees.peek("user-1") == (None, "miss") and asked == []
    page.locator("[data-box-open=newdeck]").first.click()
    page.wait_for_function("() => document.querySelectorAll('#nd-folder option').length > 1")
    assert page.locator("#nd-folder option").all_text_contents() == decks and len(asked) == 1
    assert page.locator("#nd-fs").count() == 0


def test_new_deck_says_beside_the_field_why_no_folders_are_offered(visit: Any, site: Any) -> None:
    site[0].app.state.gateway.decks.folder_trees.forget("user-1")
    page = visit("/", "phone")
    said = '{"ok": false, "error": "busy", "message": "Archidekt is busy. Try again in a minute."}'
    page.route(
        "**/decks/api/folders", lambda r: r.fulfill(status=429, content_type="application/json", body=said)
    )
    page.locator("[data-box-open=newdeck]").first.click()
    page.wait_for_function("() => /busy/.test((document.querySelector('#nd-fs') || {}).textContent)")
    note = page.locator(".nd-folder #nd-fs")
    assert note.is_visible() and "Archidekt is busy" in note.inner_text()
    assert page.locator("#nd-folder").get_attribute("aria-describedby") == "nd-fs"
    page.unroute("**/decks/api/folders")
    page.keyboard.press("Escape")
    page.locator("[data-box-open=newdeck]").first.click()
    page.wait_for_function("() => document.querySelectorAll('#nd-folder option').length > 1")
    assert page.locator("#nd-fs").count() == 0


HELD_FOLDER = """() => { const s = document.querySelector('#nd-folder');
  const b = document.querySelector('#nd-folder-btn');
  return [s.value, b ? b.textContent.trim() : s.options[s.selectedIndex].text.trim()]; }"""


def _draft_in_a_folder(visit: Any, site: Any) -> tuple[Any, list[str]]:
    trees = site[0].app.state.gateway.decks.folder_trees
    visit("/decks")
    page = visit("/")
    page.locator("[data-box-open=newdeck]").first.click()
    page.fill("#name", "Kept one")
    page.wait_for_function("() => document.querySelectorAll('#nd-folder option').length > 1")
    chosen = page.evaluate("""() => { const s = document.querySelector('#nd-folder'); s.selectedIndex = 1;
      for (const n of ['input', 'change']) s.dispatchEvent(new Event(n, { bubbles: true }));
      return [s.value, s.options[1].text.trim()]; }""")
    trees.forget("user-1")
    reload_page(page)
    settled(page)
    return page, chosen


def test_a_drafts_folder_is_kept_and_shown_while_and_after_the_folders_are_read(
    visit: Any, site: Any
) -> None:
    page, chosen = _draft_in_a_folder(visit, site)
    held: list[Any] = []
    page.route("**/decks/api/folders", lambda r: held.append(r))
    page.locator("[data-box-open=newdeck]").first.click()
    page.locator("#nd-fs").wait_for()
    assert page.evaluate(HELD_FOLDER) == [chosen[0], "The folder of your draft"]
    held[0].continue_()
    page.locator("#nd-fs").wait_for(state="detached")
    assert page.evaluate(HELD_FOLDER) == chosen


def test_a_discarded_draft_does_not_choose_its_folder(visit: Any, site: Any) -> None:
    page, _chosen = _draft_in_a_folder(visit, site)
    held: list[Any] = []
    page.route("**/decks/api/folders", lambda r: held.append(r))
    page.locator("[data-box-open=newdeck]").first.click()
    page.locator("#nd-fs").wait_for()
    page.locator(".draft-note button").click()
    assert page.locator("#nd-folder option").count() == 1
    held[0].continue_()
    page.locator("#nd-fs").wait_for(state="detached")
    assert page.evaluate(HELD_FOLDER) == ["", "No folder"]


def test_a_busy_gateway_is_told_beside_the_folder_field_and_reopening_asks_again(
    visit: Any, site: Any
) -> None:
    site[0].app.state.gateway.decks.folder_trees.forget("user-1")
    page = visit("/")
    asked: list[int] = []

    def busy(route: Any) -> None:
        asked.append(1)
        route.fulfill(
            status=503,
            headers={"X-MTG-Busy": "1", "Content-Type": "application/json"},
            body='{"ok": false, "message": "The gateway is busy."}',
        )

    page.route("**/decks/api/folders", busy)
    for times in (1, 2):
        page.locator("[data-box-open=newdeck]").first.click()
        page.wait_for_function("() => /is busy/.test((document.querySelector('#nd-fs') || {}).textContent)")
        assert len(asked) == times and page.locator(".busy-toast").count() == 0
        assert page.locator("#nd-folder-btn").get_attribute("aria-describedby") == "nd-fs"
        page.keyboard.press("Escape")
        page.locator("#name").wait_for(state="hidden")


def test_a_folder_made_elsewhere_reaches_the_box_of_a_page_that_held_older_ones(
    visit: Any, site: Any
) -> None:
    visit("/decks")
    page = visit("/")
    answer = page.request.get(site[0].base + "/decks/api/folders").json()
    answer["folders"].append(
        {"id": 987, "name": "Made elsewhere", "depth": 1, "parent": None, "private": False}
    )
    page.route("**/decks/api/folders", lambda r: r.fulfill(json=answer))
    page.locator("[data-box-open=newdeck]").first.click()
    page.wait_for_function(
        "() => [...document.querySelectorAll('#nd-folder option')].some(o => o.value === '987')"
    )


def test_the_folder_list_keeps_its_place_when_the_folders_arrive_while_it_is_open(
    visit: Any, site: Any
) -> None:
    visit("/decks")
    page = visit("/")
    rows = page.locator("#nd-folder option").all_text_contents()
    held: list[Any] = []
    page.route("**/decks/api/folders", lambda r: held.append(r))
    page.locator("[data-box-open=newdeck]").first.click()
    page.locator("#nd-folder-btn").click()
    page.keyboard.press("ArrowDown")
    answer = page.request.get(site[0].base + "/decks/api/folders").json()
    answer["folders"].insert(1, {"id": 987, "name": "Aa new", "depth": 1, "parent": None, "private": False})
    held[0].fulfill(json=answer)
    page.wait_for_function(f"() => document.querySelectorAll('#nd-folder option').length > {len(rows)}")
    assert page.locator("#msel-list .on").all_text_contents() == ["No folder"]
    page.keyboard.press("Enter")
    assert page.evaluate(HELD_FOLDER)[1] == rows[1].strip()


@pytest.mark.parametrize("then", ["type", "discard"])
def test_a_folder_that_is_gone_is_told_beside_the_field(visit: Any, site: Any, then: str) -> None:
    page, _chosen = _draft_in_a_folder(visit, site)
    page.route("**/decks/api/folders", lambda r: r.fulfill(json={"ok": True, "root_id": 1, "folders": []}))
    page.locator("[data-box-open=newdeck]").first.click()
    page.wait_for_function(
        "() => /not there any more/.test((document.querySelector('#nd-fs') || {}).textContent)"
    )
    assert page.evaluate(HELD_FOLDER) == ["", "No folder"]
    if then == "type":
        page.locator("#name").press_sequentially("x")
        assert page.locator("#nd-fs").count() == 1
        return
    page.locator(".draft-note button").click()
    assert page.locator("#nd-fs").count() == 0


def test_the_sign_in_link_beside_the_folder_field_works_after_the_focus_left(visit: Any, site: Any) -> None:
    site[0].app.state.gateway.decks.folder_trees.forget("user-1")
    page = visit("/")
    asked: list[int] = []

    def out(route: Any) -> None:
        asked.append(1)
        route.fulfill(status=401, json={"ok": False, "error": "unauthenticated"})

    page.route("**/decks/api/folders", out)
    page.locator("[data-box-open=newdeck]").first.click()
    link = page.locator("#nd-fs a")
    link.wait_for()
    page.evaluate("document.activeElement.blur()")
    with page.expect_request("**/login?*"):
        link.click()
    assert len(asked) == 1


def test_a_draft_that_holds_only_a_folder_says_so_and_can_be_discarded(visit: Any, site: Any) -> None:
    page, _chosen = _draft_in_a_folder(visit, site)
    page.evaluate("""() => { const k = Object.keys(localStorage).find(x => /ewdeck|new-deck/.test(x));
      const d = JSON.parse(localStorage[k]); d.v = { folder_id: d.v.folder_id };
      localStorage[k] = JSON.stringify(d); }""")
    reload_page(page)
    settled(page)
    page.route(
        "**/decks/api/folders", lambda r: r.fulfill(status=429, json={"ok": False, "message": "Busy."})
    )
    page.locator("[data-box-open=newdeck]").first.click()
    page.locator(".draft-note button").click()
    assert page.locator("#nd-folder option").all_text_contents() == ["No folder"]
    assert "folder of your draft" not in page.locator("#nd-fs").inner_text()
    assert page.evaluate("Object.keys(localStorage).filter(k => /^mtg_draft:.*:$/.test(k))") == []


def test_reopening_the_box_during_a_read_does_not_ask_twice(visit: Any, site: Any) -> None:
    site[0].app.state.gateway.decks.folder_trees.forget("user-1")
    page = visit("/")
    held: list[Any] = []
    page.route("**/decks/api/folders", lambda r: held.append(r))
    page.locator("[data-box-open=newdeck]").first.click()
    page.locator("#nd-fs").wait_for()
    page.keyboard.press("Escape")
    page.locator("#name").wait_for(state="hidden")
    page.locator("[data-box-open=newdeck]").first.click()
    held[0].fulfill(status=401, json={"ok": False, "error": "unauthenticated"})
    page.locator("#nd-fs a").wait_for()
    page.evaluate("document.activeElement.blur()")
    page.locator("#name").focus()
    quiet(page)
    assert len(held) == 1 and page.locator("#nd-fs a").count() == 1


def test_a_row_menu_that_opens_upwards_stays_at_its_button_when_its_height_changes(visit: Any) -> None:
    page = visit("/proposals")
    page.locator(".pr-table .kebab").last.evaluate(
        "e => scrollBy({top: e.getBoundingClientRect().bottom - innerHeight + 90, behavior: 'instant'})"
    )
    button = page.locator(".pr-table .kebab").last
    button.click()
    menu = page.locator(".ctxmenu[role=menu]")
    menu.wait_for()
    away = """([m, b]) => b.getBoundingClientRect().top - m.getBoundingClientRect().bottom"""
    both = [menu.element_handle(), button.element_handle()]
    assert 0 <= page.evaluate(away, both) <= 6
    for shown in ("none", ""):
        menu.evaluate(
            "(m, shown) => { [...m.querySelectorAll('[role=menuitem]')].pop().style.display = shown; }", shown
        )
        redrawn(page)
        assert 0 <= page.evaluate(away, both) <= 6, shown


def test_a_row_menu_with_a_name_on_two_lines_opens_at_its_button_at_once(visit: Any) -> None:
    page = visit("/proposals", "fold-600", 2)
    page.locator(".pr-table .kebab").last.evaluate(
        "e => scrollBy({top: e.getBoundingClientRect().bottom - innerHeight + 90, behavior: 'instant'})"
    )
    gaps = page.evaluate(
        """() => { const b = [...document.querySelectorAll('.pr-table .kebab')].pop();
          const r = b.getBoundingClientRect();
          return Array.from({length: 24}, (_, n) => {
            const items = [window.MtgMenu.item('open', 'Open deck', () => 0)];
            const head = '#14 Add 1 Counterspell, Remove 1 Card'.slice(0, 14 + n);
            window.MtgMenu.open({head, label: head, items, anchor: b, focusBack: b}, r.left, r.bottom);
            const m = document.querySelector('.ctxmenu[role=menu]').getBoundingClientRect();
            window.MtgMenu.close();
            return r.top - m.bottom; }); }"""
    )
    assert all(0 <= gap <= 6 for gap in gaps), gaps


def test_a_row_menu_stands_still_from_the_moment_it_opens(visit: Any) -> None:
    page = visit("/decks?view=grid", "fold-600", 2)
    loops: list[str] = []
    page.on("pageerror", lambda e: loops.append(str(e)))
    seen = page.evaluate(
        """async () => { const out = [];
          const dots = [...document.querySelectorAll('button.kebab')].filter((e) => e.checkVisibility());
          for (const b of dots.slice(0, 4)) {
            const name = 'Commander decks in progress for the games on Friday night', at = [];
            const items = [window.MtgMenu.item('open', name, () => 0)];
            const r = b.getBoundingClientRect();
            window.MtgMenu.open({head: name, label: name, items, anchor: b, focusBack: b}, r.left, r.bottom);
            for (let i = 0; i < 8; i++) {
              const m = document.querySelector('.ctxmenu[role=menu]').getBoundingClientRect();
              at.push([m.left, m.width].map(Math.round).join('/'));
              await new Promise((done) => requestAnimationFrame(done)); }
            window.MtgMenu.close();
            out.push([...new Set(at)]); }
          return out; }"""
    )
    assert seen and all(len(places) == 1 for places in seen), seen
    assert loops == []
