from __future__ import annotations

import time
from collections.abc import Callable, Iterator
from typing import Any

import pytest

from .test_kept_binder_hub_browser import box, boxes, build, chromium, opener, serving, sign_in
from .waits import expect, frame, settled

pytest.importorskip("playwright")

__all__ = ["chromium"]

LONG_MEMBER = "bannerkeeperoftheendlesswatchbeyondthehills"[:40]
NARROW_NAME = "Bannerkeeperofthewatch"
LONG_CARD = "Okiri, Belligerent Bannerkeeper of the Western Marches and the Isles Beyond the Sea"
ROW_OF = ".mm-item[data-card='{}']"


@pytest.fixture(scope="module")
def at(chromium: Any, tmp_path_factory: pytest.TempPathFactory) -> Iterator[Callable[..., Any]]:
    s = build(tmp_path_factory.mktemp("vd00b"))
    for i, name in enumerate(["bram", LONG_MEMBER]):
        s.ark.users[name] = {"password": "pw", "id": 90 + i, "decks": []}
    with serving(s):
        sid = sign_in(s)
        for i, name in enumerate(
            ["Opt", "Asmoranomardicadaistinaculdacar", LONG_CARD, "Sol Ring", "Arcane Signet", "Swamp"]
        ):
            s.db.put_card_model(name.casefold(), name, "{}", "user-1", int(time.time()) - 60 * i)
        yield opener(chromium, s, sid)


def _head(page: Any) -> dict[str, Any]:
    expect(page.locator(".profile .social .note[role=status]")).to_have_count(1)
    frame(page)
    settled(page)
    return {
        "profile": box(page, ".profile"),
        "who": box(page, ".profile .who"),
        "social": box(page, ".profile .social"),
        "buttons": boxes(page, ".profile .social > .btn"),
    }


def test_beside_the_name_the_follow_row_keeps_its_own_size(at: Callable[..., Any]) -> None:
    with at("/users/bram", 1280) as page:
        head = _head(page)
        own = sum(b["w"] for b in head["buttons"])
        assert head["social"]["y"] < head["who"]["b"]
        assert head["social"]["w"] <= own + 24
        assert head["social"]["x"] - head["who"]["r"] <= 16


def test_an_empty_live_note_adds_no_gap_after_the_follow_rows_buttons(at: Callable[..., Any]) -> None:
    with at("/users/bram", 1280) as page:
        head = _head(page)
        assert len(head["buttons"]) == 2
        assert abs(head["buttons"][-1]["r"] - head["profile"]["r"]) <= 1


def test_a_head_too_narrow_for_name_and_buttons_gives_them_a_whole_line(at: Callable[..., Any]) -> None:
    with at(f"/users/{LONG_MEMBER}", 606) as page:
        head = _head(page)
        assert head["social"]["y"] >= head["who"]["b"] - 1
        assert abs(head["social"]["w"] - head["profile"]["w"]) <= 1
        assert abs(head["buttons"][-1]["r"] - head["profile"]["r"]) <= 1
        assert abs(head["buttons"][0]["x"] - head["profile"]["x"]) <= 1


def test_a_name_that_would_break_beside_the_buttons_sends_them_to_their_own_line(
    at: Callable[..., Any],
) -> None:
    with at(f"/users/{LONG_MEMBER}", 1280, zoom=150) as page:
        head = _head(page)
        assert head["profile"]["w"] > 42 * 21
        assert head["social"]["y"] >= head["who"]["b"] - 1


@pytest.mark.parametrize("zoom", [100, 200])
def test_a_long_follow_question_takes_the_chips_width_with_its_buttons_inside_it(
    at: Callable[..., Any], zoom: int
) -> None:
    with at(f"/users/{LONG_MEMBER}", 390, zoom=zoom) as page:
        _head(page)
        page.locator(".profile [data-social=follow]").click()
        settled(page)
        chip = box(page, ".profile .social .confirm")
        question = box(page, ".profile .social .confirm > span")
        answers = boxes(page, ".profile .social .confirm button")
        assert question["w"] >= chip["w"] * 0.85
        assert len(answers) == 2
        for answer in answers:
            assert answer["x"] >= chip["x"] - 0.5 and answer["r"] <= chip["r"] + 0.5
            assert answer["y"] >= question["b"] - 1 and answer["b"] <= chip["b"] + 0.5


def test_the_search_box_stays_20rem_beside_its_heading_and_takes_the_line_when_wrapped(
    at: Callable[..., Any],
) -> None:
    with at("/history/models", 1280) as page:
        heading = box(page, ".mm-top > h2")
        search = box(page, ".mm-search")
        assert search["y"] < heading["b"]
        assert abs(search["w"] - 20 * 14) <= 2
    with at("/history/models", 390, zoom=200) as page:
        top = box(page, ".mm-top")
        search = box(page, ".mm-search")
        assert search["y"] >= box(page, ".mm-top > h2")["b"] - 1
        assert abs(search["w"] - top["w"]) <= 1


def test_every_model_rows_chevron_is_shown_even_on_a_phone_at_200_percent_text(
    at: Callable[..., Any],
) -> None:
    with at("/history/models", 320, zoom=200) as page:
        chevrons = boxes(page, ".mm-sum > .chev")
        assert len(chevrons) == 6
        assert all(c["w"] >= 8 for c in chevrons)


def test_the_fold_chevron_is_level_with_the_row_menu_however_many_lines_the_name_takes(
    at: Callable[..., Any],
) -> None:
    with at("/history/models", 600) as page:
        lines = []
        for card in ("Opt", LONG_CARD):
            row = ROW_OF.format(card)
            assert "wide-word" not in page.locator(row).get_attribute("class")
            chevron = box(page, f"{row} .mm-sum > .chev")
            menu = box(page, f"{row} > .kebab")
            assert abs((chevron["y"] + chevron["b"]) - (menu["y"] + menu["b"])) / 2 <= 1.5, card
            lines.append(box(page, f"{row} .mm-sum .nm")["h"])
        assert lines[1] >= lines[0] * 1.8


def test_a_name_with_no_room_for_its_longest_word_takes_the_whole_row_clear_of_the_menu(
    at: Callable[..., Any],
) -> None:
    with at("/history/models", 320, zoom=200) as page:
        row = ROW_OF.format("Asmoranomardicadaistinaculdacar")
        expect(page.locator(f"{row}.wide-word > .kebab.ww-trail")).to_have_count(1)
        frame(page)
        item = box(page, row)
        assert box(page, f"{row} .mm-sum .nm")["r"] >= item["r"] - 1
        fold = box(page, f"{row} .mm-sum")
        menu = box(page, f"{row} > .kebab")
        assert fold["r"] <= menu["x"] + 0.5 or fold["b"] <= menu["y"] + 0.5 or menu["b"] <= fold["y"] + 0.5
        page.locator(f"{row} .mm-sum .nm").click()
        settled(page)
        body = box(page, f"{row} .mm-body")
        assert body["r"] <= item["r"] + 0.5 and body["w"] >= item["w"] - 1
