from __future__ import annotations

import re
from pathlib import Path

import httpx
import pytest

from mtg_gateway import (
    admin,
    alerts_page,
    binder_hub,
    folderview,
    home,
    settings_page,
    setup_hub,
    theme,
    ui,
    watchlist_page,
)
from mtg_gateway import report_page as rp

from .test_overflow_sweep_browser import LONGUSER, _seed, server  # noqa: F401
from .test_report_view import report
from .test_suggest_browser import Server

SRC = Path(theme.__file__).parent


def _main(server: Server, sid: str, path: str) -> str:  # noqa: F811
    r = httpx.get(f"{server.base}{path}", cookies={"mtg_session": sid}, timeout=30)
    assert r.status_code == 200, (path, r.status_code)
    return r.text.split("<main", 1)[1].split("</main>", 1)[0]


def test_alerts_actions_that_cannot_act_are_not_drawn() -> None:
    none = alerts_page.tools_html("", any_unread=False, any_rows=False)
    assert none.count(" disabled>") == 2 and ">Settings</a>" in none
    assert ".al-acts form:has(> button:disabled){display:none}" in theme.CSS
    both = alerts_page.tools_html("", any_unread=True, any_rows=True)
    assert " disabled" not in both
    assert "aria-label" not in both
    assert ".al-acts .al-short{display:none}" in theme.CSS and ".al-acts .al-long{display:none}" in theme.CSS
    assert "<span class='al-long'>Mark all read</span><span class='al-short'>Read all</span>" in both


def test_alerts_page_with_only_a_waiting_row_offers_no_bulk_action(server: Server) -> None:  # noqa: F811
    sid, _pending = _seed(server)
    body = _main(server, sid, "/notifications")
    assert "1 unread" in body and "al-row unread live" in body
    acts = body.split("<div class='al-acts'>", 1)[1].split("</div>", 1)[0]
    assert len(re.findall(r"data-al-all='\w+' disabled>", acts)) == 2, acts


def test_alerts_purpose_line_is_in_the_head_between_the_title_and_the_actions(server: Server) -> None:  # noqa: F811
    sid, _pending = _seed(server)
    body = _main(server, sid, "/notifications")
    assert re.search(
        r"<div class='ui-head phead al-head'><h1>Alerts[^\n]*?</h1>"
        r"<p class='ui-sub'>[^<]+</p><div class='al-acts'>",
        body,
    ), body[:900]
    assert "</div><p class='ui-sub'>" not in body


def test_no_hand_built_head_leaves_its_purpose_line_outside_beside_actions() -> None:
    for path in sorted(SRC.glob("*.py")):
        if path.name in ("deckpage.py", "companion_tools.py", "ui.py"):
            continue
        text = path.read_text(encoding="utf-8")
        for m in re.finditer(r"class='ui-head phead[^\n]*\n(?:[^\n]*\n){0,2}", text):
            after = r"</div>[\"']?\s*(?:\+\s*)?(?:f?[\"']<p class='ui-sub'>|purpose\b)"
            assert not re.search(after, m.group(0)), (path.name, m.group(0))


def test_binder_split_view_gives_the_title_row_its_own_height() -> None:
    wide = binder_hub.CSS.split("@container bn (min-width:64em){", 1)[1].split("@container", 1)[0]
    assert ".bn.picked{grid-template-rows:auto 1fr}" in wide
    assert ".bn.picked > .bn-main{grid-column:2;grid-row:2;align-self:start}" in wide


def test_main_actions_are_full_width_on_a_phone_and_sentence_case() -> None:
    assert "@media (max-width:599.98px){ .bn-save .primary{flex:1 1 100%} }" in binder_hub.CSS
    assert ".inst .actions .step-main{flex:1 1 100%" in setup_hub.INSTALL_CSS
    assert settings_page.save_label("Approvals") == "Save approvals"
    assert settings_page.save_label("Deck sync") == "Save deck sync"
    assert settings_page.save_label("Sign-in") == "Save sign-in"
    assert settings_page.save_label("Archidekt and Scryfall pacing") == "Save Archidekt and Scryfall pacing"
    assert "Save {html.escape(title)}" not in (SRC / "settings_page.py").read_text()


def test_admin_settings_page_says_save_approvals(server: Server) -> None:  # noqa: F811
    sid, _pending = _seed(server)
    body = _main(server, sid, "/admin/settings")
    assert ">Save approvals</button>" in body and "Save Approvals" not in body


