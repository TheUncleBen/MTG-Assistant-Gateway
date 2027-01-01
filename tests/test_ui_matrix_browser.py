from __future__ import annotations

import faulthandler

import pytest

from . import ui_matrix as M
from .test_overflow_sweep_browser import _seed, server  # noqa: F401
from .test_scan_browser import _chromium_path
from .test_suggest_browser import Server
from .waits import open_page

pytest.importorskip("playwright")

SCREENS = {d.key: ([d], (1, 2)) for d in M.DISPLAYS}


@pytest.mark.parametrize("screen", list(SCREENS))
def test_every_page_meets_the_ui_standard(server: Server, screen: str) -> None:  # noqa: F811
    if _chromium_path() == "missing":
        pytest.skip("no Chromium available for Playwright")
    faulthandler.cancel_dump_traceback_later()
    sid, pending = _seed(server)
    server.app.state.gateway.decks.archidekt_budget.per_window = 100_000
    displays, texts = SCREENS[screen]
    res = M.sweep(server, sid, M.every_page(pending), displays=displays, texts=texts)
    lines = res.grouped()
    more = f"\n… {len(lines)} in all" if len(lines) > 60 else ""
    assert res.errors == [], "\n".join(res.errors[:20])
    assert lines == [], "\n".join(lines[:60]) + more


@pytest.mark.parametrize("screen", list(SCREENS))
def test_every_card_meets_the_ui_standard(screen: str) -> None:
    if _chromium_path() == "missing":
        pytest.skip("no Chromium available for Playwright")
    faulthandler.cancel_dump_traceback_later()
    from . import ui_cards

    displays, texts = SCREENS[screen]
    res = ui_cards.sweep(displays=displays, texts=texts)
    lines = [f.line() for f in res.findings]
    more = f"\n… {len(lines)} in all" if len(lines) > 60 else ""
    assert res.errors == [], "\n".join(res.errors[:20])
    assert lines == [], "\n".join(lines[:60]) + more


POP_PARTS = 3


def _pops(server: Server, screen: str, part: int | None, **only):  # noqa: F811
    if _chromium_path() == "missing":
        pytest.skip("no Chromium available for Playwright")
    from . import ui_popups as U

    faulthandler.cancel_dump_traceback_later()
    with U.pictured(server):
        sid, pending = _seed(server)
        U.furnish(server)
        server.app.state.gateway.decks.archidekt_budget.per_window = 100_000
        paths = U.paths_of(pending)
        if part is not None:
            paths = U.part_of(paths, part, POP_PARTS)
        return U.sweep(server, sid, paths, displays=[d for d in M.DISPLAYS if d.key == screen], **only)


@pytest.mark.parametrize("part", range(POP_PARTS))
@pytest.mark.parametrize("screen", [d.key for d in M.POP_DISPLAYS])
def test_every_pop_up_is_read_to_its_end_and_large_text_keeps_everything(
    server: Server,  # noqa: F811
    screen: str,
    part: int,
) -> None:
    res = _pops(server, screen, part)
    lines = [f.line() for f in res.findings]
    more = f"\n… {len(lines)} in all" if len(lines) > 60 else ""
    assert res.errors == [], "\n".join(res.errors[:20])
    assert lines == [], "\n".join(lines[:60]) + more


@pytest.mark.parametrize("screen", ["app", "laptop"])
def test_every_pop_up_in_the_code_is_opened(server: Server, screen: str) -> None:  # noqa: F811
    from . import ui_popups as U

    res = _pops(server, screen, None, themes=("light",), modes=U.MODES[:1])
    assert res.errors == [], "\n".join(res.errors[:20])
    assert set(U.ELSEWHERE) == {"app", "laptop"}
    assert U.missed(res.sites, U.call_sites(), U.NOT_OPENED | U.ELSEWHERE[screen]) == []
    assert U.unopened(res.ids, res.drawn, U.drawn_boxes(), U.BOXES_NOT_OPENED) == []


def test_the_parts_of_the_pop_up_check_hold_every_page_once() -> None:
    from . import ui_popups as U

    paths = U.paths_of("PENDING")
    parts = [U.part_of(paths, n, POP_PARTS) for n in range(POP_PARTS)]
    assert sorted(p for part in parts for p in part) == sorted(paths)
    spent = [sum(U.COST.get(p, U.OTHER_COST) for p in part) for part in parts]
    assert max(spent) - min(spent) < 60
    assert set(U.COST) <= set(paths)


HANDOVER_PAGES = [
    "/install?for=claude",
    "/install?for=claude-code",
    "/install?for=chatgpt",
    "/install?for=codex",
    "/install?for=skill",
    "android:/install?for=android",
    "android:/install?for=skill",
    "android:/install",
    "android:/app",
    "android:/account",
    "/cards?q=s",
    "/guide/search?q=deck",
    "/#topsearch",
    "/decks/42#pkgbox",
    "/decks/42#comments",
]


