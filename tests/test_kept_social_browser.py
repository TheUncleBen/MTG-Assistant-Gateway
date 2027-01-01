from __future__ import annotations

import json
from typing import Any

import pytest

from mtg_gateway import deck_extras, forum_page

from .test_kept_searchpanel_select_browser import WIDE, browser, visit  # noqa: F401
from .waits import frame, page_ready, reload_page

pytest.importorskip("playwright")

JS = ("social.js",)
STYLE = "<link rel='stylesheet' href='/static/deck.css'>"
LONG = "Abcdefghij" * 7


def comment(cid: int, text: str = "Nice deck") -> dict[str, Any]:
    owner = {"id": 100 + cid, "username": f"user{cid}"}
    return {
        "id": cid,
        "text": text,
        "owner": owner,
        "created_at": "2026-01-02T03:04:05Z",
        "points": 0,
        "user_vote": 0,
        "replies": [],
    }


def thread_of(comments: list[dict[str, Any]], *, more: bool = False) -> dict[str, Any]:
    return {"ok": True, "me": 1, "count": len(comments), "comments": comments, "has_more": more}


def banner(name: str = "Sam") -> str:
    return (
        f"{STYLE}<div class='banner'><div class='social' role='group' data-deck='42'>"
        "<button type='button' class='soc' data-social='vote' data-state='0'><b class='n'>1</b>"
        "<span>Like</span></button>"
        f"<button type='button' class='soc' data-social='follow' data-user='7' data-name='{name}' "
        f"data-state='unknown'><span>Follow {name}</span></button></div></div>"
    )


def comments_panel(form: str = "", *, inside: str = "", forum: bool = False) -> str:
    mark = " data-forum='1' data-me-name='alice'" if forum else ""
    form = form or (
        "<form class='newcomment'><textarea name='text'></textarea><div class='replyto' hidden></div>"
        "<button type='submit' class='btn'>Post comment</button></form>"
    )
    return (
        f"<section class='panel comments' id='comments' data-deck='42'{mark}>"
        f"<div class='panel-head'><h2>Comments <span data-count></span></h2></div>{inside}"
        f"<div class='thread' data-src='/social/api/decks/42/comments'></div>{form}</section>"
    )


def not_following(req: Any) -> dict[str, Any]:
    return {"ok": True, "following": False, "self": False}


@pytest.mark.parametrize("button", ["[data-social=vote]", "[data-social=follow]"])
def test_a_button_styled_as_a_block_is_still_gone_while_its_question_is_asked(visit, button: str) -> None:  # noqa: F811
    block = "<style>.social button.soc{display:block}</style>"
    page = visit(block + banner(), scripts=JS, api=not_following)
    page.locator(button).click()
    page.locator(".social .confirm").wait_for()
    assert not page.locator(f".social {button}").is_visible()


def test_a_long_name_wraps_inside_the_question_and_stays_on_the_screen(visit) -> None:  # noqa: F811
    page = visit(banner(LONG), scripts=JS, api=not_following)
    page.locator("[data-social=follow]").click()
    page.locator(".social .confirm").wait_for()
    right = page.evaluate(
        "() => { const r = document.createRange();"
        " r.selectNodeContents(document.querySelector('.social .confirm'));"
        " const walk = document.createTreeWalker(document.querySelector('.social .confirm'), 4);"
        " const n = walk.nextNode(); r.selectNodeContents(n);"
        " return Math.max(...[...r.getClientRects()].map(b => b.right)); }"
    )
    assert right <= 390, right


def test_a_long_name_starts_beside_the_word_follow(visit) -> None:  # noqa: F811
    page = visit(banner("Planeswalker_Archivist_of_the_Dominarian_Library"), scripts=JS, api=not_following)
    page.wait_for_function("() => document.querySelector('[data-social=follow]').ariaPressed === 'false'")
    tops = page.evaluate(
        "() => { const s = document.querySelector('[data-social=follow] > span');"
        " return [...s.childNodes].filter(n => n.nodeType === 3 || n.firstChild).slice(0, 2).map(n => {"
        " const r = document.createRange(); r.selectNodeContents(n);"
        " const w = [...r.getClientRects()].filter(x => x.width > 1)[0]; return w.top; }); }"
    )
    assert abs(tops[0] - tops[1]) < 4, tops


def test_the_follow_note_is_there_and_empty_before_anything_is_said_in_it(visit) -> None:  # noqa: F811
    page = visit(banner(), scripts=JS, api=not_following)
    note = page.locator(".social .note[role=status]")
    assert note.count() == 1
    assert note.text_content() == ""


def paged(req: Any) -> dict[str, Any] | None:
    if req.method == "POST":
        return {"ok": True, "comment": comment(9, "Thanks")}
    if "page=2" in req.url:
        return thread_of([comment(1), comment(2, "Later words")])
    return thread_of([comment(1)], more=True)


