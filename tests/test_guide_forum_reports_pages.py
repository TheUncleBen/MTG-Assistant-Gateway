from __future__ import annotations

import re

import pytest

from mtg_gateway import forum_page, guide, tool_labels
from mtg_gateway import report_view as rv

from .test_guide import _guide, _page
from .test_report_view import GOLDFISH


def test_the_jobs_table_tells_what_each_job_can_change() -> None:
    words = {raw: guide._does(guide._NOW.get(raw, raw)) for raw in tool_labels.TOOLS}
    for raw in ("confirm_proposal", "undo_proposal", "confirm_waiting"):
        assert words[raw] == "Only your own press on the card does it, in every approval mode"
    for raw in (
        "propose_delete_report",
        "propose_delete_snapshot",
        "propose_delete_scan_session",
        "remove_card_model",
    ):
        assert words[raw] == "Gives you a link; only your own press there deletes it"
    for raw in ("check_deck_changes", "check_new_deck"):
        assert words[raw] == "Checks the plan; saves and changes nothing"
    for raw, said in words.items():
        if raw.startswith(("propose_", "remove_", "confirm_", "undo_", "delete_", "apply_")):
            assert said != "Reads; nothing changes", raw
    assert words["propose_rest"] == guide._does("propose_deck_changes")
    assert words["propose_rest"] != guide._does("get_deck")


def test_the_tool_names_are_names_an_assistant_can_use() -> None:
    body = _guide(watchlists=True).bodies["ref-tools"]
    names = re.findall(r"data-label='Tool name'><code>(\w+)</code>", body)
    assert len(names) == len(tool_labels.TOOLS)
    for old in (
        "propose_deck_social",
        "propose_comment",
        "propose_create_folder",
        "propose_collaborator",
        "propose_deck_help",
        "propose_report",
        "propose_contest_entry",
    ):
        assert old not in names
    assert "propose_account_action" in names


def test_the_guide_promises_what_the_approval_modes_keep() -> None:
    page = _page()
    assert "without a proposal you approve" not in page
    assert page.count("unless you choose another") >= 2


def test_the_guide_names_what_the_pages_show() -> None:
    page = _page()
    for old in (
        "<strong>Connect an AI assistant</strong>",
        "you do it once",
        "<strong>Link</strong>",
        "Compare with another deck…",
        "<strong>Clone</strong>",
        "menu: Details… there",
        "until one is<",
    ):
        assert old not in page, old
    for new in (
        "<strong>Guided setup</strong>",
        "about 40 days",
        "<strong>Link account</strong>",
        "<strong>Compare with…</strong>",
        "<strong>Clone deck</strong>",
        "opens the card's menu; <strong>Details…</strong>",
        "until one is connected",
    ):
        assert new in page, new
    assert not re.search(r"<td>you press</td>|and you press</td>", page)


def test_a_search_result_is_a_whole_sentence_and_none_is_left_out() -> None:
    g = _guide(watchlists=True)
    hits = guide.search(g, "deck")
    assert len(hits) > 20
    for word in ("deck", "archidekt", "proposal", "price"):
        for hit in guide.search(g, word):
            text = hit["snippet"]
            assert not text.startswith("…") and not text.endswith("…"), text
            whole = " ".join(guide._sentences(g.bodies[hit["id"]]))
            assert text in whole
            end = whole.index(text) + len(text)
            assert end == len(whole) or whole[end] == " ", text


def _warnings(names: str, known: dict[str, int]) -> list[str]:
    line = next(x for x in GOLDFISH.splitlines() if "skipped:" in x)
    head = line[: line.index("skipped:") + len("skipped:")]
    text = GOLDFISH.replace(line, f"{head} {names}")
    got = rv.parse_goldfish({"tool": "goldfish_run", "ok": True, "text": text, "quantities": known})
    assert got
    return got["warnings"]


def test_names_with_a_comma_stay_one_name() -> None:
    known = {"Elbrus, the Binding Blade": 1, "Enduring Angel": 1, "Sol Ring": 1}
    lead = "Not found on Scryfall, so the solo test played without them: "
    assert _warnings("Elbrus, the Binding Blade, Enduring Angel", known) == [
        f"{lead}Elbrus, the Binding Blade; Enduring Angel"
    ]
    both = "Elbrus, the Binding Blade // Withengar Unbound, Enduring Angel // Angelic Enforcer"
    assert _warnings(both, known) == [f"{lead}Elbrus, the Binding Blade; Enduring Angel"]
    counted = "1 Elbrus, the Binding Blade // Withengar, the Free, 2 Enduring Angel"
    assert _warnings(counted, known) == [f"{lead}1 Elbrus, the Binding Blade; 2 Enduring Angel"]
    assert _warnings("Some Card, Enduring Angel", known) == [f"{lead}Some Card, Enduring Angel"]


@pytest.mark.parametrize("kind", ["any-color", "creature-producer", "bounce-land", "filter-ignored"])
def test_a_note_about_one_card_does_not_say_they(kind: str) -> None:
    text = rv.SHORTCUT_PUSH[kind][1]
    assert not re.match(r"They\b", text), text


def test_the_reply_box_says_confirm() -> None:
    for text in (forum_page.REPLY_PUBLIC, forum_page.REPLY_PUBLIC_UNNAMED):
        assert text.endswith("An assistant's reply always waits for you to confirm.")