def test_the_matrix_lists_every_page_and_screen() -> None:
    from mtg_gateway import guide

    from . import test_site_checks_browser as sites

    listed = M.every_page("PENDING")
    topics = [f"/guide/{sid}" for *_, secs in guide.PARTS for sid, _icon, _label in secs]
    wanted = [*HANDOVER_PAGES, *topics, *sites.PUBLIC, *sites.ADMIN, *M.pages("PENDING")]
    assert {p for p in wanted if p not in listed} == set(M.NOT_PAGES)
    assert len(listed) == len(set(listed))
    assert list(SCREENS) == [d.key for d in M.DISPLAYS]
    assert {d.width for d in M.DISPLAYS} >= {360, 412, 600, 673, 720, 800, 834, 884, 940, 984, 1280, 1920}


BROKEN_SHOWN = """() => {
  const spots = [...document.querySelectorAll('main .thumbbtn')]
    .filter((b) => b.querySelector('img.img-broken'));
  return spots.length > 3 && spots.every((b) => {
    const r = b.getBoundingClientRect();
    return r.width > 20 && r.height > 20 && !b.querySelector('img').checkVisibility();
  });
}"""
STATE_SCREENS = [d for d in M.DISPLAYS if d.key in ("app", "fold-600", "between", "laptop")]


def _state(server: Server, path: str, shows: str) -> None:  # noqa: F811
    if _chromium_path() == "missing":
        pytest.skip("no Chromium available for Playwright")
    sid, _pending = _seed(server)
    server.app.state.gateway.decks.archidekt_budget.per_window = 100_000
    res = M.sweep(server, sid, [path], displays=STATE_SCREENS, themes=("light",), menus=False, probe=shows)
    assert res.errors == [], "\n".join(res.errors[:20])
    assert len(res.probes) == len(STATE_SCREENS) * 2
    assert [p for p in res.probes if not p[-1]] == []
    lines = [f.line() for f in res.findings]
    assert lines == [], "\n".join(lines[:60])


def test_the_package_box_is_checked_with_no_packages(server: Server) -> None:  # noqa: F811
    _state(
        server,
        "/decks/42#pkgbox",
        "() => { const e = document.querySelector('#package .ui-empty');"
        " return !!e && e.checkVisibility() && /You have no packages yet/.test(e.innerText); }",
    )


def test_the_comments_panel_is_checked_with_no_comments(server: Server) -> None:  # noqa: F811
    _state(
        server,
        "/decks/42#comments",
        "() => { const e = document.querySelector('#comments');"
        " return /Comments\\s+No comments yet/.test(e.innerText); }",
    )


@pytest.mark.parametrize("path", M.BROKEN_PAGES)
def test_the_collection_is_checked_with_broken_pictures(server: Server, path: str) -> None:  # noqa: F811
    from . import ui_popups as U

    with U.pictured(server):
        _state(server, path, BROKEN_SHOWN)


@pytest.mark.parametrize(
    "hint, cut", [("Search every card and every deck you have ever saved here", True), ("Find", False)]
)
def test_the_opened_phone_search_is_checked_for_a_cut_hint(
    server: Server,  # noqa: F811
    monkeypatch,
    hint: str,
    cut: bool,
) -> None:
    if _chromium_path() == "missing":
        pytest.skip("no Chromium available for Playwright")
    opens, shown, again = M.STATES["topsearch"]
    hinted = f"document.querySelector('.topbar .topsearch input').placeholder = {hint!r}"
    write = f"() => {{ {hinted}; return {again}; }}"
    monkeypatch.setitem(M.STATES, "topsearch", (opens, shown, write))
    sid, _ = _seed(server)
    phone = [d for d in M.DISPLAYS if d.key == "phone"]
    res = M.sweep(server, sid, ["/#topsearch"], displays=phone, themes=("light",), texts=(1,), menus=False)
    assert res.errors == []
    assert bool([f for f in res.findings if f.kind == "cut-placeholder"]) is cut


def test_the_second_theme_starts_where_the_first_one_stood(server: Server) -> None:  # noqa: F811
    if _chromium_path() == "missing":
        pytest.skip("no Chromium available for Playwright")
    sid, _ = _seed(server)
    app = [d for d in M.DISPLAYS if d.key == "app"]
    res = M.sweep(server, sid, ["/decks/42?view=scroll"], displays=app, texts=(1,), menus=False)
    assert res.errors == []
    seen = [{(f.kind, f.el, f.msg) for f in res.findings if f.theme == t} for t in ("light", "dark")]
    assert seen[0] == seen[1]


def test_every_panel_of_the_chat_cards_is_checked() -> None:
    if _chromium_path() == "missing":
        pytest.skip("no Chromium available for Playwright")
    from . import ui_cards

    displays = [d for d in M.DISPLAYS if d.key == "app"]
    res = ui_cards.sweep(displays=displays, themes=("light",), texts=(1,), kinds=set())
    assert res.errors == [], "\n".join(res.errors[:20])
    assert res.panels == ui_cards.panels()


UNDER_THE_BUTTON = """(e) => { const s = document.createElement('style');
s.textContent = '.detail .top.x h1{padding-right:0} .detail .top.x h1::before{display:none}';
document.head.append(s); }"""