def more_shown(go: Any) -> Any:
    page = go(comments_panel(), scripts=JS, api=paged, how=WIDE)
    page.get_by_role("button", name="Show more comments").click()
    page.locator(".cmt[data-id='2']").wait_for()
    return page


def test_a_reply_to_a_comment_from_a_later_page_sends_that_page(visit) -> None:  # noqa: F811
    page = more_shown(visit)
    page.get_by_role("button", name="Reply to user2").click()
    page.locator("form.newcomment textarea").fill("Thanks")
    page.get_by_role("button", name="Post comment").click()
    page.locator(".confirmbar .btn-primary").click()
    page.locator(".cmt[data-id='9']").wait_for()
    sent = [body for method, _url, body in page.asked if method == "POST"]
    assert [(b["parent"], b["page"]) for b in sent] == [(2, 2)]


def test_a_comment_that_moved_to_the_next_page_is_shown_once(visit) -> None:  # noqa: F811
    page = more_shown(visit)
    assert page.locator(".cmt[data-id='1']").count() == 1


def test_a_thread_that_would_not_load_says_so_and_loads_on_another_try(visit) -> None:  # noqa: F811
    up: list[bool] = []

    def flaky(req: Any) -> dict[str, Any]:
        if not up:
            return {"ok": False, "message": "The comments could not be read."}
        return thread_of([comment(1)])

    page = visit(comments_panel(), scripts=JS, api=flaky, how=WIDE)
    alert = page.locator(".thread [role=alert]")
    alert.wait_for()
    up.append(True)
    alert.locator("button").click(timeout=3000)
    page.locator(".cmt[data-id='1']").wait_for()


@pytest.mark.parametrize("handed_over,reads", [(True, 0), (False, 1)], ids=["handed-over", "not-given"])
def test_a_thread_the_page_already_holds_is_not_read_again(visit, handed_over: bool, reads: int) -> None:  # noqa: F811
    held = json.dumps(thread_of([comment(1)]))
    inside = f"<script type='application/json'>{held}</script>" if handed_over else ""
    page = visit(comments_panel(inside=inside), scripts=JS, api=lambda r: thread_of([comment(1)]), how=WIDE)
    page.locator(".cmt[data-id='1']").wait_for()
    frame(page)
    page_ready(page, idle=True)
    assert len([u for _m, u, _b in page.asked if "/comments" in u]) == reads


def forum(go: Any) -> Any:
    form = forum_page.reply_form_html("ab12", "alice", "5")
    return go(comments_panel(form, forum=True), scripts=JS, api=lambda r: thread_of([]), how=WIDE)


def previewed(page: Any, text: str) -> Any:
    page.locator("#ctext").fill(text)
    page.get_by_role("button", name="Post reply").click()
    shown = page.locator(".post-preview")
    shown.wait_for(timeout=3000)
    return shown


def test_a_forum_reply_without_any_marks_is_also_shown_and_confirmed_before_it_is_posted(
    visit,  # noqa: F811
) -> None:
    page = forum(visit)
    assert previewed(page, "Just words").inner_text() == "Just words"
    assert [m for m, _u, _b in page.asked if m == "POST"] == []


@pytest.mark.parametrize(
    "text",
    ["see [this](javascript:alert) now", "see [this](cards/sol-ring) now"],
    ids=["a-script-address", "a-relative-address"],
)
def test_a_link_that_is_no_web_address_is_previewed_as_typed(visit, text: str) -> None:  # noqa: F811
    shown = previewed(forum(visit), text)
    assert shown.inner_text() == text
    assert shown.locator("a").count() == 0


@pytest.mark.parametrize("mark", ["**", "_"], ids=["bold", "italic"])
def test_html_typed_inside_a_mark_is_previewed_as_text_never_built(visit, mark: str) -> None:  # noqa: F811
    typed = "<img src=x onerror=alert(1)>"
    shown = previewed(forum(visit), f"{mark}{typed}{mark}")
    assert shown.inner_text() == typed
    assert shown.locator("img").count() == 0


def test_the_one_report_box_keeps_each_comments_unsent_report_to_itself(visit) -> None:  # noqa: F811
    box = deck_extras.report_comment_box_html("ab12", action="/forum/5/report", close_href="/p")
    page = visit(comments_panel() + box, scripts=JS, api=lambda r: thread_of([]), how=WIDE)
    field = page.locator("#reportcomment textarea")

    def report(cid: int) -> str:
        page.evaluate("id => window.MtgComments.report(id, 'sam', 1)", cid)
        field.wait_for()
        return field.input_value()

    assert report(1) == ""
    field.fill("Rude words in the first one")
    reload_page(page, idle=False)
    assert report(2) == ""
    page.keyboard.press("Escape")
    field.wait_for(state="hidden")
    assert report(1) == "Rude words in the first one"