def test_home_connect_is_a_widget_with_the_guided_setup_button() -> None:
    box = home.connect_html("https://gw.test/mcp")
    assert box.startswith("<section class='connect'") and "<div class='wdg'>" in box
    assert "<a class='btn btn-plain' href='/install'>Guided setup</a>" in box
    assert "<code class='addr'>" not in box
    assert "data-copy-text='https://gw.test/mcp'" in box and ">Copy address</button>" in box
    assert ui.cap_link("Assistant skill", "/install?for=skill", icon_name="report") in box
    assert "/install?for=android" not in box
    token = theme._android.set(True)
    try:
        android = home.connect_html("https://gw.test/mcp")
    finally:
        theme._android.reset(token)
    assert ui.cap_link("Android app", "/install?for=android", icon_name="download") in android
    assert "<details" not in box


def test_home_section_headings_sit_outside_their_panels() -> None:
    decks = [{"id": 1, "name": "A"}, {"id": 2, "name": "B"}]
    inner = home.recent_panel_inner(decks, {})
    head, panel = inner.split("<div class='panel'>", 1)
    assert head.startswith("<div class='list-head'><h2>My decks&nbsp;<span class='ui-sub'>2</span></h2>")
    assert "href='/decks'>All decks</a>" in head and "<h2" not in panel
    for empty in (home.recent_panel_inner([], {}), home.recent_panel_inner(None, {}), home.recent_skeleton()):
        assert empty.startswith("<div class='list-head'><h2>My decks"), empty[:80]
        assert "<h2" not in empty.split("<div class='panel'>", 1)[1]
    assert "panel-head" not in (SRC / "home.py").read_text()


def test_home_title_keeps_its_size_on_a_phone() -> None:
    hero = theme.CSS.split(".home .hero{", 1)[1].split(".home .tiles", 1)[0]
    assert ".home .hero h1{margin:0;flex:1000 1 0%;overflow-wrap:break-word}" in hero
    assert "font-size" not in hero


def test_scan_page_has_a_purpose_line_and_no_panel_around_its_steps(server: Server) -> None:  # noqa: F811
    sid, _pending = _seed(server)
    body = _main(server, sid, "/scan")
    assert re.search(r"<h1>Scan cards</h1></div><p class='ui-sub'>[^<]+</p>", body), body[:400]
    js = (SRC / "scan" / "static" / "scan.js").read_text()
    css = (SRC / "scan" / "static" / "scan.css").read_text()
    assert "class: 'card intro'" not in js and "class: 'intro'" in js
    assert "class: 'notice once'" in js
    assert ".scan .scan-opts .switch{flex:0 1 auto;min-width:0}" in css
    assert "Hold the phone" not in js and "hold the phone" not in js


def _level(*path: tuple[int, str]) -> folderview.Level:
    last = path[-1]
    return folderview.Level(
        crumbs=[(None, "Decks"), *path],
        current={"id": last[0], "name": last[1], "parent": None},
        decks=[],
        total=0,
    )


def test_a_folders_name_is_its_heading_and_the_trail_is_the_way_back() -> None:
    one = folderview.level_html(
        _level((5, "Precons & more")), covers=None, q="", view="grid", order="updated"
    )
    assert one.startswith(ui.back_link("Decks", "/decks"))
    assert "<h2 id='fv-here'>Precons &amp; more <span class='ui-sub'>Empty</span></h2>" in one
    assert "aria-current='page'" not in one and "class='crumbs'" not in one
    deep = folderview.breadcrumb_html(_level((5, "Commander"), (6, "Precons")), order="name")
    assert deep.count("<li>") == 2 and "Precons" not in deep
    assert "<a class='ui-cap' href='/decks?folder=5&amp;order=name'>Commander</a>" in deep
    assert ".crumbs li + li::before{content:'›'" in theme.CSS
    assert "<h3 id='fv-decks' class='sr-only'>Decks</h3>" in one
    top = folderview.level_html(
        folderview.Level(crumbs=[(None, "Decks")]), covers=None, q="", view="grid", order=""
    )
    assert "<h2 id='fv-decks'>Decks</h2>" in top and "fv-here" not in top


def test_a_folder_page_counts_its_decks_beside_its_name(server: Server) -> None:  # noqa: F811
    sid, _pending = _seed(server)
    body = _main(server, sid, "/decks?folder=501")
    assert re.search(
        r"<h2 id='fv-here'>Commander decks in progress[^<]+ <span class='ui-sub'>1 deck</span></h2>", body
    )