@pytest.mark.parametrize("planted", [True, False])
def test_a_close_button_over_a_cards_long_title_is_found(monkeypatch, planted: bool) -> None:
    if _chromium_path() == "missing":
        pytest.skip("no Chromium available for Playwright")
    from . import ui_cards as C

    *case, opened = next(c for c in C.cases() if c[0] == "deck-detail-long")

    def then(card) -> None:
        opened(card)
        if planted:
            card.locator("#dname").evaluate(UNDER_THE_BUTTON)

    monkeypatch.setattr(C, "cases", lambda: [(*case, then)])
    res = C.sweep(
        displays=[d for d in M.DISPLAYS if d.key == "phone"],
        themes=("light",),
        texts=(1, 2),
        kinds={"overlap-200"},
    )
    assert res.errors == []
    assert any("Close" in f.el + f.msg for f in res.findings) is planted


@pytest.mark.parametrize("again", [False, True])
def test_a_browser_that_stops_answering_is_replaced(
    server: Server,  # noqa: F811
    monkeypatch,
    again: bool,
) -> None:
    import threading

    sid, _ = _seed(server)
    sound = M.HOLD_SCROLL
    monkeypatch.setattr(M, "HOLD_SCROLL", "() => new Promise(() => {})")
    if not again:
        threading.Timer(5, lambda: setattr(M, "HOLD_SCROLL", sound)).start()
    res = M.sweep(
        server,
        sid,
        ["/guide"],
        displays=[d for d in M.DISPLAYS if d.key == "app"],
        themes=("light",),
        texts=(1,),
        menus=False,
        probe="1",
        patience=6,
    )
    assert res.errors == (["/guide app: the browser stopped answering twice"] if again else [])
    assert len(res.probes) == (0 if again else 1)


def test_the_page_shots_reach_the_page_end() -> None:
    assert M.screen_tops(780, 780) == [0]
    assert M.screen_tops(780, 10_000)[-1] == 10_000 - 780
    tops = M.screen_tops(780, 30_000)
    assert len(tops) > 8 and tops[-1] + 780 == 30_000
    assert all(b - a <= 780 for a, b in zip(tops, tops[1:], strict=False))
    with pytest.raises(ValueError):
        M.screen_tops(100, 100_000, most=50)


def test_the_stacks_view_leaves_no_hole_and_breaks_no_word(server: Server) -> None:  # noqa: F811
    if _chromium_path() == "missing":
        pytest.skip("no Chromium available for Playwright")
    sid, _pending = _seed(server)
    server.app.state.gateway.decks.archidekt_budget.per_window = 100_000
    displays = [d for d in M.DISPLAYS if d.key in ("app", "fold-600", "fold-884", "tablet", "laptop")]
    res = M.sweep(
        server,
        sid,
        ["/decks/42?view=stacks"],
        displays=displays,
        themes=("light",),
        texts=(1, 2),
        kinds={"mid-word", "hole"},
        menus=False,
    )
    lines = [f.line() for f in res.findings]
    assert res.errors == [], "\n".join(res.errors[:20])
    assert lines == [], "\n".join(lines)


FIXTURE = """
<!doctype html><html><head><meta name=viewport content='width=device-width'>
<style>body{margin:0;background:#fff;color:#111;font:16px sans-serif} main{display:block}
.grid{display:grid;grid-template-columns:420px 420px;gap:16px}
.p{background:#eee;border-radius:8px}
.row{display:flex;flex-wrap:wrap;gap:8px;width:300px}
.row button{width:90px;height:44px}
a.blue{color:#1d55b3} .faint{color:#bbb}
</style></head><body><main>
<div class=grid><div class=p style='height:120px'>A</div><div class=p style='height:400px'>B</div></div>
<div class=row><button>One</button><button>Two</button><button>Three</button><button>More</button></div>
<p><a class=blue href='#'>a blue link</a> <span class=faint>faint words</span> Total: $12.5 1 cards</p>
<input name=cardnumber placeholder='Card name'>
<p><button style='all:revert'>Plain</button>
<a href='#' class=btn style='display:inline-block;width:24px;height:24px'>x</a></p>
<div style='display:flex;width:300px;font-size:20px'><span style='flex:0 1 70px;min-width:0;
overflow-wrap:anywhere'>Cultivating</span><span style='flex:1'></span></div>
<div style='width:1400px;height:2px'></div>
<div style='width:860px'><div><button style='width:400px'>Sign out</button></div></div>
<style>.chip{display:inline-block;min-height:44px;border-radius:16px;background:#ddd}</style>
<p><span class=chip>Legacy</span></p>
<div style='height:30px;overflow:hidden;line-height:20px'>one<br>two<br>three<br>four</div>
<nav class=hubseg style='display:flex;flex-wrap:wrap;width:70px'><a>One</a><a>Two</a><a>Three</a></nav>
<div class=yrow style='width:200px'><span class=lbl style='display:block'>Label</span>
<span class=ch style='display:block'>&gt;</span></div>
<a href='/install?for=android'>Android app</a>
<ul><li style='width:600px'><span style='display:block;width:100px;white-space:nowrap;overflow:hidden;
text-overflow:ellipsis'>A very long name that is cut short here</span></li></ul>
<p><button disabled>Undo</button> <button>Redo</button></p>
</main><header class=topbar><nav class=site style='display:flex;flex-wrap:wrap;width:60px'>
<a>Home</a><a>Decks</a></nav></header></body></html>
"""


