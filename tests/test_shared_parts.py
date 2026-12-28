from __future__ import annotations

import json

from . import shared_parts as SP


def test_no_file_draws_more_of_its_own_parts_than_before() -> None:
    now = SP.census()
    base = json.loads(SP.BASELINE.read_text())
    up, _down = SP.compare(now, base)
    assert up == [], (
        "A page restyles or hand-draws a shared part (use the shared one from ui.py / theme.py; "
        "docs/UI-STANDARD.md):\n" + "\n".join(up)
    )


def test_the_census_sees_a_page_restyling_a_button_and_a_box() -> None:
    css = (
        ".mine .btn{border-radius:3px;font-size:13px;margin:0}"
        "@media (max-width:600px){.x h1{font-size:20px}}"
        ".mine .ui-box{box-shadow:none}.mine .ctxmenu a:hover{background:red}"
        ".mine .btn{margin-top:4px}"
    )
    got = sorted({(p, prop) for p, _s, prop in SP.restyles(css)})
    assert got == [
        ("box", "box-shadow"),
        ("button", "border-radius"),
        ("button", "font-size"),
        ("menu", "background"),
        ("title", "font-size"),
    ], got
    assert SP.MARKUP["box"].search("<div role='dialog' aria-modal='true'>")
    assert SP.SCRIPT_LOOK.search("el.style.borderRadius = '4px'")


def test_a_file_going_up_is_named_and_one_going_down_is_not_a_failure() -> None:
    up, down = SP.compare({"a.py": {"css:button": 3}}, {"a.py": {"css:button": 2}, "b.py": {"css:chip": 1}})
    assert up == ["a.py: css:button 2 -> 3"] and down == ["b.py: css:chip 1 -> 0"]


FROM_REVIEW = {
    "tick": ".mtgbox .body .fl .check input{width:22px;height:22px;margin:0;flex:none}",
    "field": ".odds .oddsform select:not(.msel-native),.odds .oddsform .msel-btn{height:2rem}",
    "switch": ".acc .ui-row.sw > .ctl > .switch{min-height:0;font-weight:600}",
    "row": ".ygrp .yrow.app{padding-top:.55rem;min-height:64px}",
    "button": ".scan .added-bar :is(.btn,button){height:36px;border-radius:6px}",
}


def test_the_census_sees_the_copies_review_6_found_by_eye() -> None:
    for part, css in FROM_REVIEW.items():
        assert {p for p, _s, _d in SP.restyles(css)} == {part}, (part, SP.restyles(css))


def test_the_census_reads_the_scanner_the_chat_cards_and_every_module() -> None:
    read = SP.sheets()
    assert {"scan/static/scan.css", "static/cards/_base.css", "deckpage.py", "account_lists.py"} <= set(read)
    assert all(read[f] for f in ("scan/static/scan.css", "static/cards/_base.css", "deckpage.py"))


def test_every_exception_names_its_reason_and_still_matches() -> None:
    for rule in SP.exceptions():
        assert rule["why"].strip(), rule
        if "part" in rule:
            kind, _, part = rule["part"].partition(":")
            text = (SP.SRC / rule["file"]).read_text()
            assert (SP.MARKUP[part] if kind == "markup" else SP.SCRIPT_LOOK).search(text), rule
            continue
        rules = SP.restyles(SP.sheets()[rule["file"]])
        assert any(SP.re.search(rule["selector"], sel) for _p, sel, _d in rules), f"nothing to except: {rule}"
