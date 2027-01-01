from __future__ import annotations

import re

from .test_forum_page import member, stack_options

__all__ = ["member", "stack_options"]


async def _thread(member, number: int) -> str:
    r = await member.http.get(f"/forum/thread/{number}")
    assert r.status_code == 200, r.text
    return r.text


async def test_the_trail_of_a_section_ends_with_its_group(member) -> None:
    page = (await member.http.get("/forum/Archidekt/General")).text
    trail = re.search(r"<nav[^>]*class='[^']*crumb.*?</nav>|<p class='[^']*crumb.*?</p>", page, re.S).group(0)
    assert "Archidekt" in trail and "General" not in trail


async def test_open_on_archidekt_stands_in_the_head_of_the_thread(member) -> None:
    page = await _thread(member, 700001)
    head = re.search(r"<div class='ui-head phead'>.*?Open on Archidekt</a>", page, re.S)
    assert head and "<section" not in head.group(0) and "class='fm-links end'" not in page


async def test_the_line_under_a_thread_starts_with_a_capital(member) -> None:
    page = await _thread(member, 700001)
    assert "Started by amy" in page and "started by amy" not in page


async def test_a_closed_thread_without_replies_invites_no_reply(member, stack) -> None:
    stack.ark.forum_threads[700001]["locked"] = True
    stack.ark.comments.pop(700001, None)
    page = await _thread(member, 700001)
    assert "This thread is closed, so none can be added." in page and "No replies yet" not in page
    assert re.search(r"id='comments'[^>]*data-closed", page)


async def test_a_reply_form_says_that_it_needs_scripts(member) -> None:
    page = await _thread(member, 700001)
    form = re.search(r"<form[^>]*newcomment[^>]*>|<form[^>]*data-forum='1'[^>]*>", page).group(0)
    assert "method='post'" in form
    off = re.search(r"<noscript><style>(.*?)</style>(.*?)</noscript>", page, re.S)
    assert "display:none" in off.group(1) and "Posting a reply here needs scripts" in off.group(2)


async def test_the_forum_keeps_one_gap(member) -> None:
    page = (await member.http.get("/forum/Archidekt/General")).text
    assert "@container (max-width:38em){ .fm .ui-table .fm-n > .cl{display:inline} }" in page
    assert re.search(r"\.fm \.fm-why\{[^}]*;gap:\.75rem;", page)