def test_the_checks_find_each_kind_of_problem() -> None:
    from playwright.sync_api import sync_playwright

    exe = _chromium_path()
    if exe == "missing":
        pytest.skip("no Chromium available for Playwright")
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=exe, args=["--no-sandbox"])
        page = browser.new_page(viewport={"width": 1280, "height": 900})
        page.set_content(FIXTURE)
        kinds = {f["kind"] for f in page.evaluate(M.CHECKS, {"touch": True, "text": 1, "app": True})}
        browser.close()
    for kind in (
        "off-centre",
        "hole",
        "stranded",
        "link-blue",
        "contrast",
        "raw-value",
        "plural",
        "payment-autofill",
        "unstyled",
        "target",
        "mid-word",
        "overflow",
        "loose-button",
        "tall-chip",
        "clipped",
        "no-h1",
        "seg-wrap",
        "row-trail",
        "topbar-rows",
        "android-in-app",
        "cut-short",
        "disabled-no-reason",
    ):
        assert kind in kinds, (kind, kinds)


@pytest.mark.parametrize("path", ["/search?name=a", "/cards?q=s", "/decks?q=a"])
def test_a_filter_sheets_foot_never_covers_its_last_control(server: Server, path: str) -> None:  # noqa: F811
    import re

    from playwright.sync_api import sync_playwright

    from .test_editor_browser import PNG
    from .waits import redrawn

    exe = _chromium_path()
    if exe == "missing":
        pytest.skip("no Chromium available for Playwright")
    sid, _pending = _seed(server)
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=exe, args=["--no-sandbox"])
        ctx = browser.new_context(viewport={"width": 320, "height": 640}, has_touch=True, is_mobile=True)
        ctx.add_cookies([{"name": "mtg_session", "value": sid, "url": server.base}])
        ctx.route(re.compile(r"https://cards\.scryfall\.io/.*"), lambda r: r.fulfill(status=200, body=PNG))
        page = ctx.new_page()
        open_page(page, f"{server.base}{path}")
        page.evaluate(M.TEXT_200)
        page.locator(".sp-open").first.click()
        page.locator(".sp-filters.open").wait_for(state="visible")
        redrawn(page)
        page.wait_for_function(
            "() => { const s = document.querySelector('.sp-filters.open');"
            " const f = s.querySelector('.sp-sheet-foot');"
            " return parseFloat(getComputedStyle(s).paddingBottom) >= f.getBoundingClientRect().height; }",
            timeout=5_000,
        )
        gap = page.evaluate(
            "() => { const s = document.querySelector('.sp-filters.open'); s.scrollTop = s.scrollHeight;"
            " const f = s.querySelector('.sp-sheet-foot').getBoundingClientRect();"
            " const c = [...s.querySelectorAll('button, input, select, summary, .sizeseg')]"
            "   .filter(e => !e.closest('.sp-sheet-foot, .sp-sheet-head')"
            "     && e.checkVisibility({visibilityProperty: true})"
            "     && !(() => { for (let a = e.parentElement; a && a !== s; a = a.parentElement) {"
            "       if (/(hidden|clip|auto|scroll)/.test(getComputedStyle(a).overflowY)) {"
            "         const r = a.getBoundingClientRect(), b = e.getBoundingClientRect();"
            "         if (b.top >= r.bottom || b.bottom <= r.top) return true; } } return false; })())"
            "   .map(e => e.getBoundingClientRect().bottom);"
            " return f.top - Math.max(...c); }"
        )
        browser.close()
    assert gap >= 0, f"the sheet's last control is {-gap:.0f} px under its foot"


PLACEHOLDERS = """
<!doctype html><html><head><meta name=viewport content='width=device-width'>
<style>body{margin:0;background:#fff;color:#111;font:16px sans-serif} .c{display:inline-block}</style>
</head><body><main>
<p>Newest backup: off (MTG_BACKUP_COPY_DIR not set)</p>
<ul><li>Sol Ring <span>unknown</span></li><li>Arcane Signet <span>unknown</span></li></ul>
<p><span class=c hidden>Est unknown</span></p>
</main></body></html>
"""


