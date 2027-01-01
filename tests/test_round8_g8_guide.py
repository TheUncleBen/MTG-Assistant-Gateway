from __future__ import annotations

import html
import re

import pytest

from mtg_gateway import deckpage, guide, pages, setup_hub, theme

from .test_guide import _guide


def _text(body: str) -> str:
    plain = html.unescape(re.sub(r"<[^>]+>", "", re.sub(r"</(?:td|th|li|p|tr|h\d)>", " ", body)))
    return re.sub(r"[\s\u202f]+", " ", plain)


def _topic(topic: str, **facts: object) -> str:
    return _text(guide.topic_body(_guide(**facts), topic))


WORDS = (
    ("R60", "how-playtest", "Test and play in a deck's banner holds the tests", ""),
    (
        "R61",
        "ref-assistant",
        "Compare with… on the deck page for people",
        "comparing two versions of a deck in a solo test, reading",
    ),
    (
        "R62",
        "exp-privacy",
        "The gateway makes nothing of yours public by itself.",
        "Nothing of yours is public",
    ),
    (
        "R63",
        "exp-privacy",
        "The activity log keeps its entries until they are a year old.",
        "removes everything above; ",
    ),
    ("R65", "how-collection", "on its card in the chat or on its review page", ""),
    ("R59", "exp-assistant", "depends on your approval mode", "nothing changes until"),
    ("R59", "exp-assistant", "under your approval mode like any other", "a settings change you approve"),
    (
        "R66",
        "ref-assistant",
        "a new deck or a restore always waits for your own press",
        "every write is a proposal",
    ),
    ("R396", "how-layout", "Without the Android app, add this site", "No Android phone?"),
    ("R397", "how-organise", "Deck reports, Compare with…, History and snapshots", "+ New folder"),
    ("R400", "how-signout", "asks first; after you confirm", ""),
    ("R404", "ref-syntax", "New category… or the maybeboard", "New category…."),
    ("R407", "ref-syntax", "Enter, a click or a tap opens", "or a click "),
    ("R410", "tut-first-edit", "tap one, or move with", "Down and Up move"),
    ("R411", "tut-first-sim", "The report shows:", "The report opens: the deck"),
    ("R413", "tut-link", "Account details", "The Account page "),
    ("R423", "exp-privacy", "and, with watchlists on, your binder as last read whole", "two things"),
    ("R426", "how-export", "the Android app saves downloads", ""),
    ("R427", "how-export", "the list of sideboard and maybeboard (Side and maybe)", "the sideboard list"),
    ("R427", "ref-formats", "sideboard and maybeboard list", ""),
    ("R428", "how-compare", "any Archidekt deck link", "any deck link"),
    ("R430", "how-signout", "your connected assistants wait", "AI apps"),
    ("R444", "ref-keys", "undoes the last change saved on the page", ""),
    ("R446", "how-approve", "Then it sends the edit and reads the deck back to confirm.", ""),
    (
        "R452",
        "exp-assistant",
        "On a card only its buttons, such as Apply",
        "Only the Apply and Reject buttons",
    ),
    ("R454", "how-signout", "until you disconnect them under Assistants (Account)", ""),
    ("R454", "exp-privacy", "Delete my data in Account details", ""),
)


@pytest.mark.parametrize(("row", "topic", "now", "gone"), WORDS, ids=[f"{w[0]}-{w[1]}" for w in WORDS])
def test_a_topic_says_what_the_site_does(row: str, topic: str, now: str, gone: str) -> None:
    text = _topic(topic)
    assert now in text, (row, text)
    assert not gone or gone not in text, (row, gone)


def test_the_guide_in_the_app_speaks_of_this_app_and_on_the_website_names_the_android_app() -> None:
    site, app = _guide(), _guide(app=True)
    scan = "how-scan"
    assert "In the Android app Scan cards on the Account page" in _text(guide.topic_body(site, scan))
    inside = _text(guide.topic_body(app, scan))
    assert "Scan cards on the Account page opens the same Scan page" in inside
    assert "In the Android app" not in inside
    assert "this app saves downloads" in _text(guide.topic_body(app, "how-export"))
    assert "here and on the website" in _text(guide.topic_body(app, "how-layout"))


def test_start_here_lists_steps_not_the_tutorials() -> None:
    start = _text(guide.guide_body(site="Gateway", writes_enabled=True, has_collection=True))
    assert "The first time through, go in this order:" in start
    assert "once in Account details" in start and "Then run your first solo test" in start
    assert "take the tutorials in order" not in start


def test_the_pages_table_has_a_row_for_reports() -> None:
    table = guide.topic_body(_guide(), "ref-pages")
    assert "<code>/reports</code>" in table


def test_the_website_guide_never_says_what_you_save_in_the_app() -> None:
    for writes in (True, False):
        page = _text(guide.guide_body(site="Gateway", writes_enabled=writes, has_collection=True))
        assert "what you save in the app" not in page and "what you save here" in page


