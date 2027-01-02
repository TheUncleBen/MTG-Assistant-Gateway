from __future__ import annotations

import html
import re
from pathlib import Path
from types import SimpleNamespace

import pytest

from mtg_gateway import deck_extras, decks, guide, modes, setup_hub, theme

from .test_guide import _guide


def _text(body: str) -> str:
    plain = html.unescape(re.sub(r"<[^>]+>", "", re.sub(r"</(?:td|th|li|p|tr|h\d)>", " ", body)))
    return re.sub(r"[\s\u202f]+", " ", plain)


def _body(topic: str, **facts: object) -> str:
    return guide.topic_body(_guide(**facts), topic)


@pytest.mark.parametrize(
    ("topic", "now", "gone"),
    [
        (
            "ref-assistant",
            "reading card names from photos you send in the chat",
            "reading photos you put in the chat",
        ),
        ("ref-formats", "What you can download, and what can be imported again. What", ""),
        ("ref-approval", "only on the review page (see “Always your own press”).", "press” below"),
        (
            "how-add-cards",
            "Edits made less than 10 minutes apart share one snapshot, taken before the first, and are one "
            "entry in History.",
            "of the last share",
        ),
        ("how-organise", "Your assistant can't rename a folder.", "has no assistant tool"),
        (
            "exp-playtest",
            "A frame on a page of the gateway can't carry your Archidekt sign-in, so Playtest on Archidekt "
            "opens the playtester",
            "a step for nothing",
        ),
        ("exp-playtest", "opens the playtester", "Old links"),
        ("how-scan", "matches it on Scryfall through the gateway.", "as below"),
        ("ref-approval", "the assistant applies it, with exceptions", "(below)"),
    ],
)
def test_a_topic_says_it_in_plain_words(topic: str, now: str, gone: str) -> None:
    text = _text(_body(topic))
    assert now in text and not (gone and gone in text)


def test_a_topic_carries_the_one_picture_of_its_meaning() -> None:
    picture = {sid: ic for *_rest, topics in guide.PARTS for sid, ic, _label in topics}
    assert picture["ref-keys"] == "keyboard" and picture["how-signout"] == "logout"
    assert picture["how-compare"] == "swap" and picture["how-search"] == "search"
    assert not {"report", "layers", "menu", "x", "tag", "bookmark", "eye"} & set(picture.values())
    assert set(picture.values()) <= set(theme.ICONS)


def test_what_always_waits_is_a_list_of_five() -> None:
    body = _body("exp-approvals")
    block = body[body.index("In these cases it waits for your press in every mode") :]
    points = re.findall(r"<li>(.*?)</li>", block[: block.index("</ul>")])
    assert points == list(guide.HELD_CASES) and len(points) == 5


def test_each_approval_mode_has_a_point_of_its_own() -> None:
    body = _body("how-approve")
    block = body[body.index("you can pick an approval mode for") :]
    points = [_text(p) for p in re.findall(r"<li>(.*?)</li>", block[: block.index("</ul>")], re.S)]
    assert len(points) == 4
    for point, mode in zip(points, ("manual", "semi", "auto"), strict=False):
        assert point.startswith(modes.MODE_LABELS[mode])
    assert points[3].startswith("Always waits for your press") and "deleting a deck" in points[3]
    own = ("clearing your binder", modes.LISTS_DELETE_TEXT, modes.LISTS_PREMIER_TEXT, modes.CUSTOM_OUT_TEXT)
    for case in (*own, *guide.HELD_CASES):
        assert case in points[3] and (case not in own or case in modes.MEMBER_ONLY_TEXT)


def test_the_order_of_the_stacks_is_a_point_of_its_own() -> None:
    assert "<li>Stacks come in the order Archidekt's own deck page shows them.</li>" in _body("how-add-cards")


@pytest.mark.parametrize("topic", ["how-add-cards", "tut-first-edit"])
def test_the_example_to_type_is_code(topic: str) -> None:
    body = _body(topic)
    assert "<code>3 sol ring</code> asks for three." in body and "“3 sol ring”" not in body


