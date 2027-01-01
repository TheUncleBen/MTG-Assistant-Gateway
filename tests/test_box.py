from __future__ import annotations

import re
from pathlib import Path

import pytest

from mtg_gateway import menus, theme, ui

STATIC = Path(__file__).parents[1] / "src" / "mtg_gateway" / "static"


def _render(body: str, **kw) -> str:
    return theme.render("T", body, site="S", **kw).body.decode()


def test_a_box_the_page_holds_is_a_hidden_dialog_with_title_x_body_and_actions() -> None:
    out = ui.box(
        "export",
        "Export “Meren”",
        "<form id='f' method='post' action='/decks/42/export'></form>",
        actions=[ui.box_button("Cancel", cancel=True), ui.box_button("Copy", kind="primary", form="f")],
    )
    assert out.startswith(
        "<div class='ui-box mtgbox' id='export' role='dialog' aria-modal='true' "
        "aria-labelledby='export-title' hidden>"
    )
    assert "<div class='bh'><h2 id='export-title'>Export “Meren”</h2>" in out
    assert "<a class='bx' href='#' aria-label='Close' title='Close'>" in out and theme.icon("x") in out
    assert "<div class='body'><form id='f' method='post' action='/decks/42/export'></form></div>" in out
    assert out.endswith(
        "<div class='acts'><button type='button' class='btn-plain' data-cancel>Cancel</button>"
        "<button type='submit' class='primary' form='f'>Copy</button></div></div>"
    )
    assert "data-open" not in out
    wide = ui.box("x", "T", "", wide=True, label="Export the deck")
    assert "class='ui-box mtgbox wide'" in wide and "aria-label='Export the deck'" in wide
    assert "&lt;b&gt;" in ui.box("x", "<b>", "")


def test_an_old_address_draws_the_box_open_with_the_x_pointing_at_the_page() -> None:
    out = ui.box("export", "Export", "<p>x</p>", open=True, close_href="/decks/42")
    assert " hidden" not in out and " data-open>" in out
    assert "<a class='bx' href='/decks/42' aria-label='Close'" in out


def test_the_opener_is_a_real_link_to_the_old_address() -> None:
    a = ui.box_opener("Export…", "/decks/42/export", "export")
    assert a == "<a class='btn btn-plain' href='/decks/42/export' data-box-open='export'>Export…</a>"
    assert ui.box_opener("Delete deck…", "/decks/42/delete", "del", kind="danger").startswith(
        "<a class='btn btn-outline-danger'"
    )
    assert ui.box_open_attr("a'b") == "data-box-open='a&#x27;b'"
    with pytest.raises(KeyError):
        ui.box_opener("x", "/x", "x", kind="purple")


def test_box_buttons_cover_cancel_submit_and_the_solid_red_final_step() -> None:
    assert (
        ui.box_button("Keep it", cancel=True)
        == "<button type='button' class='btn-plain' data-cancel>Keep it</button>"
    )
    assert ui.box_button(
        "Delete this deck", kind="danger-solid", name="action", value="delete", disabled=True
    ) == (
        "<button type='submit' class='danger' name='action' value='delete' disabled>Delete this deck</button>"
    )
    assert ui.box_button("Add", kind="primary", icon_name="plus").startswith(
        "<button type='submit' class='primary'><svg"
    )
    assert "data-gate-off" in ui.box_button("Go", attrs="data-gate-off")