def test_the_raw_value_check_finds_placeholders_and_setting_names() -> None:
    from playwright.sync_api import sync_playwright

    exe = _chromium_path()
    if exe == "missing":
        pytest.skip("no Chromium available for Playwright")
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=exe, args=["--no-sandbox"])
        page = browser.new_page(viewport={"width": 1280, "height": 900})
        page.set_content(PLACEHOLDERS)
        found = page.evaluate(M.CHECKS, {"touch": False, "text": 1})
        msgs = [f["msg"] for f in found if f["kind"] == "raw-value"]
        browser.close()
    assert any("MTG_BACKUP_COPY_DIR" in m for m in msgs), msgs
    assert any('"unknown" shown 2 times' in m for m in msgs), msgs
    assert any("marked hidden but drawn" in m for m in msgs), msgs


MENU_FIXTURE = """
<!doctype html><html><head><meta name=viewport content='width=device-width'>
<style>body{margin:0;font:16px sans-serif} main{display:block;padding:40px 200px}
details{position:relative;margin:0 0 60px} summary{list-style:none;width:80px;height:44px}
.menu{position:absolute;background:#eee;width:220px;display:flex;flex-direction:column}
.menu a{display:flex;gap:8px;min-height:40px;padding:0 16px;align-items:center;color:#111}
#wide{display:block;width:700px} #wide .menu{right:0;top:48px}
#far .menu{left:0;top:110px}
#over .menu{left:0;top:0}
#off{width:80px} #off .menu{right:150px;top:48px}
#ragged .menu{left:0;top:48px} #ragged a.ind{padding-left:40px}
</style></head><body><main>
<details class='dd wide' id=wide><summary>Wide</summary><div class=menu><a>One</a><a>Two</a></div></details>
<details class='dd far' id=far><summary>Far</summary><div class=menu><a>One</a><a>Two</a></div></details>
<details class='dd over' id=over><summary>Over</summary><div class=menu><a>One</a><a>Two</a></div></details>
<details class='dd off' id=off><summary>Off</summary><div class=menu><a>One</a><a>Two</a></div></details>
<details class='dd ragged' id=ragged><summary>Ragged</summary>
<div class=menu><a>One</a><a class=ind>Two</a></div></details>
<button aria-haspopup=menu style='width:80px;height:44px'>Dead</button>
</main></body></html>
"""


def test_the_menu_pass_finds_each_kind_of_misplaced_menu() -> None:
    from playwright.sync_api import sync_playwright

    exe = _chromium_path()
    if exe == "missing":
        pytest.skip("no Chromium available for Playwright")
    res = M.Sweep()
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=exe, args=["--no-sandbox"])
        page = browser.new_page(viewport={"width": 1280, "height": 900})
        page.set_content(MENU_FIXTURE)
        laptop = next(d for d in M.DISPLAYS if d.key == "laptop")
        M._menu_pass(page, "fixture", laptop, "light", 1, res, None, None)
        browser.close()
    got = {(f.kind, f.el.split()[0]) for f in res.findings}
    for want in (
        ("menu-misaligned", "summary"),
        ("menu-detached", "summary"),
        ("menu-covers", "summary"),
        ("menu-clip", "summary"),
        ("menu-items", "summary"),
        ("menu-none", "button"),
    ):
        assert want in got, (want, sorted(got))
    assert res.errors == []


LEFT_HUG = """
<!doctype html><html><head><meta name=viewport content='width=device-width'>
<style>body{margin:0;font:16px sans-serif;background:#fff;color:#111}
nav.rail{position:fixed;left:0;top:0;bottom:0;width:80px;background:#333}
main{margin-left:80px;padding:0 14px} h1{margin:16px 0}
.col{max-width:560px;margin:0} .card{background:#eee;border-radius:8px;padding:12px;margin:0 0 12px}
</style></head><body><nav class=rail></nav><main><h1>Assistants</h1>
<div class=col><div class=card>Default for new assistants</div><div class=card>Claude</div>
<p>How much each assistant may change on Archidekt without asking you first.</p></div>
</main></body></html>
"""


@pytest.mark.parametrize("text", [1, 2])
@pytest.mark.parametrize("width", [800, 984])
def test_off_centre_sees_a_column_at_the_left_under_a_full_width_heading(width: int, text: int) -> None:
    from playwright.sync_api import sync_playwright

    exe = _chromium_path()
    if exe == "missing":
        pytest.skip("no Chromium available for Playwright")
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=exe, args=["--no-sandbox"])
        page = browser.new_page(viewport={"width": width, "height": 900})
        page.set_content(LEFT_HUG)
        kinds = {f["kind"] for f in page.evaluate(M.CHECKS, {"touch": True, "text": text})}
        browser.close()
    assert "off-centre" in kinds, kinds


CONTROL_ROW = """
<!doctype html><html><head><meta name=viewport content='width=device-width'>
<style>body{margin:0;font:28px sans-serif;background:#fff;color:#111}
main{max-width:900px;margin:0 auto;padding:0 16px}
.row{display:flex;gap:12px} .row > *{min-width:240px;min-height:44px;background:#eee;border:1px solid #999}
</style></head><body><main><h1>Cover image</h1>
<div class=row><button>Automatic (Archidekt picks)</button><button class=btn>Set cover</button></div>
</main></body></html>
"""