def test_the_sign_of_the_card_menu_never_stands_alone() -> None:
    g = _guide()
    for sid, *_ in g.topics:
        for m in re.finditer(r"(.)⋮(.)", guide.topic_body(g, sid), re.S):
            assert m.group(1) in "\u00a0>" and m.group(2) in "\u00a0<,", (sid, m.group(0))


def test_a_file_ending_stays_with_the_name_of_its_format() -> None:
    g = _guide()
    for sid in ("how-export", "ref-formats"):
        body = guide.topic_body(g, sid)
        assert not re.search(r"(?:Arena|plain|Archidekt|MTGO)\s*\n? \.(?:txt|dek)", body), sid


def test_the_guide_names_the_entries_of_the_decks_two_menus_as_the_deck_page_does() -> None:
    with open(deckpage.__file__, encoding="utf-8") as f:
        source = f.read()
    more = source[source.index("more_items = []") : source.index("class='dd deckmore'")]
    play = source[source.index("test = [") : source.index("class='dd decktest'")]
    for name in guide.DECK_MENU:
        assert re.search(rf"\}} {re.escape(name)}|\"{re.escape(name)}", more), name
    assert more.count("more_items.append") == len(guide.DECK_MENU)
    for name in guide.PLAY_MENU:
        assert re.search(rf"\}} ?\"?\s*\"?{re.escape(name)}", play), name


def test_the_navigation_text_names_the_rail_for_large_text(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(theme, "WATCHLISTS", True)
    text = guide.nav_description(html_out=False)
    assert "as with large text, the same rail takes their place" in text


def _context(**kw: object) -> setup_hub.Context:
    return setup_hub.Context("https://mtg.example.com", "Gateway", **kw)


def _steps(client: str, **kw: object) -> str:
    ctx = _context(**kw)
    return setup_hub.section_md(setup_hub.section(client, ctx), ctx)


def test_the_setup_pages_use_the_words_of_the_site() -> None:
    assert "decks and binder" in setup_hub.INTRO and "collection" not in setup_hub.INTRO
    assert "sign in through your browser" in _steps("claude") and "sign in in your" not in _steps("claude")
    assert "Press **+**" in _steps("skill") and "Click" not in _steps("skill")


def test_a_gateway_without_an_app_file_gives_two_steps_and_one_address() -> None:
    text = _steps("android")
    assert "use this site like an app:" in text and "This gateway's address:" not in text
    assert "Open this gateway's address in your phone's browser." in text
    assert "add the page to your home screen" in text


def test_the_guide_sets_every_button_name_in_bold() -> None:
    g = _guide()
    for topic, names in (
        ("how-approve", ("Apply", "Reject")),
        ("how-collection", ("Load more",)),
        (
            "how-app",
            ("Scan cards", "Reload", "Open a copied link", "Change gateway", "Check for app updates"),
        ),
    ):
        body = guide.topic_body(g, topic)
        for name in names:
            assert f"<strong>{name}</strong>" in body, (topic, name)
    assert "<strong>This app</strong> on the" in guide.topic_body(g, "how-app")


def test_the_lists_of_asks_put_a_note_outside_the_quotes() -> None:
    for topic in ("ref-assistant", "ref-tools"):
        page = html.unescape(_topic(topic))
        assert "“Undo” (a chat card's button)" in page, topic


def test_reading_the_watchlist_or_prices_is_told_as_reading() -> None:
    for tool in ("list_watchlist", "card_price_history"):
        assert guide._does(tool) == "Reads; nothing changes"
    for tool in ("watch_card", "watch_deck", "unwatch"):
        assert guide._does(tool) == "Your watchlist on this gateway; nothing on Archidekt changes"


def test_the_guide_lists_what_delete_my_data_takes_and_leaves_as_the_box_does() -> None:
    for topic in ("how-signout", "exp-privacy"):
        page = _topic(topic, backup_days=14)
        assert pages.LOG_STAYS in page, topic
        assert "Nightly database backups keep a copy until they age out after 14 days." in page, topic
        assert "Nightly database backups" not in _topic(topic), topic
    assert pages.DELETED_LIST in _topic("how-signout")


def test_the_three_dots_of_a_quoted_label_never_start_a_line() -> None:
    page = guide.topic_body(_guide(), "how-search")
    assert "“Decks with commander\u00a0…”" in page and "“Showing decks led by\u00a0…”" in page


def test_inside_the_app_the_guide_speaks_of_this_app() -> None:
    for topic in ("how-playtest", "ref-pages", "exp-playtest", "tut-start"):
        page = _topic(topic, app=True)
        assert "inside the app" not in page and "in the Android app on a wide" not in page, topic
        assert "in this app" in page, topic


def test_a_signed_in_member_is_not_told_to_sign_in_for_the_skill() -> None:
    for signed_in in (True, False):
        ctx = _context(page=True, signed_in=signed_in)
        said = " ".join(
            s.text
            for b in setup_hub.section("skill", ctx).blocks
            for s in b.steps
            if "Download the skill" in s.text
        )
        assert ("(sign in first)" in said) is not signed_in, said