def test_the_box_look_is_rounder_and_softer_than_the_panels_in_both_themes() -> None:
    css = theme.CSS
    assert theme.BOX_CSS in css and ".mtgbox{" not in menus.MENUS_CSS
    assert "--radius-box:14px" in css and "--shadow-box:" in css
    assert (
        "--shadow-box:0 18px 48px rgba(0,0,0,.5)" in css and "--shadow-box:0 18px 48px rgba(0,0,0,.22)" in css
    )
    assert re.search(
        r"\.mtgbox\{[^}]*border-radius:var\(--radius-box\)[^}]*box-shadow:var\(--shadow-box\)", css
    )
    assert "--radius-panel:3px" in css
    assert ".mtgbox-scrim{" in css and "transition:opacity .18s ease-out" in css
    assert ".mtgbox-scrim.in{opacity:1}" in css
    assert ".mtgbox-scrim > .mtgbox{transform:translateY(10px) scale(.98);\n  transition:transform" in css
    assert (
        "@media (prefers-reduced-motion:reduce){\n  .mtgbox-scrim,.mtgbox-scrim > .mtgbox{transition:none}"
        in css
    )
    assert re.search(r"\.mtgbox\{--th:1\.25rem;", css)
    assert re.search(r"\.mtgbox \.bh\{position:relative;\s*min-height:var\(--ctl\)", css)
    assert "--xt:max(0px, calc(var(--tp) + .65 * var(--th) - var(--ctl) / 2))" in css
    assert ".mtgbox :is(.bh,.bxhold) > .bx{position:absolute;top:var(--xt);right:0}" in css
    assert re.search(r"\.mtgbox \.bxhold\{position:sticky;top:0;[^}]*height:0", css)
    assert re.search(
        r'\.mtgbox \.bh::before\{content:"";float:right;width:max\(var\(--ctl-icon\) \+ \.5rem, 2\.4375em\);'
        r"\s*height:max\(var\(--ctl\), var\(--tp\) \+ \.65 \* var\(--th\) \+ var\(--ctl\) / 2\)\}",
        css,
    )
    assert re.search(
        r"\.mtgbox \.bx,\.mtgbox a\.bx,\.printpick \.close\.icon-only\{"
        r"[^}]*width:var\(--ctl-icon\);\s*height:var\(--ctl\);"
        r"min-height:var\(--ctl\);min-width:var\(--ctl\)",
        css,
    )
    assert ".mtgbox[data-locked=true] .bx{display:none}" in css
    assert ".mtgbox .body{flex:1 1 auto;min-height:0;overflow:auto" in css
    assert "html.mtgbox-open,html.mtgbox-open body{overflow:hidden}" in css
    phone = css[css.index("  .mtgbox-scrim{align-items:flex-end") :]
    assert "border-radius:var(--radius-box) var(--radius-box) 0 0" in phone
    assert "padding-bottom:calc(1.25rem + env(safe-area-inset-bottom))" in phone
    assert ".mtgbox-scrim > .mtgbox{transform:translateY(100%)}" in phone
    assert ".ui-box:not(.in-scrim){margin:0 0 1rem;border:1px solid var(--card-border)" in css
    assert ".ui-box:not(.in-scrim) [data-cancel]{display:none}" in css
    assert ".ui-box[hidden]{display:none}" in css


def test_box_js_is_on_every_page_before_the_menus_and_the_page_scripts() -> None:
    for signed_in in (False, True):
        page = _render("<p>x</p>", signed_in=signed_in, csrf="c" if signed_in else None)
        assert "<script src='/static/box.js" in page
        if signed_in:
            assert (
                page.index("/static/box.js")
                < page.index("/static/cardmenu.js")
                < page.index("/static/menus.js")
            )
    js = (STATIC / "box.js").read_text(encoding="utf-8")
    for must in (
        "window.MtgBox = {",
        "openElement: openElement",
        "confirm: confirm",
        "prefers-reduced-motion: reduce",
        'closest("[data-box-open]")',
        '".ui-box[data-open]"',
        "history.replaceState",
        'e.key === "Escape"',
        'e.key !== "Tab"',
        'setAttribute("aria-label", "Close")',
    ):
        assert must in js, must
    cardmenu = (STATIC / "cardmenu.js").read_text(encoding="utf-8")
    assert "function openBox" not in cardmenu and "window.MtgBox = {" not in cardmenu
    assert "window.MtgBox" in (STATIC / "menus.js").read_text(encoding="utf-8")
    assert "e.ctrlKey || e.metaKey || e.shiftKey || e.altKey" in js


def test_the_collaborator_box_quotes_names_and_ends_red_when_removing() -> None:
    js = (STATIC / "menus.js").read_text(encoding="utf-8")
    assert '"Let “" + who + "” edit “" + deck + "” on Archidekt?"' in js
    assert '"Stop “" + who + "” editing “" + deck + "” on Archidekt?"' in js
    assert '"“" + who + "” can no longer change this deck. You can add them again later."' in js
    assert 'adding ? "Add “" + who + "”" : "Remove “" + who + "”", adding ? "primary" : "danger"' in js


