from __future__ import annotations

import html
import re
from pathlib import Path

import pytest

from mtg_gateway import decks, guide, modes, watchlist_page
from mtg_gateway.collection import MAX_IMPORT_ROWS
from mtg_gateway.config import MANAGED_SETTINGS

DOCS = Path(__file__).resolve().parents[1] / "docs"


def _guide(**more) -> guide.Guide:
    return guide.build(site="Gateway", writes_enabled=True, has_collection=True, watchlists=True, **more)


def _page(g: guide.Guide, sid: str) -> str:
    return guide.relink(g, g.bodies[sid], sid)


def _plain(body: str) -> str:
    return " ".join(html.unescape(re.sub(r"<[^>]+>", "", body)).split())


def _doc(name: str) -> str:
    return " ".join((DOCS / name).read_text("utf-8").split())


def _all(g: guide.Guide) -> str:
    return " ".join(_plain(_page(g, sid)) for sid, *_ in g.topics)


def test_the_guide_names_everything_full_auto_leaves_to_the_member() -> None:
    points = [
        p
        for words, waits in modes.mode_points("full", big_rows=20)
        for p in waits
        if "still wait" in words and not p.startswith("a held change")
    ]
    assert len(points) >= 8
    g = _guide()
    row = next(
        _plain(r)
        for sid, *_ in g.topics
        for r in re.findall(r"<tr.*?</tr>", g.bodies[sid], re.S)
        if "the assistant applies it, except" in _plain(r)
    )
    text = _plain(_page(g, "how-approve"))
    for point in points:
        assert point in row, point
        assert point in text, point


def test_the_table_of_jobs_leaves_a_restore_and_a_new_deck_to_the_member() -> None:
    body = _guide().bodies["ref-assistant"]
    for ask in ("“Make me a new deck”", "“Put my deck back to that snapshot”"):
        row = next(_plain(r) for r in re.findall(r"<tr.*?</tr>", body, re.S) if ask in _plain(r))
        assert row == f"{ask}A proposal only your own press applies, in every approval mode"


def test_the_guide_says_how_long_an_older_deck_list_is_shown() -> None:
    text = _all(_guide())
    assert "quarter of an hour" not in text
    assert f"for {int(decks.DECK_LIST_FRESH)} seconds after Archidekt answered" in text
    assert f"for up to {int(decks.DECK_LIST_STALE // 3600)} hours, the older list is shown" in text


def test_the_guide_and_docs_name_the_real_size_of_an_import() -> None:
    said = f"{MAX_IMPORT_ROWS:,} rows"
    assert f"up to {said} at a time" in _all(_guide())
    for name in ("USING.md", "EXPORT-IMPORT.md"):
        assert said in _doc(name) and not re.search(r"(?<![\d,])100 rows", _doc(name)), name


def test_the_docs_say_when_an_imported_card_joins_an_entry() -> None:
    text = _doc("EXPORT-IMPORT.md")
    assert "whatever its language" not in text
    assert "only when its printing, finish, condition and language all match" in text


def test_the_docs_say_how_many_cards_a_member_may_watch() -> None:
    spec = next(s for k, s in MANAGED_SETTINGS.items() if "watch" in k and "card" in k)
    assert spec.default == 0
    text = _doc("OPERATIONS.md")
    assert "**Cards one member may watch** (no limit unless an admin sets one)" in text
    assert "(5,000)" not in text


def test_the_docs_use_the_words_of_the_watchlist_form() -> None:
    import inspect

    tick = "Use this finish next time, here and in card menus"
    assert tick in inspect.getsource(watchlist_page.boxes_html)
    text = _doc("USING.md")
    assert f"**{tick}**" in text and "Use this finish and alert next time" not in text
    named = text[text.index("- **Watch a card** by name") : text.index("- **Watch a deck** by")]
    for word in watchlist_page.FINISH_WORDS.values():
        assert word in named


def test_every_row_of_the_shortcuts_names_the_arrow_keys_in_one_order() -> None:
    g = _guide()
    pairs = set(re.findall(r"<kbd>([↑↓])</kbd>\s*<kbd>([↑↓])</kbd>", "".join(g.bodies.values())))
    assert pairs == {("↑", "↓")}


def test_the_app_calls_itself_this_app() -> None:
    app, web = _all(_guide(app=True)), _all(_guide())
    assert "download and set-up" in web and "The Android app saves downloads" in web
    assert "download and set-up" not in app and "updates and set-up" in app
    assert "This app saves downloads" in app and "The Android app saves downloads" not in app


def test_no_text_places_the_approval_mode_on_the_account_page_itself() -> None:
    from mtg_gateway import settings_page

    texts = [settings_page.TEXT["approval_mode_default"][1], _doc("CAPABILITIES.md"), _doc("ARCHITECTURE.md")]
    for text in texts:
        assert not re.search(r"mode on their Account page|only on their own Account page", text)
    assert "non-foil" not in _doc("SCANNING.md")


def test_the_guide_says_where_the_approval_mode_is_set() -> None:
    g = _guide()
    page = _page(g, "ref-assistant")
    assert "on <a href='/account/assistants'>Assistants</a> (Account)" in page
    assert "approval mode on the Account page" not in _all(g)


@pytest.mark.parametrize("q", ["deck", "apply", "archidekt", "binder", "foil", "report", "import", "manual"])
def test_a_search_result_shows_a_sentence_never_a_heading_or_loose_pieces(q: str) -> None:
    g = _guide()
    hits = guide.search(g, q)
    assert hits
    for hit in hits:
        body = g.bodies[hit["id"]]
        heads = {_plain(h) for h in re.findall(r"<h[1-6]\b.*?</h[1-6]>", body, re.S)}
        assert hit["snippet"] and hit["snippet"] not in heads, hit
        assert " · " not in hit["snippet"], hit


@pytest.mark.parametrize(
    ("q", "topic", "said"),
    [
        (
            "manual",
            "ref-approval",
            "Low-risk proposal: you press Apply; High-risk proposal: you press Apply;",
        ),
        ("full auto", "ref-approval", "Low-risk proposal: the assistant applies it; High-risk proposal:"),
        ("csv", "ref-formats", "; Comes back in? yes: New deck here"),
        ("deck", "ref-keys", "Deck page. Keys: Tab; What happens: moves through the cards"),
    ],
)
def test_a_table_row_found_by_a_search_keeps_the_names_of_its_columns(q: str, topic: str, said: str) -> None:
    assert said in next(h["snippet"] for h in guide.search(_guide(), q) if h["id"] == topic)


def test_a_search_still_finds_a_topic_by_the_words_of_a_heading() -> None:
    g = _guide()
    for sid, *_ in g.topics:
        for head in re.findall(r"<h[23]\b.*?</h[23]>", g.bodies[sid], re.S):
            word = max(
                re.findall(
                    r"\w+", re.sub(r"<a class='anchor'.*?</a>", "", head).split(">", 1)[1].split("<")[0]
                )
                or ["deck"],
                key=len,
            )
            assert sid in [h["id"] for h in guide.search(g, word)], (sid, word)


def test_no_mark_can_be_torn_off_a_box_of_the_guide() -> None:
    g = _guide()
    for sid, *_ in g.topics:
        page = _page(g, sid)
        assert _plain(page) == _plain(guide.relink(g, g.bodies[sid], sid))
        loose = re.sub(r"<span class='glue[^']*'>.*?</span>", "", page, flags=re.S)
        assert not re.search(r"</(?:code|kbd)>(?:</a>)?[;:,.)]", loose), sid
        assert not re.search(r"\((?:<a\b[^>]*>)?<(?:code|kbd)\b", loose), sid
