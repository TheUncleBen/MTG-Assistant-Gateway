from __future__ import annotations

import html
import re
from pathlib import Path

import pytest

from mtg_gateway import (
    actions,
    batch,
    companion,
    guide,
    lists_page,
    modes,
    tool_labels,
    tools_account,
    ui,
)

from .test_fixall_g8_guide import _doc, _guide


def _read(part: str) -> str:
    return " ".join(html.unescape(re.sub(r"<[^>]+>", " ", part)).split())


def test_the_list_of_tool_names_has_one_row_for_each_tool() -> None:
    rows = re.findall(r"<tr role='row'>(.*?)</tr>", _guide().bodies["ref-tools"].split("<tbody")[1], re.S)
    names = [_read(r.split("</td>")[1]) for r in rows]
    assert len(names) == len(set(names))
    social = next(_read(r) for r in rows if "propose_account_action" in r)
    asks = [tool_labels.TOOLS[raw].ask for raw in ("propose_deck_social", "propose_comment")]
    assert all(f"“{ask}”" in social for ask in asks)
    for ask in asks:
        assert "ref-tools" in [h["id"] for h in guide.search(_guide(), ask)]


def test_the_test_report_rows_stand_together_in_the_list_of_tool_names() -> None:
    order = list(tool_labels.TOOLS)
    reports = [
        order.index(n)
        for n in (
            "run_deck_report",
            "list_deck_reports",
            "get_deck_report",
            "play_more_games",
            "propose_delete_report",
        )
    ]
    assert reports == list(range(reports[0], reports[0] + 5))
    assert order.index("remove_card_model") == reports[-1] + 1


def test_each_level_of_risk_has_its_own_paragraph() -> None:
    body = _guide().bodies["ref-approval"]
    for name in ("Low risk", "High risk", "Always your own press", "In every mode"):
        assert f"<p><strong>{name}:</strong>" in body


def test_the_name_of_each_mode_stands_on_its_own_line() -> None:
    body = _guide().bodies["ref-approval"]
    for name in ("Manual</strong> (default)", "Semi-auto</strong>", "Full auto</strong>"):
        assert f"<strong>{name}:<br>" in body
    assert "Full auto: Apply changes" in guide._read("<strong>Full auto</strong>:<br>Apply changes")


def test_two_keys_pressed_together_have_room_and_stay_together() -> None:
    for body in _guide().bodies.values():
        assert "</kbd>+<kbd>" not in body
        assert "<kbd>↑</kbd> <kbd>↓</kbd>" not in body
    assert "<kbd>Shift</kbd>\u202f+\u202f<kbd>F10</kbd>" in _guide().bodies["ref-keys"]


def test_every_place_of_the_searched_word_is_marked() -> None:
    assert guide._marked("Deck here, deck there <b>", "deck") == (
        "<mark>Deck</mark> here, <mark>deck</mark> there &lt;b&gt;"
    )


@pytest.mark.parametrize(
    "text",
    [
        modes.ACCOUNT_ACTIONS_TEXT,
        modes.MEMBER_ONLY_TEXT,
        batch.PURGE_ALONE,
        *(_doc(n) for n in ("CAPABILITIES.md", "OPERATIONS.md", "ONBOARDING.md", "USING.md", "CONNECT.md")),
        "ref-approval",
    ],
)
def test_the_row_of_a_removed_card_is_named_in_words_that_read_right(text: str) -> None:
    words = _read(_guide().bodies.get(text, text))
    assert "removing a removed card" not in words
    assert "the row of a card you removed" in words


def test_the_guide_says_where_the_downloads_of_a_report_are() -> None:
    assert "HTML page (More menu)" in _read(_guide().bodies["how-export"])


def test_signing_in_again_renews_the_access_in_one_unless() -> None:
    for sid in ("tut-connect", "exp-privacy"):
        said = _read(_guide().bodies[sid])
        assert "set otherwise); signing in again renews it." in said
        assert "unless you sign in again" not in said


def test_the_guide_names_no_width_in_pixels() -> None:
    assert "600 px" not in guide.nav_description()
    assert "in the Android app on a wide screen" in guide.nav_description()


