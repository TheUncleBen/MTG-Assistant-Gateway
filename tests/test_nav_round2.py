from __future__ import annotations

import re
from pathlib import Path

import httpx
import pytest

from mtg_gateway import account_hub, theme
from mtg_gateway.deckpage import banner_html

from .conftest import ANDROID_BROWSER_UA
from .test_deck_stats import card, deck
from .test_suggest_browser import Server

NAV = {"Accept": "text/html"}
APP_UA = {"User-Agent": "Mozilla/5.0 (Linux; Android 16) Chrome/140 Mobile Safari/537.36 MTGAssistant/0.7.45"}


@pytest.fixture
def server(tmp_path: Path):
    s = Server(tmp_path, admin_group="admins")
    s.start()
    try:
        yield s
    finally:
        s.stop()


def _client(server: Server, *, admin: bool = False) -> httpx.Client:
    sid = server.sign_in()
    if admin:
        server.db.upsert_user(
            "user-1", email="alice@example.test", name="Alice", preferred_username="alice", groups=["admins"]
        )
    return httpx.Client(base_url=server.base, cookies={"mtg_session": sid}, headers=NAV)


def test_the_places_are_four_and_more_holds_three_groups(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(theme, "WATCHLISTS", True)
    assert [label for _h, label, _i in theme.NAV_LINKS] == ["Home", "Decks", "Binder", "Assistant"]
    groups = theme.more_groups()
    assert [g for g, _links in groups] == ["Find", "Your cards", "Community"]
    hrefs = [h for _g, links in groups for h, _l, _i in links]
    assert hrefs == ["/search", "/precons", "/scan", "/forum"]


def test_watchlist_leaves_binder_when_watchlists_are_off(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(theme, "WATCHLISTS", False)
    assert [h for h, _l, _i in theme.binder_pages()] == ["/collection", "/collection/lists"]


def test_the_switch_marks_its_page_and_counts_on_its_first_part() -> None:
    out = theme.hub_switch(
        "Assistant", [("/proposals", "Proposals", "a"), ("/history", "History", "b")], "b", badge=3
    )
    assert out.startswith("<nav class='hubseg' aria-label='Assistant'>")
    assert "<a href='/history' aria-current=page>History</a>" in out
    assert "<a href='/proposals'>Proposals<span class='nb'>3</span></a>" in out
    assert "99+" in theme.hub_switch("A", [("/p", "P", "")], "", badge=120)


def test_every_signed_in_page_carries_its_form_token_first(server: Server) -> None:
    h = _client(server)
    for path in ("/", "/proposals", "/history", "/guide", "/notifications"):
        page = h.get(path).text
        first = re.search(r"<input type='hidden' name='csrf' value='([0-9a-f]+)'>", page)
        assert first and page.index(first.group(0)) < page.index("<main"), path


def test_history_and_reports_mark_assistant_as_the_place(server: Server) -> None:
    h = _client(server)
    for path in ("/proposals", "/history", "/reports"):
        page = h.get(path).text
        assert "<a href='/proposals' aria-current='page'>Assistant" in page, path
        assert re.search(
            rf"<nav class='hubseg' aria-label='Assistant'>.*<a href='{path}' aria-current=page>", page
        )


def test_the_history_purpose_line_links_to_proposals(server: Server) -> None:
    page = _client(server).get("/history").text
    assert "Waiting changes are under Proposals.</p>" in page
    assert "&lt;a href" not in page


def test_a_switch_is_one_row_that_scrolls_rather_than_wrapping() -> None:
    assert (
        ".hubseg{display:inline-flex;flex-wrap:nowrap;gap:2px;padding:3px;border-radius:12px;"
        "background:var(--seg-track);\n  max-width:100%;position:relative;border:0;margin:0;overflow-x:auto;"
        "scrollbar-width:none}"
    ) in theme.CSS


def test_the_assistant_place_counts_what_waits(server: Server, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(theme, "WAITING_COUNT", lambda sub: 4)
    page = _client(server).get("/").text
    top = page.split("<nav class='site'")[1].split("</nav>")[0]
    assert (
        "<a href='/proposals'>Assistant<span class='nb' aria-hidden='true'>4</span>"
        "<span class='sr-only'>, 4 waiting</span></a>" in top
    )


def test_a_closed_drop_down_takes_no_room() -> None:
    assert "details.dd:not([open]) > .menu{display:none}" in theme.CSS


def test_the_account_hub_is_one_centred_column_on_every_screen() -> None:
    css = account_hub.HUB_CSS
    assert ".yhub{max-width:44rem;margin:0 auto}" in css
    assert ".ycols{display:grid;grid-template-columns:minmax(0,1fr);" in css
    assert "minmax(0,1fr) minmax(0,1fr)" not in css and "ylone" not in css
    assert not hasattr(account_hub, "balance")


def test_the_account_page_is_a_settings_list_and_details_is_one_row_in(server: Server) -> None:
    h = _client(server)
    hub = h.get("/account", headers={"User-Agent": ANDROID_BROWSER_UA}).text
    assert "<title>Account · " in hub and "<div class='yhub'>" in hub
    for name in ("Your account", "Look", "Assistants and apps"):
        assert f"<h2 class='ui-group'>{name}</h2>" in hub, name
    for href in (
        "/account/details",
        "/collection/lists",
        "/activity",
        "/guide",
        "/install?for=skill",
        "/install?for=android",
    ):
        assert f"<a class='yrow' href='{href}'>" in hub, href
    assert "href='/admin'" not in hub and "<h2 class='ui-group'>This app</h2>" not in hub
    assert "<a class='yrow' href='/forum'>" not in hub
    assert "<form method='post' action='/theme'>" in hub and "<form method='post' action='/layout'>" in hub
    assert re.search(
        r"<form class='ysignout' method='post' action='/logout'>.*Sign out</span></button>"
        r"<p class='muted small'>Unsent drafts, scan drafts and other unsaved work kept on this device are "
        r"cleared too.</p></form></div>$",
        hub.split("</main>")[0],
    )
    details = h.get("/account/details").text
    assert "<title>Account details · " in details
    assert "<a class='ui-cap ui-back' href='/account'>" in details and "<h1>Account details</h1>" in details
    assert "Sign out on all my devices" in details and ">Sign out</button>" not in details


def test_old_account_links_land_on_details(server: Server) -> None:
    h = _client(server)
    page = h.get("/account?ok=linked").text
    assert "<h1>Account details</h1>" in page
    assert 'location.replace("/account/details"' in h.get("/static/pages.js").text


def test_admins_and_the_app_get_their_own_rows(server: Server) -> None:
    hub = _client(server, admin=True).get("/account").text
    assert "<a class='yrow' href='/admin'>" in hub
    app = _client(server).get("/account", headers=APP_UA).text
    assert (
        "<h2 class='ui-group'>This app</h2>" in app
        and "href='/install?for=android'" not in app.split("<main")[1]
    )
    for action in ("openCamera", "reload", "openCopiedLink", "changeGateway", "checkForUpdates"):
        assert f"data-native='{action}'" in app, action
    assert "openInBrowser" not in app


def test_this_app_has_no_sign_in_line(server: Server) -> None:
    app = _client(server).get("/account", headers=APP_UA).text
    assert "<span class='lbl'>Scan cards</span>" in app
    assert "signInReturn" not in app and "Comes back by itself" not in app
    assert "<span class='lbl'>Sign-in</span>" not in app
    assert "signInReturn" not in _client(server).get("/account").text


def test_the_decks_switch_keeps_the_folder_open() -> None:
    from mtg_gateway import companion_decks

    src = Path(companion_decks.__file__).read_text(encoding="utf-8")
    assert 'in_folder = f"folder={quote(folder, safe=\'\')}" if folder else ""' in src


def test_test_and_play_holds_the_runs_and_the_other_sites() -> None:
    html = banner_html(deck([card("Opt")]), {}, own=True, csrf="t", writes_enabled=True)
    test = html.split("<details class='dd decktest'>")[1].split("</details>")[0]
    assert "Test and play</summary>" in html
    assert " Goldfish</a>" in test and "id='fullf'" in test and "Run test</button>" in test
    assert "Playtest on Archidekt</a>" in test and "data-edhplay" in test
    more = html.split("<details class='dd deckmore'>")[1].split("</details>")[0]
    assert "Goldfish" not in more and "Edit deck" not in more and "Open in a new tab" not in more


def test_the_proposals_pill_counts_the_decks_waiting_changes() -> None:
    from mtg_gateway.deckpage import social_html

    d = deck([card("Opt")])
    none = social_html(d, own=True, writes_enabled=True, waiting=0)
    assert "<a class='soc prop' href='/proposals?deck_id=" in none and "class='nb'" not in none
    two = social_html(d, own=True, writes_enabled=True, waiting=2)
    assert "<b class='nb'>2</b><span class='sr-only'> waiting</span>" in two


def test_the_deck_menus_groups_in_order() -> None:
    js = (Path(theme.__file__).parent / "static" / "deck.js").read_text(encoding="utf-8")
    body = js.split("function items() {")[1].split("\n  }\n")[0]
    assert re.search(r"\bSHARE_SECOND = true\b", js)
    body = body.replace('head(SHARE_SECOND ? "Share" : "Share and print")', 'head("Share")')
    assert "if (SHARE_SECOND) out = out.concat(shareItems, [sep()], look);" in body
    heads = re.findall(r'head\("([^"]+)"\)', body)
    assert heads == ["This deck", "Share", "Look into it", "Community"]
    order = [body.index(f'head("{h}")') for h in ("This deck", "Share", "Look into it", "Community")]
    assert order[0] < order[1] < order[2] < order[3] < body.index('"Delete deck…"')
    for gone in ("Open in a new tab", "Copy link", "Proposals for this deck", '"Goldfish"', "Clone"):
        assert gone not in body, gone
    assert 'item("Share…", "send", share)' in body and 'link("Deck reports"' in body


def test_open_in_a_new_tab_is_for_the_website_only() -> None:
    static = Path(theme.__file__).parent / "static"
    menus = (static / "menus.js").read_text(encoding="utf-8")
    assert "function inApp() { return !!window.MtgNative; }" in menus
    assert menus.count('"Open in a new tab"') == menus.count(
        'inApp() ? null : link("Open in a new tab"'
    ) + menus.count('if (!inApp()) items.push(link("Open in a new tab"')
    forum = (static / "forum.js").read_text(encoding="utf-8")
    assert 'window.MtgNative ? null : Menu.link("Open in a new tab"' in forum


def test_the_top_bar_names_the_member_by_a_hash_for_the_owed_reject(server: Server) -> None:
    import hashlib

    page = _client(server).get("/").text
    want = hashlib.sha256(b"user-1").hexdigest()[:16]
    link = "<a class='icon-btn acct' href='/account' aria-label='Account' title='Account'"
    assert f"{link} data-who='{want}'>" in page
    js = (Path(theme.__file__).parent / "static" / "cardmenu.js").read_text(encoding="utf-8")
    assert 'document.querySelector("header.topbar [data-who]")' in js


def test_the_header_token_is_the_sessions_own(server: Server) -> None:
    h = _client(server)
    token = re.search(r"name='csrf' value='([0-9a-f]+)'", h.get("/").text).group(1)
    r = h.post("/theme", data={"csrf": token, "theme": "dark", "next": "/decks"})
    assert r.status_code == 303 and r.headers["location"] == "/decks"


def test_the_decks_buttons_lead_with_new_deck() -> None:
    from mtg_gateway import companion_decks

    src = Path(companion_decks.__file__).read_text(encoding="utf-8")
    acts = src.split("ui.title('Decks')}<span class='acts'>\"")[1].split('"</span></div></div>"')[0]
    assert (
        acts.index("new_words('deck')")
        < acts.index("new_words('folder')")
        < acts.index("new_words('package')")
    )


def test_the_packages_side_names_packages_and_says_when_there_are_none(server: Server) -> None:
    from mtg_gateway import deckpage

    src = Path(deckpage.__file__).read_text(encoding="utf-8")
    assert 'label="Filter package name" if show == "packages" else "Filter deck name"' in src
    js = (Path(theme.__file__).parent / "static" / "decks.js").read_text(encoding="utf-8")
    assert '"No packages here yet. New package makes one."' in js


def test_the_switch_raises_its_chosen_part_in_both_themes() -> None:
    assert "--seg-track:#2f2f2f; --seg-on:#5a5a5a;" in theme.CSS
    assert ".hubseg a[aria-current=page]{background:var(--seg-on);" in theme.CSS


def test_the_deck_pills_share_one_row_on_a_phone() -> None:
    from mtg_gateway.deckpage import DECK_CSS

    css = " ".join(DECK_CSS.split())
    start = ".banner .social{display:flex;flex-wrap:wrap;gap:.4rem;"
    phone = start.split("{", 1)[1] + css.split("@media (max-width:599.98px){", 1)[1].split(start, 1)[1]
    phone = phone.split(".banner .social .confirm{flex:1 1 100%;grid-column:1 / -1} }")[0]
    assert phone.startswith("display:flex;flex-wrap:wrap;gap:.4rem;")
    assert ".banner .social > *{flex:1 1 max(0px,min(40%,(20rem - 100%) * 999));min-width:0}" in phone
    assert (
        ".banner .social .soc{justify-content:center;min-width:0;" in phone and "min-height:40px" not in phone
    )
    assert "position:absolute;width:1px" not in phone
    assert ".banner .social .confirm{flex:1 1 100%;grid-column:1 / -1} }" in css
    assert ".banner .controls .primary{display:flex;flex-wrap:wrap;width:100%;gap:.4rem}" in css
    assert (
        ".banner .controls .primary > :is(.btn,button,details.dd,form){flex:1 1 auto;width:auto;min-width:0}"
        in (css)
    )
    assert "grid-template-columns:1fr 1fr}" not in phone


def test_menu_icons_read_at_3_to_1_on_the_light_menu() -> None:
    rule = theme.CSS.split(".ctxmenu .ic,.ctxmenu .i{", 1)[1].split("}", 1)[0]
    assert "color:var(--orange-text);" in rule
    assert (
        ".mtgbox .tree svg{width:max(18px, 1.2857em);height:max(18px, 1.2857em);flex:none;"
        "color:var(--orange-text);" in theme.CSS
    )


def test_the_decks_heading_shows_its_count_like_folders_does() -> None:
    from mtg_gateway import folderview

    src = Path(folderview.__file__).read_text(encoding="utf-8")
    assert "<span class='ui-sub'>{len(level.decks)}</span>" in src
    assert "f\"<{hx} id='fv-decks'{quiet}>{heading}{count}</{hx}>\"" in src
    js = (Path(theme.__file__).parent / "static" / "decks.js").read_text(encoding="utf-8")
    assert 'named("Decks", ' in js and 'named("Packages", ' in js


def test_a_menu_never_opens_over_the_sticky_top_bar() -> None:
    js = (Path(theme.__file__).parent / "static" / "cardmenu.js").read_text(encoding="utf-8")
    assert "var top = Math.max(pad, barEnd + pad);" in js


def test_a_deck_tiles_name_shows_whole() -> None:
    from mtg_gateway.deckpage import DECK_CSS

    assert "-webkit-line-clamp:2;line-clamp:2}" not in DECK_CSS


def test_the_account_page_has_an_assistants_row_so_a_mode_change_is_three_taps(server: Server) -> None:
    h = _client(server)
    hub = h.get("/account").text
    group = hub.split("<h2 class='ui-group'>Assistants and apps</h2>", 1)[1].split("</section>", 1)[0]
    assert "<a class='yrow' href='/account/assistants?from=account'>" in group
    assert group.index("href='/account/assistants?from=account'") < group.index("href='/guide'")
    assert "<span class='lbl'>Assistants</span>" in group
    assistants = h.get("/account/assistants").text
    assert "<h1>Assistants</h1>" in assistants