@pytest.mark.parametrize("text", [1, 2])
def test_off_centre_leaves_a_row_of_controls_at_the_left(text: int) -> None:
    from playwright.sync_api import sync_playwright

    exe = _chromium_path()
    if exe == "missing":
        pytest.skip("no Chromium available for Playwright")
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=exe, args=["--no-sandbox"])
        page = browser.new_page(viewport={"width": 1280, "height": 900})
        page.set_content(CONTROL_ROW)
        found = page.evaluate(M.CHECKS, {"touch": False, "text": text})
        found = [f for f in found if f["kind"] == "off-centre"]
        browser.close()
    assert not found, found


PANELS_AND_A_BUTTON = """
<!doctype html><html><head><meta name=viewport content='width=device-width'>
<style>body{margin:0;font:16px sans-serif;background:#fff;color:#111}
main{max-width:1000px;margin:0 auto;padding:0 16px}
.row{display:flex;gap:12px} .panel{width:260px;height:160px;background:#eee;border-radius:8px}
.row > button{width:220px;min-height:44px;background:#ddd;border:1px solid #999}
</style></head><body><main><h1>Stats</h1>
<div class=row><div class=panel>Entries</div><div class=panel>Value</div><button>Refresh</button></div>
</main></body></html>
"""


def test_off_centre_still_sees_lopsided_panels_beside_a_button() -> None:
    from playwright.sync_api import sync_playwright

    exe = _chromium_path()
    if exe == "missing":
        pytest.skip("no Chromium available for Playwright")
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=exe, args=["--no-sandbox"])
        page = browser.new_page(viewport={"width": 1280, "height": 900})
        page.set_content(PANELS_AND_A_BUTTON)
        found = page.evaluate(M.CHECKS, {"touch": False, "text": 1})
        browser.close()
    assert any(f["kind"] == "off-centre" and "panels" in f["msg"] for f in found), found


def test_stranded_sees_a_lone_control_pushed_to_the_far_side() -> None:
    from playwright.sync_api import sync_playwright

    exe = _chromium_path()
    if exe == "missing":
        pytest.skip("no Chromium available for Playwright")
    lone = (
        "<main style='width:1000px'><h1>Alerts</h1><div style='display:flex;justify-content:flex-end'>"
        "<a class='btn' href='/s' style='border:1px solid #888;padding:8px'>Settings</a></div>"
        "<p>What needs you.</p></main>"
    )
    shared = (
        "<main style='width:1000px'><div style='display:flex;justify-content:space-between'>"
        "<h1>Alerts</h1><a class='btn' href='/s' style='border:1px solid #888;padding:8px'>Settings</a>"
        "</div><p>What needs you.</p></main>"
    )
    found = {}
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=exe, args=["--no-sandbox"])
        page = browser.new_page(viewport={"width": 1280, "height": 900})
        for key, html in (("lone", lone), ("shared", shared)):
            page.set_content(html)
            found[key] = [
                f["msg"]
                for f in page.evaluate(M.CHECKS, {"touch": False, "text": 1, "app": False})
                if f["kind"] == "stranded"
            ]
        browser.close()
    assert any("far side" in m for m in found["lone"]), found
    assert not any("far side" in m for m in found["shared"]), found


FIXTURE_P2 = """
<!doctype html><html><head><meta name=viewport content='width=device-width'>
<style>body{margin:0;background:#fff;color:#111;font:16px sans-serif}
.tb{display:grid;grid-template-columns:repeat(5,150px);gap:8px;width:800px}
.tb .f{grid-row:1} .tb .f.flt{grid-column:4 / 6;grid-row:2}
.ui-table .tr{display:grid;grid-template-columns:1fr 6rem} .ui-table .sm-hide{display:none}
.ygrp .rows .yrow{display:flex;align-items:center;gap:8px;width:360px}
.ygrp .rows .yrow.big svg{width:30px;height:30px} .ygrp .rows .yrow svg{width:20px;height:20px}
.ur{display:flex;flex-wrap:wrap;gap:8px} .ur button{height:44px;width:calc(50% - 4px)}
.ur button.w{width:100%}
</style></head><body><main>
<div class=tb><div class=f><label>View</label><select><option>Text</option></select></div>
<div class=f><label>Group</label><select><option>Type</option></select></div>
<div class=f><label>Sort</label><select><option>Name</option></select></div>
<div class='f flt'><label>Filter</label><input></div></div>
<div class=ui-table><div class=tr><span class=title>Sol Ring</span>
<span class=sm-hide>45 calls</span></div></div>
<div class=ygrp><div class=rows>
<a class='yrow big'><svg class=i viewBox='0 0 1 1'></svg><span class=lbl>Account</span></a>
<a class=yrow><svg class=i viewBox='0 0 1 1'></svg><span class=lbl>Lists</span></a></div></div>
<div class=ur><button class=w>One</button><button>Two</button><button>Three</button>
<button class=w>Four</button></div>
</main></body></html>
"""