@pytest.mark.parametrize(
    ("path", "title", "purpose"),
    [
        ("/lists/custom", "Custom cards", "Cards you made on Archidekt."),
        ("/collection/wants", "Pinned cards", "Cards you pinned on Archidekt"),
        ("/lists/templates", "Category templates", "Categories you can add to any deck in one press."),
    ],
)
def test_a_list_page_has_one_way_back_one_title_and_its_own_purpose(
    server: Server,  # noqa: F811
    path: str,
    title: str,
    purpose: str,
) -> None:
    sid, _pending = _seed(server)
    body = _main(server, sid, path)
    assert (
        body.count("ui-cap ui-back") == 1
        and "href='/collection/lists'><svg" in body.split("ui-back", 1)[1][:200]
    )
    assert "<span>Lists</span></a></p>" in body and "lp-crumbs" not in body
    assert re.search(rf"<h1>{title} <span class='cn'>[^<]+</span></h1>", body), body[:600]
    assert f"<h2>{title}" not in body
    sub = re.search(
        r"</h1>(?:<p class='ui-sub'>([^<]+)</p><span class='acts'>|</div><p class='ui-sub'>([^<]+)</p>)", body
    )
    assert sub and (sub.group(1) or sub.group(2)).startswith(purpose), sub
    assert not re.search(r"</span></div><p class='ui-sub'>", body)
    assert "Your Archidekt lists that shape every deck" not in body


def test_a_watchlist_rows_main_action_is_the_row_helper(server: Server) -> None:  # noqa: F811
    assert ui.row_open("/x", "Details", cls="more", attrs="role='button'").startswith(
        "<a class='btn more' href='/x' aria-label='Details' role='button'>"
    )
    sid, _pending = _seed(server)
    body = _main(server, sid, "/watchlist")
    row = body.split("class='act'>", 1)[1].split("</span></div>", 1)[0]
    assert (
        "<span class='sm-hide'>Details</span><span class='sm-only chev' aria-hidden='true'>›</span></a>"
        in row
    )
    assert "aria-expanded='false'" in row
    js = (SRC / "static" / "watchlist.js").read_text()
    assert 'link.textContent = opening ? "Close" : "Details"' not in js
    assert ".watch-page .w-t .act .more{padding:0" not in watchlist_page.WATCH_PAGE_CSS
    assert (
        ".ui-table .tr .act > a.btn:has(> .chev){padding:0 var(--go-pad,0px);border:var(--go-edge,0);"
        "background:var(--go-fill,none)"
    ) in theme.CSS


def test_a_report_has_one_way_back_and_its_deck_under_its_title() -> None:
    html = rp.report_page_html(report(status="complete"), stats_html="")
    head = html.split("<header", 1)[0]
    assert head.endswith(ui.back_link("Reports", "/reports")) and html.count("ui-cap ui-back") == 1
    assert "rv-crumbs" not in html
    assert "<h1>Deck test report</h1>" in html
    assert "<p class='ui-sub rv-deck'>Liesa Test Deck</p>" in html
    acts = html.split("<div class='rv-acts'>", 1)[1].split("</header>", 1)[0]
    assert "<a class='btn btn-plain' href='/decks/42'>" in acts and ">Open the deck</a>" in acts
    assert "<a class='btn btn-plain' href='/history?deck_id=42'>" in acts
    assert ">Deck history</a>" in acts
    pasted = rp.report_page_html(report(status="complete", deck_id="pasted"), stats_html="")
    assert "Open the deck" not in pasted and "<p class='ui-sub rv-deck'>" in pasted


def test_a_profiles_follow_is_one_word_with_the_name_for_a_screen_reader(server: Server) -> None:  # noqa: F811
    sid, _pending = _seed(server)
    body = _main(server, sid, f"/users/{LONGUSER}")
    btn = body.split("data-social='follow'", 1)[1].split("</button>", 1)[0]
    assert btn.endswith("<span>Follow</span>") and "data-short" in btn
    assert f"aria-label='Follow {LONGUSER}'" in btn
    js = (SRC / "static" / "social.js").read_text()
    assert 'btn.hasAttribute("data-short")' in js


def test_admin_users_row_captions_what_follows_its_labels(server: Server) -> None:  # noqa: F811
    sid, _pending = _seed(server)
    body = _main(server, sid, "/admin/users")
    sub = body.split("<span class='sub'>", 1)[1].split("<span class='sm-only'>", 1)[0]
    assert "<span class='k'>Archidekt</span> alice</span>" in sub and "No apps" in sub
    assert ">none<" not in sub
    assert admin._apps_html({"clients": []}) == "<span class='muted'>No apps</span>"