def test_a_notice_is_a_tinted_strip_with_a_coloured_left_edge_and_no_border() -> None:
    css = theme.CSS
    base = re.search(r"\n\.notice\{([^}]*)\}", css).group(1)
    assert "border:0;border-left:4px solid var(--text-muted);background:var(--surface-2)" in base
    assert "border-radius:0 var(--radius) var(--radius) 0" in base
    assert "border:1px solid var(--border)" not in base
    for kind, colour in (("error", "red"), ("ok", "green"), ("warn", "orange")):
        rule = re.search(rf"\n\.notice\.{kind}\{{([^}}]*)\}}", css).group(1)
        assert (
            f"border-left-color:var(--{colour});background:var(--{colour}-tint);color:var(--{colour}-text)"
            == rule
        )
    strong = re.search(r"\n\.notice\.strong\{([^}]*)\}", css).group(1)
    assert "border-left:6px solid var(--orange);background:var(--orange-tint)" in strong
    assert "border-width:1px 1px 1px 6px" not in strong
    assert ui.notice("Deck renamed on Archidekt.", "ok", role="status") == (
        "<div class='notice ok' role='status'>Deck renamed on Archidekt.</div>"
    )
    assert ui.notice("Plain") == "<div class='notice'>Plain</div>"
    assert (
        ui.notice("<b>x</b>", "warn", html=True, cls="wide") == "<div class='notice warn wide'><b>x</b></div>"
    )
    assert "&lt;b&gt;" in ui.notice("<b>", "error")
    with pytest.raises(ValueError):
        ui.notice("x", "purple")


def test_the_app_chip_shows_the_full_name_beside_the_connected_app_icon() -> None:
    plug = theme.icon("app")
    claude = "<img class='logo' src='/static/logos/claude.svg' alt='' width='16' height='16'>"
    by_claude = "https://claude.ai/oauth/mcp-oauth-client-metadata"
    assert (
        ui.app_chip("Claude", client_id=by_claude)
        == f"<span class='ui-app'>{claude}<span class='nm'>Claude</span></span>"
    )
    assert ui.app_chip("ChatGPT", client_id="https://chatgpt.com/oauth/c.json").startswith(
        "<span class='ui-app'><span class='logo-box'><img class='logo on-light' src='/static/logos/"
    )
    assert ui.app_chip("Codex").endswith("<span class='nm'>Codex</span></span>")
    assert ui.app_chip("browser") == f"<span class='ui-app'>{plug}<span class='nm'>browser</span></span>"
    assert "<i>" not in ui.app_chip("Claude") and "<i " not in ui.app_chip("Claude")
    assert "&lt;script&gt;" in ui.app_chip("<script>")
    assert (
        ui.app_chip("", unnamed=True)
        == f"<span class='ui-app unnamed'>{plug}<span class='nm'>Unnamed app</span></span>"
    )
    assert ui.app_name(None) == "Unnamed app" and ui.app_name(" Claude ") == "Claude"
    for none in (None, "", "  "):
        out = ui.app_chip(none)
        assert out == "<span class='ui-app none'><span class='sr-only'>No app</span></span>"
    assert "app" in theme.ICONS and "<path" in theme.ICONS["app"] and "fill='#" not in theme.ICONS["app"]
    assert (
        ".ui-app svg.i{width:max(16px,1.1429em);height:max(16px,1.1429em)" in theme.UI_CSS
        and ".ui-app i{" not in theme.UI_CSS
    )
    assert ".ui-app img.logo{width:16px;height:16px" in theme.UI_CSS


def test_the_card_size_control_stays_in_list_views_and_sizes_their_thumbnails() -> None:
    css = theme.CSS
    assert ":has(input[name=view][value=list]:checked) .cardsize{display:none}" not in css
    assert "html[data-card-size=s]{--thumb-scale" not in css
    assert "html[data-card-size=l]{--thumb-scale" not in css
    thumbs = (
        "ul.decklist.list .thumb,.cardlist .pic,ul.colllist .thumb,\n  "
        ".watch-page .w-t .thumb,.erow .thumb,ul.colllist .qc,\n  "
        ".scan ul.items img,.scan ul.items .thumb,.scan ul.items .img-fallback"
    )
    assert f"html[data-card-size=s] :is({thumbs}){{--thumb-scale:.75}}" in css
    assert f"html[data-card-size=l] :is({thumbs}){{--thumb-scale:1.35}}" in css
    for sel in (
        "ul.decklist.list .thumb",
        ".cardlist .pic",
        "ul.colllist .thumb",
        ".watch-page .w-t .thumb",
        ".erow .thumb",
    ):
        assert f"html[data-card-size=s] {sel},html[data-card-size=l] {sel}{{" in css, sel
    assert ui.thumb_size_css(".scan ul.items .thumb", "2.6rem", "3.6rem") == (
        "html[data-card-size=s] .scan ul.items .thumb{--thumb-scale:.75}"
        "html[data-card-size=l] .scan ul.items .thumb{--thumb-scale:1.35}"
        "html[data-card-size] .scan ul.items .thumb{width:calc(2.6rem * var(--thumb-scale,1));"
        "height:calc(3.6rem * var(--thumb-scale,1))}"
    )
    assert ui.thumb_size_css(".x", "3rem") == (
        "html[data-card-size=s] .x{--thumb-scale:.75}html[data-card-size=l] .x{--thumb-scale:1.35}"
        "html[data-card-size] .x{width:calc(3rem * var(--thumb-scale,1))}"
    )