def test_the_pass2_checks_find_what_they_are_for() -> None:
    from playwright.sync_api import sync_playwright

    exe = _chromium_path()
    if exe == "missing":
        pytest.skip("no Chromium available for Playwright")
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=exe, args=["--no-sandbox"])
        page = browser.new_page(viewport={"width": 1280, "height": 900})
        page.set_content(FIXTURE_P2)
        kinds = {f["kind"] for f in page.evaluate(M.CHECKS, {"touch": False, "text": 1, "app": False})}
        browser.close()
    for kind in ("row-hole", "column-lost", "row-mixed", "uneven-lines"):
        assert kind in kinds, (kind, kinds)


FIXTURE_P4 = """
<!doctype html><html><head><meta name=viewport content='width=device-width'>
<style>body{margin:0;background:#fff;color:#111;font:14px sans-serif}
svg.i{width:20px;height:20px} .fixed{height:44px;padding:0 8px}
select{appearance:none;background-image:url(data:image/gif;base64,R0lGODlhAQABAAAAACw=);
  background-size:10px 6px;
  background-repeat:no-repeat;padding-right:2rem;height:auto}
.rows .row{display:flex;gap:8px;width:600px}
.tabbar{position:fixed;left:0;top:0;display:flex;flex-direction:column;width:80px}
.tabbar a{position:relative;display:block;height:90px}
.tabbar a::before{content:'';position:absolute;top:0;left:12px;width:56px;height:20px}
.tabbar a svg{display:block;margin:40px auto 0;width:24px;height:24px}
.topbar nav.site{display:flex} .navmore{display:block}
.ui-chips{display:flex;flex-wrap:wrap;gap:6px;width:120px} .ui-chips a{padding:4px 10px;background:#eee}
.ui-seg{display:flex;width:600px;height:30px} .ui-seg button{flex:1}
</style></head><body><header class=topbar><nav class=site><a>Home</a>
<details class=navmore><summary>More</summary></details></nav></header>
<nav class=tabbar><a aria-current=page><svg viewBox='0 0 1 1'></svg><span class=lbl>Decks</span></a></nav>
<main style='margin-left:100px'>
<div style='display:flex;width:300px;font-size:20px'><span style='flex:0 1 70px;min-width:0;
overflow-wrap:anywhere'>Cultivating</span><span style='flex:1'></span></div>
<textarea readonly style='width:480px;word-break:break-all;font:14px
monospace'>Paste this http://127.0.0.1:47361/mcp</textarea>
<p><svg class=i viewBox='0 0 1 1'><rect width=1 height=1></rect></svg>
<button class=fixed>Go</button> <select><option>Any format</option></select></p>
<div class=rows><div class=row id=la><span>Sample deck</span><a href='#' class=btn>Open</a></div></div>
<div style='display:flex;width:600px'><span style='width:60px'>Cards added to the binder</span></div>
<div style='overflow-x:auto;width:200px'><div class=curve style='display:flex;width:400px;
align-items:flex-end'>
<div class=bar style='width:40px;height:50px;background:#888'></div><div class=bar style='width:40px;
height:60px;background:#888'></div>
<div class=bar style='width:40px;height:30px;background:#888'></div><div class=bar style='width:40px;
height:20px;background:#888'></div>
<div class=bar style='width:40px;height:70px;background:#888'></div><div class=bar style='width:40px;
height:40px;background:#888'></div>
</div></div>
<div role=dialog style='position:relative;height:300px;display:flex;
flex-direction:column'><h2>Add a package</h2>
<div class=body style='overflow:auto;height:40px'><label for=pf>Name</label><input id=pf
style='height:44px'><input></div></div>
<nav class=ui-chips><a>Mine</a><a>Followed</a><a>All</a><a>Packages</a></nav>
<div class=ui-seg><button>Grid</button><button>List</button></div>
<div style='width:800px'><div style='display:inline-flex;gap:8px;
margin-left:220px'><button>Copy</button><button>Close</button></div></div>
<p><a href='#' class=btn style='display:inline-block;width:44px;height:36px'>-</a></p>
</main></body></html>
"""


def test_the_pass4_checks_find_what_they_are_for() -> None:
    from playwright.sync_api import sync_playwright

    exe = _chromium_path()
    if exe == "missing":
        pytest.skip("no Chromium available for Playwright")
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=exe, args=["--no-sandbox"])
        page = browser.new_page(viewport={"width": 1280, "height": 900})
        page.set_content(FIXTURE_P4)
        page.evaluate(M.GROW_MARK)
        page.evaluate(M.TEXT_SCALE, 2)
        page.evaluate("document.querySelector('#la a').style.display = 'none'")
        found = page.evaluate(M.CHECKS, {"touch": False, "text": 2, "app": False})
        browser.close()
    kinds = {f["kind"] for f in found}
    for kind in (
        "mid-word",
        "no-grow",
        "lost-action",
        "squeezed-text",
        "chart-cut",
        "sheet-body",
        "rail-pill",
        "topbar-more",
        "chip-wrap",
        "seg-width",
        "off-centre-group",
        "target",
    ):
        assert kind in kinds, (kind, sorted(kinds))
    msgs = " ".join(f["el"] + " " + f["msg"] for f in found if f["kind"] == "mid-word")
    assert "textarea" in msgs and "Cultivating" in msgs, msgs
    grew = " ".join(f["msg"] for f in found if f["kind"] == "no-grow")
    assert "chevron" in grew and "height" in grew, grew