def test_the_search_page_leads_back_to_the_guide_and_shows_its_name_once() -> None:
    body = guide.search_body(_guide(), "deck")
    head = body[: body.index("<h1")]
    assert "aria-label='You are in'" in head and "href='/guide'" in head
    assert "<label for='guide-q' class='sr-only'>Search the guide</label>" in body
    assert "<label for='guide-q'>Search the guide</label>" in _body("how-approve")


@pytest.mark.parametrize(
    "word", ["card", "syntax", "account", "act", "adds", "archidekt", "assistant", "box"]
)
def test_search_results_stand_in_the_same_order_on_the_website_and_in_the_app(word: str) -> None:
    site, app = ([h["id"] for h in guide.search(_guide(app=a), word)] for a in (False, True))
    both = set(site) & set(app)
    assert [i for i in site if i in both] == [i for i in app if i in both]


@pytest.mark.parametrize("word", ["playtest", "goldfish"])
def test_the_guide_to_do_it_stands_before_the_reason_behind_it(word: str) -> None:
    found = [h["id"] for h in guide.search(_guide(), word)]
    assert found.index("how-playtest") < found.index("exp-playtest")


def test_a_topic_named_after_the_word_still_comes_first() -> None:
    assert guide.search(_guide(), "proposal")[0]["id"] == "how-approve"


def test_the_app_is_told_as_a_person_would_say_it() -> None:
    ctx = setup_hub.Context("https://gw.test", "MTG Assistant Gateway")
    text = " ".join(setup_hub.section("android", ctx).blocks[0].paras)
    assert (
        "It is free, isn't in any app store and needs no account of its own. When you first open it, type "
        "this gateway's address." in text
    )


def _labels(fmt: str | None, size: int) -> list[tuple[str, str]]:
    deck = SimpleNamespace(tags=["Casual"], format=fmt, main_cards=[SimpleNamespace(quantity=size)])
    found = re.findall(r"<span class='([^']*)'[^>]*>(.*?)</span>", deck_extras.check_labels(deck))
    return [(cls, _text(text).strip()) for cls, text in found]


def test_deck_help_names_the_missing_format() -> None:
    tag, unset, size = _labels(None, 100)
    assert unset[1] == "No format set" and "red" in unset[0]
    assert size[1] == "Size: 100 cards (fits a Commander format)" and "green" in size[0]
    _tag, unset, size = _labels(None, 10)
    assert unset[1] == "No format set"
    assert size[1] == "Size: 10 cards (needs 80 to 120 in a Commander format, 50 to 85 in the others)"
    for fmt, count in ((None, 60), ("commander", 100), ("standard", 60)):
        assert [text for _cls, text in _labels(fmt, count)][1:] == [f"Size: {count} cards"]


def test_guide_and_document_say_how_much_one_restore_can_put_back() -> None:
    most = f"One restore can put back up to {decks.MAX_RESTORE_ENTRIES // 2} changed printings"
    text = _text(_body("how-restore"))
    using = " ".join(Path("docs/USING.md").read_text("utf-8").split())
    assert most in text and most in using
    for said in (text, using.replace("**", "")):
        assert "about 8 minutes for 100 cards" in said and "Propose the rest goes on from there" in said


def test_undo_is_told_in_the_words_of_the_pages() -> None:
    text = _text(_body("how-approve"))
    assert "Undo puts the deck back as it was before;" in text and "just before" not in text


def test_the_documents_use_the_words_of_the_boxes_on_help_and_folders() -> None:
    read = {n: " ".join(Path(f"docs/{n}.md").read_text("utf-8").split()) for n in ("CAPABILITIES", "USING")}
    assert "delist)" not in read["CAPABILITIES"] and "edit, delist" not in read["CAPABILITIES"]
    folder = read["USING"][read["USING"].index("Deleting a folder deletes") :]
    assert "History can make a new deck from it" in folder[:600]


def test_the_menu_without_scripts_names_history_as_the_one_with_scripts() -> None:
    plain, scripted = (
        Path(f"src/mtg_gateway/{n}").read_text("utf-8") for n in ("deckpage.py", "static/deck.js")
    )
    assert "History and snapshots" not in plain and "{icon('history')} History</a>" in plain
    assert '"History"' in scripted