def test_the_card_size_control_helper_is_shared_and_takes_the_toolbars_class() -> None:
    assert ui.card_size_control is theme.card_size_control
    theme.set_card_size("l", "search")
    out = ui.card_size_control(cls="g size cardsize")
    assert out.startswith(
        "<div class='g size cardsize' data-card-size-page='search'>"
        "<span class='lbl' aria-hidden='true'>Card size</span>"
    )
    assert "<span class='sizeseg' role='group' aria-label='Card size'>" in out
    assert (
        "data-card-size-set='l' aria-pressed='true'" in out
        and "data-card-size-set='m' aria-pressed='false'" in out
    )
    assert theme.card_size_control().startswith("<div class='field cardsize' data-card-size-page=")
    theme.set_card_size({"card.size.search": "l"}, "deck")
    assert "data-card-size-set='m' aria-pressed='true'" in theme.card_size_control()
    assert theme.current_card_size("search") == "l"
    theme.set_card_size("m")


def test_page_head_takes_the_pages_actions_and_load_more_is_a_real_link() -> None:
    head = ui.page_head("My decks", "Your decks on Archidekt.", actions_html="<button>New deck</button>")
    assert head == (
        "<div class='ui-head phead'><h1>My decks</h1><p class='ui-sub'>Your decks on Archidekt.</p>"
        "<span class='acts'><button>New deck</button></span></div>"
    )
    assert ui.page_head("Admin") == "<div class='ui-head'><h1>Admin</h1></div>"
    more = ui.load_more("/collection?page=2", shown=25, total=112)
    assert more == (
        "<div class='loadmore'><a class='btn btn-plain' href='/collection?page=2' rel='next' data-load-more>"
        "Load more</a><p class='muted'>25 of 112</p></div><script src='/static/loadmore.js' defer></script>"
    )
    assert (
        ui.load_more("/x", done="That is every card.")
        == "<div class='loadmore'><p class='muted'>That is every card.</p></div>"
    )
    assert ui.button_link("Open", "/d", kind="primary", icon_name="eye").startswith(
        "<a class='btn btn-primary' href='/d'><svg"
    )


def test_no_script_relies_on_has_in_a_selector() -> None:
    static = Path(__file__).resolve().parents[1] / "src" / "mtg_gateway" / "static"
    for js in sorted(static.glob("*.js")):
        assert ":has(" not in js.read_text(encoding="utf-8"), js.name


def _functions(text: str) -> list[str]:
    return re.split(r"\n(?=(?:async )?def )", text)


def test_every_destructive_box_says_keep_it_or_keep_them_not_cancel() -> None:
    root = Path(__file__).resolve().parents[1] / "src" / "mtg_gateway"
    wrong: list[str] = []
    for path in sorted(root.glob("*.py")):
        for fn in _functions(path.read_text()):
            if "col-details" in fn:
                continue
            for danger in re.finditer(r"box_button\([^)]*kind=.danger.", fn):
                before = fn[: danger.start()]
                cancels = re.findall(r"box_button\(\s*\"([^\"]+)\"[^)]*cancel=True", before)
                if cancels and not cancels[-1].startswith("Keep "):
                    wrong.append(f"{path.name}: {cancels[-1]!r} beside {danger.group(0)[:60]}")
    for path in sorted((root / "static").glob("*.js")):
        text = path.read_text()
        for m in re.finditer(r"confirm\(\{", text):
            depth, i = 0, m.end() - 1
            while i < len(text):
                depth += {"{": 1, "}": -1}.get(text[i], 0)
                if depth == 0:
                    break
                i += 1
            block = text[m.start() : i + 1]
            if "danger: true" not in block:
                continue
            line = re.search(r"cancel: (.*?)(?:, [a-z]+:|\n)", block)
            words = re.findall(r"\"([^\"]+)\"", line.group(1)) if line else []
            if not words:
                words = re.findall(r"cancel: \"([^\"]+)\"", text)
            saving = 'ok: "Save anyway"' in block
            if not words or not all(w.startswith("Keep ") or (saving and w == "Don't save") for w in words):
                wrong.append(f"{path.name}: {words or 'no cancel wording'} in {block[:50]!r}")
    assert wrong == [], "\n".join(wrong)