DOTTED = """<!doctype html><html><body style='margin:0;font:16px monospace'><main>
<div style='display:flex;width:{room}px'><span style='display:inline-flex;max-width:100%'>
<{tag} style='width:40px;height:16px;{style}'></{tag}>
<span style='width:{word}px'>tag-name-long</span>
</span></div></main></body></html>"""


DOT = "flex:none;background:red"


@pytest.mark.parametrize(
    ("room", "tag", "style", "found"),
    [
        (150, "i", DOT, False),
        (400, "i", DOT, True),
        (400, "i", DOT + ";margin-left:auto;order:2", True),
        (190, "img", DOT, True),
        (150, "i", DOT + ";position:fixed", True),
        (190, "span", DOT + "'><img style='width:40px;height:16px", True),
        (150, "i", DOT + ";margin-right:-2px", False),
    ],
)
def test_a_word_beside_a_dot_is_measured_in_the_room_the_dot_leaves(
    room: int, tag: str, style: str, found: bool
) -> None:
    from playwright.sync_api import sync_playwright

    exe = _chromium_path()
    if exe == "missing":
        pytest.skip("no Chromium available for Playwright")
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=exe, args=["--no-sandbox"])
        page = browser.new_page(viewport={"width": 600, "height": 400})
        page.set_content(DOTTED.format(room=room, word=100, tag=tag, style=style))
        got = page.evaluate(M.CHECKS, {"touch": False, "text": 1, "app": False})
        browser.close()
    assert ("mid-word" in {f["kind"] for f in got}) is found, got


FIXTURE_ANSWERS = """
<!doctype html><html><head><meta name=viewport content='width=device-width'>
<style>body{margin:0;background:#fff;color:#111;font:16px sans-serif}
.ui-cap{display:inline-block;padding:4px 10px;background:#ddd;border-radius:18px}
.switch .track{display:inline-block;width:40px;height:20px;border-radius:20px;background:#c1c1c1;
  position:relative}
.switch .track::after{content:'';position:absolute;top:1px;left:1px;width:18px;height:18px;
  border-radius:50%;background:#fff}
.switch input{position:absolute;opacity:0}
input.faint{appearance:none;width:20px;height:20px;border:1px solid #e8e8e8;background:#fff}
</style></head><body><main>
<p id=lone>Pick the cards you want to keep from the deck and press keep.</p>
<p>Your deck has no notes yet. <a class=ui-cap href='#'>Add one</a> when you are ready.</p>
<form style='display:flex;width:600px'><input name=n><button>Save</button><span style='flex:1'></span></form>
<label class=switch><input type=checkbox><span class=track></span> Notify me</label>
<label><input type=checkbox class=faint> Keep</label>
</main></body></html>
"""


def test_the_answer_checks_find_what_they_are_for() -> None:
    from playwright.sync_api import sync_playwright

    exe = _chromium_path()
    if exe == "missing":
        pytest.skip("no Chromium available for Playwright")
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=exe, args=["--no-sandbox"])
        page = browser.new_page(viewport={"width": 1280, "height": 900})
        page.set_content(FIXTURE_ANSWERS)
        page.evaluate(
            "() => { const p = document.getElementById('lone'), t = p.firstChild, s = t.nodeValue;"
            " const r = document.createRange(); r.setStart(t, 0); r.setEnd(t, s.lastIndexOf(' '));"
            " p.style.width = Math.ceil(r.getBoundingClientRect().width) + 2 + 'px'; }"
        )
        found = page.evaluate(M.CHECKS, {"touch": False, "text": 1, "app": False})
        browser.close()
    kinds = {f["kind"] for f in found}
    for kind in ("lone-word", "cap-in-text", "save-left", "ctl-contrast"):
        assert kind in kinds, (kind, sorted(kinds))
    contrast = " ".join(f["el"] + " " + f["msg"] for f in found if f["kind"] == "ctl-contrast")
    assert "track" in contrast and "faint" in contrast, contrast


def test_two_menus_that_read_the_same_are_both_tried_when_different_code_opens_them(
    server: Server,  # noqa: F811
) -> None:
    from . import ui_popups as U

    if _chromium_path() == "missing":
        pytest.skip("no Chromium available for Playwright")
    with U.pictured(server):
        sid, _ = _seed(server)
        U.furnish(server)
        pages = ["/watchlist", "/binder?list=Friday Night Magic wants"]
        phone = [d for d in M.DISPLAYS if d.key == "app"]
        res = U.sweep(server, sid, pages, displays=phone, themes=("light",), modes=U.MODES[:1])
    assert res.errors == []
    assert {"w-rename", "w-delete", "bn-rename", "bn-delete"} <= {
        row["id"] for row in res.popups if " > " in row["path"]
    }