def test_the_list_of_pages_has_a_row_for_every_page_the_text_names() -> None:
    body = _guide().bodies["ref-pages"]
    for page, address in (
        ("Forum", "/forum"),
        ("Alerts", "/notifications"),
        ("Lists", "/collection/lists"),
        ("Card models", "/history/models"),
    ):
        assert re.search(rf"<td[^>]*>{page}</td><td[^>]*><code>{address}</code></td>", body), page
    assert "this page" not in body


def test_the_app_never_sends_the_reader_of_the_guide_to_a_browser_for_the_goldfish() -> None:
    app, web = _guide(app=True), _guide()
    assert "all inside the app" in _read(app.bodies["how-playtest"])
    assert "all in your browser" in _read(web.bodies["how-playtest"])
    assert "phone's browser" not in _read(app.bodies["how-playtest"])
    assert "by hand inside the app" in _read(app.bodies["ref-pages"])
    why = _read(app.bodies["exp-playtest"])
    assert "plays the deck inside the app" in why and "opens the playtester in your browser" in why
    assert "own tab" not in why and "phone's browser" not in why
    assert "in its own tab" in _read(web.bodies["exp-playtest"])


def test_the_guides_row_on_lists_names_the_lists_of_the_page() -> None:
    row = _read(_guide().bodies["ref-pages"]).split("/collection/lists")[1].split("/forum")[0].lower()
    for tab in lists_page.TABS:
        assert tab.label.lower() in row, tab
    assert "packages" not in row


def test_a_removed_card_is_named_the_same_way_in_every_text() -> None:
    for mode in modes.MODES:
        assert "removed card's row" not in modes.mode_help(mode)
    assert "deleting the row of a card you removed" in modes.mode_help("manual")
    for part in (actions, companion, tools_account):
        assert "removed card's row" not in Path(part.__file__).read_text("utf-8")


def test_the_docs_send_the_reader_to_assistants_for_the_mode() -> None:
    root = Path(__file__).resolve().parents[1]
    for f in (
        root / "README.md",
        *(root / "docs").glob("*.md"),
        *(root / "plugin").glob("**/*.md"),
        root / "src/mtg_gateway/app.py",
        root / "src/mtg_gateway/gateway_routes.py",
    ):
        for block in re.split(r"\n\s*\n", f.read_text("utf-8")):
            said = " ".join(block.split())
            near = re.search(
                r"\bapproval modes?\b.{0,40}Account page|Account page shows this gateway's", said
            )
            near = near or re.search(
                r"mode on (your|their|the)( own)? Account page|Account page.{0,20}mode", said
            )
            near = near or re.search(
                r"(assistant|chosen)[^.;]{0,30} \(?on their (own )?account page", said, re.I
            )
            assert not near, (f.name, near and near[0])


def test_the_kinds_of_export_are_named_the_same_everywhere() -> None:
    assert "Export (text and files)" in _read(_guide().bodies["how-organise"])


def test_the_answers_of_the_export_table_start_with_a_capital() -> None:
    body = _guide().bodies["ref-formats"]
    answers = re.findall(r"data-label='Comes back in\?'>(\w)", body)
    assert len(answers) == 4 and all(a.isupper() for a in answers)


def test_each_step_of_start_here_begins_with_its_bold_link() -> None:
    steps = re.findall(r"<li><span>(.*?)</span></li>", _guide().bodies["tut-start"], re.S)
    assert len(steps) == 4
    for step in steps:
        assert re.match(r"<a href='[^']+'><strong>[A-Z]", step), step


def test_a_code_word_beside_a_mark_is_glued_to_it_on_the_setup_page_too() -> None:
    from mtg_gateway import setup_hub

    said = setup_hub.inline_html("Name it (`My Gateway`), then open `chatgpt.com`, once.", "https://x.test")
    assert "<span class='glue led shut words'>(<code>My Gateway</code>),</span>" in said
    assert "<span class='glue shut'><code>chatgpt.com</code>,</span>" in said
    assert ui.glue_boxes("a <code>b</code> c") == "a <code>b</code> c"


@pytest.mark.parametrize("path", ["contents", "search"])
def test_the_search_of_the_guide_has_a_way_back_to_the_top(path: str) -> None:
    g = _guide()
    page = guide.contents_body(g, anchors_json="{}") if path == "contents" else guide.search_body(g, "deck")
    assert "class='btn gtop hide' href='#top'" in page
