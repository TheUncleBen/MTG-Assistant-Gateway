# ruff: noqa: E501

from __future__ import annotations

from dataclasses import dataclass

import pytest

from . import ui_matrix as M
from .test_scan_browser import _chromium_path
from .waits import resize

pytest.importorskip("playwright")

STYLE = """
body{margin:0;background:#fff;color:#111;font:16px sans-serif} main{display:block;padding:0 16px}
p,h1,h2{margin:0 0 12px} .btn,button{font:700 16px sans-serif;min-height:44px;padding:0 14px}
.ui-seg,.hubseg{display:flex;flex-wrap:wrap;width:280px} .ui-seg button{flex:none}
.tabbar{position:fixed;left:0;right:0;bottom:0;display:flex;height:64px;background:#ddd;font-size:11px}
.tabbar a{flex:1;display:flex;flex-direction:column;align-items:center;min-width:0}
header.topbar{height:56px;background:#eee} header .wrap{display:flex;gap:8px;align-items:center}
header a,header button{display:block;width:44px;height:44px;min-height:0;padding:0}
.mtgbox{width:420px;background:#eee;padding:16px} .acts{display:flex;justify-content:flex-end;gap:8px}
.ui-cap{display:inline-block;padding:6px 12px;background:#ddd;border-radius:18px}
"""


@dataclass(frozen=True)
class Plant:
    kind: str
    fault: str
    sound: str
    text: int = 1
    width: int = 412
    app: bool = False
    card: bool = False
    says: str = ""


def _tiles(style: str) -> str:
    tile = "<div class=t style='width:80px'><span class=pic style='display:block;height:90px;background:#999'></span></div>"
    return f"<div style='display:grid;grid-template-columns:repeat(3,120px);{style}'>{tile * 2}</div>"


def _edge(control: str, colour: str) -> str:
    return control.format(f"border:1px solid {colour};background:#fff")


def _bar(label: str = "") -> str:
    tabs = "".join(
        f"<a><svg viewBox='0 0 1 1' width=20 height=20></svg><span class=lbl{label if i == 1 else ''}>{n}</span></a>"
        for i, n in enumerate(("Home", "Decks", "Assistant", "Binder", "Account"))
    )
    return f"<nav class=tabbar>{tabs}</nav>"


def _switch(cls: str, style: str = "", parts: int = 4, part: str = "width:130px") -> str:
    kids = "".join(f"<button style='{part}'>Part {i}</button>" for i in range(parts))
    return f"<div class='ui-seg {cls}' style='{style}'>{kids}</div>"


def _dialog(first: str, last: str) -> str:
    return (
        "<div class=mtgbox role=dialog><h2>Delete deck</h2><div class=acts>"
        f"<button class='{first}'>One</button><button class='{last}'>Two</button></div></div>"
    )


def _one(row: str, button: str = "", after: str = "") -> str:
    return (
        "<div class=mtgbox role=dialog><h2>Delete deck</h2><p>Words</p>"
        f"<div class=acts style='{row}'><button style='{button}'>Open</button></div>{after}</div>"
    )


def _long(foot: str) -> str:
    return (
        "<div class=mtgbox role=dialog style='height:300px;overflow-y:auto'>"
        + "<p>Words</p>" * 20
        + f"<div class=acts style='{foot}'><button>Open</button></div>"
    )


SUB = "<p class=ui-sub style='width:150px'>Decks you made here, newest first, with their price</p>"


def _table(hide: str) -> str:
    hide = f"<style>{hide}</style>"
    head = "<tr><th scope=col>Name</th><th scope=col>Type</th><th scope=col>Cost</th><th scope=col>Price</th></tr>"
    return f"{hide}<table>{head}<tr><td>Sol Ring</td><td>Artifact</td><td>1</td><td>$2</td></tr></table>"


def _bar_top(margin: str) -> str:
    return (
        "<header class=topbar><div class=wrap><a class=brand href='/'>MTG</a>"
        f"<button aria-label=Search style='{margin}'>S</button><button aria-label=Alerts>A</button></div></header>"
    )


def _bar_places(margin: str) -> str:
    return (
        "<header class=topbar><div class=wrap><a class=brand href='/'>MTG</a><nav class=site style='display:flex;gap:8px'>"
        f"<a href='/decks'>Decks</a><a href='/binder' style='{margin}'>Binder</a></nav></div></header>"
    )


COLUMN = "display:flex;width:380px"
NARROW = "flex:0 0 {w}px;min-width:0;font-size:16px"
LONG_NAME = "Asmoranomardicadaistinaculdacar"


def _deck_card(label: str = "Pictures", at: str = "viewbtn", after: bool = False) -> str:
    tools = f"<div class=toolbar style='text-align:right'><button id={at}>{label}</button></div>"
    rows = "<div id=scroll><p>Sol Ring</p><p>Forest</p></div>"
    inside = rows + tools + "<p>Words</p>" if after else tools + rows
    return f"<div class='card mtgbox' role=dialog id=card>{inside}</div>"


def _stacked(head: str, own: str) -> str:
    return (
        f"<div class='ui-table stk'><div class='tr th' style='display:none'><span>Card</span><span>{head}</span></div>"
        "<div class=tr><span>Sol Ring</span>"
        f"<span class=cel><span class=cl>{own}</span> <span class=cv>$2</span></span></div></div>"
    )


def _stacked_deck(own: str) -> str:
    return (
        "<div class='deckview table'><ul class=rows><li class=th style='display:none'><span class=q>Qty</span>"
        "<span class=n>Name</span></li>"
        f"<li class=row><span class='q cel'>{own}<span class=cv>1</span></span><span class=n>Sol Ring</span></li></ul></div>"
    )


def _half_headed(cell: str) -> str:
    return (
        "<div class='ui-table stk'><div class='tr th'><span>Topic</span><span class=cel style='display:none'>Replies</span></div>"
        f"<div class=tr><span>Welcome</span>{cell}</div></div>"
    )


def _hidden_cell(value: str, beside: str = "") -> str:
    return (
        "<div class=ui-table><div class='tr th'><span>Card</span><span>Rarity</span></div><div class=tr><span>Sol Ring</span>"
        f"<span class='sm-hide cel' style='display:none'><span class=cl>Rarity</span><span class=cv>{value}</span></span>"
        "<span class=cel><span class=cl>Price</span> <span class=cv>$2</span></span>"
        f"<span>{beside}</span></div></div>"
    )


def _twice(first: str, second: str) -> str:
    cell = "<span class='sub cel' style='display:block'><span class=cl>{}</span> <span class=cv>amy</span></span>"
    return f"<div class='ui-table stk'><div class=tr>{cell.format(first)}{cell.format(second)}</div></div>"


def _field(at: str, full: str, short: str, width: int) -> str:
    return (
        f"<input id='{at}' aria-label='A field' data-ph-full='{full}' placeholder='{short}'"
        f" style='width:{width}px;box-sizing:border-box;font:16px sans-serif'>"
    )


def _panel(cls: str, after: str, button: bool = True, pad: int = 16) -> str:
    row = "<div class=acts style='display:flex;justify-content:flex-end'><button>Open</button></div>"
    return f"<div class={cls} style='padding:{pad}px'><p>Words</p>{row if button else ''}{after}</div>"


def _copy(value: str) -> str:
    return (
        "<div class=copyline style='display:flex;gap:8px;width:360px;align-items:stretch'>"
        f"<code class=copyval style='flex:1000 1 0;min-width:0;overflow-wrap:anywhere'>{value}</code>"
        "<button class=btn style='flex:1 0 auto'>Copy</button></div>"
    )


PLANTS: dict[str, Plant] = {
    "a short hint nobody approved": Plant(
        "short-word",
        _field("q", "Search alerts", "Search", 70),
        _field("bn-q", "Search your binder", "Search", 90),
    ),
    "an approved short hint in another field": Plant(
        "short-word", _field("s-name", "Block name", "Block", 70), _field("p-b", "Block name", "Block", 70)
    ),
    "a short hint where the full one fits": Plant(
        "short-word",
        _field("newcat", "e.g. Removal", "Removal", 200),
        _field("newcat", "e.g. Removal", "Removal", 90),
    ),
    "the shortest hint where the middle one fits": Plant(
        "short-word",
        _field("mb-ref", "Archidekt link or deck ID", "Link or ID", 170),
        _field("mb-ref", "Archidekt link or deck ID", "Link or deck ID", 170),
    ),
    "a hint left empty": Plant(
        "short-word", _field("s-name", "Name or link", "", 60), _field("s-name", "Name or link", "Name", 90)
    ),
    "1 a tab's name at 2 px": Plant("nav-label", _bar(" style='font-size:2px'"), _bar()),
    "1 a tab's name zoomed to 30%": Plant("nav-label", _bar(" style='zoom:.3'"), _bar(), text=2),
    "1 every name at 30% of its size": Plant(
        "nav-label", "<style>.lbl{zoom:.3}</style>" + _bar(), "<style>.lbl{zoom:.95}</style>" + _bar(), text=2
    ),
    "1 a tab's name drawn at 30% by a transform": Plant(
        "nav-label",
        _bar(" style='display:block;transform:scale(.3)'"),
        _bar(" style='display:block;transform:translateY(1px)'"),
    ),
    "2 a dot at a line start in its own element": Plant(
        "dot-start",
        "<div style='width:76px'>Rare card <span>· $19.99</span></div>",
        "<div style='width:300px'>Rare card <span>· $19.99</span></div>",
    ),
    "2 a dot at a line start in the same text": Plant(
        "dot-start",
        "<div style='width:40px'>Rare · $19.99</div>",
        "<div style='width:300px'>Rare · $19.99</div>",
    ),
    "3 a stacked switch with two parts on a line": Plant(
        "seg-wrap", _switch("seg-col"), _switch("seg-col", "flex-direction:column;width:130px")
    ),
    "3 a stacked switch cut by its box": Plant(
        "seg-wrap",
        "<div style='height:90px;overflow:hidden'>"
        + _switch("seg-col", "flex-direction:column;width:130px")
        + "</div>",
        "<div style='overflow:hidden'>" + _switch("seg-col", "flex-direction:column;width:130px") + "</div>",
    ),
    "3 a switch on two rows": Plant("seg-wrap", _switch(""), _switch("", part="width:64px;padding:0")),
    "a stacked switch whose parts fit on one line": Plant(
        "seg-wrap",
        _switch("seg-col", "flex-direction:column;width:130px", parts=2),
        _switch("seg-col", "flex-direction:column;width:130px", parts=3),
        says="the line holds them",
    ),
    "a stacked switch in a box that is only as wide as it": Plant(
        "seg-wrap",
        "<div style='display:flex'><div>"
        + _switch("seg-col", "flex-direction:column;width:130px", parts=2)
        + "</div></div>",
        "<div style='width:200px'>"
        + _switch("seg-col", "flex-direction:column;width:130px", parts=2)
        + "</div>",
        says="the line holds them",
    ),
    "a box's only button in the middle of its row": Plant(
        "box-button", _one("justify-content:center"), _one("")
    ),
    "a box's only button at the left": Plant(
        "box-button", _one("justify-content:flex-start"), _one("justify-content:stretch", "flex:1")
    ),
    "a box's only button above other content": Plant(
        "box-button", _one("", after="<p>More words</p>"), _dialog("", "main")
    ),
    "a box's only button at the right of a narrow part": Plant(
        "box-button",
        "<div class=mtgbox role=dialog><p>Words</p><div style='width:50%;text-align:right'><button>Open</button></div></div>",
        "<div class=mtgbox role=dialog><p>Words</p><div style='width:100%;text-align:right'><button>Open</button></div></div>",
    ),
    "a box's only button across its top": Plant(
        "box-button",
        "<div class=mtgbox role=dialog><button style='display:block;width:100%'>Open</button><p>Words</p></div>",
        "<div class=mtgbox role=dialog><p>Words</p><button style='display:block;width:100%'>Open</button></div>",
    ),
    "a box's only button at the left of some words": Plant(
        "box-button",
        "<div class=mtgbox role=dialog><p>Words</p><button>Open</button> <span>Keeps it</span></div>",
        "<div class=mtgbox role=dialog><p>Words</p><div class=acts><span>Keeps it</span><button>Open</button></div></div>",
    ),
    "a box's only button above a painted part of a box that scrolls": Plant(
        "box-button",
        "<div class=mtgbox role=dialog style='height:200px;overflow:auto'><div style='height:300px'>Words</div>"
        "<div class=acts><button>Open</button></div><div style='height:120px;background:#999'></div></div>",
        "<div class=mtgbox role=dialog style='height:200px;overflow:auto'><div style='height:300px'>Words</div>"
        "<div class=acts><button>Open</button></div></div>",
    ),
    "a box's only button in a box that scrolls smoothly": Plant(
        "box-button",
        "<div class=mtgbox role=dialog style='height:200px;overflow:auto;scroll-behavior:smooth'>"
        "<div style='height:300px'>Words</div><div class=acts><button>Open</button></div>"
        "<div style='height:120px;background:#999'></div></div>",
        "<div class=mtgbox role=dialog style='height:200px;overflow:auto;scroll-behavior:smooth'>"
        "<div style='height:300px'>Words</div><div class=acts><button>Open</button></div></div>",
    ),
    "a box's only button at the left of the panel its cover holds": Plant(
        "box-button",
        "<div class=mtgbox role=dialog style='padding:40px'><div class=ppbox><p>Words</p>"
        "<button>Open</button></div></div>",
        "<div class=mtgbox role=dialog style='padding:60px'><div class=ppbox><p>Words</p>"
        "<div class=acts><button>Open</button></div></div></div>",
    ),
    "a box's only button made of a plain part": Plant(
        "box-button",
        "<div class=mtgbox role=dialog><div role=button tabindex=0 style='width:80px;height:44px'>Open</div><p>Words</p></div>",
        "<div class=mtgbox role=dialog><p>Words</p><div class=acts><div role=button tabindex=0 "
        "style='width:80px;height:44px'>Open</div></div></div>",
    ),
    "a chart label is hidden": Plant(
        "chart-label",
        "<div class=chart><svg width=200 height=40><text x=5 y=20>T1</text><text x=60 y=20 display=none>T2</text></svg></div>",
        "<div class=chart><svg width=200 height=40><text x=5 y=20>T1</text><text x=60 y=20>T2</text></svg></div>",
    ),
    "a chart label is hidden with its group": Plant(
        "chart-label",
        "<div class=chart><svg width=200 height=40><text x=5 y=20>T1</text><g display=none><text x=60 y=20>T2</text></g></svg></div>",
        "<div class=chart><svg width=200 height=40><text x=5 y=20>T1</text><g><text x=60 y=20>T2</text></g></svg></div>",
    ),
    "an empty side says None and 0 in two cells": Plant(
        "empty-side",
        "<div class=ui-table><div class='tr th'><span>Card</span></div><div class=tr><span>None</span><span>0</span></div></div>",
        "<div class=ui-table><div class='tr th'><span>Card</span></div><div class=tr><span>Nothing is only here</span></div></div>",
    ),
    "a side of Compare says None in a paragraph, beside a table of zeros": Plant(
        "empty-side",
        "<section class=cmp-col><h2>Only here</h2><div><p>None</p></div></section>",
        "<table><tr><th>Wins</th><th>Losses</th></tr><tr><td>0</td><td>0</td></tr></table>",
    ),
    "a deck table whose header cells have no class": Plant(
        "table-cols",
        _stacked_deck("").replace("<span class=q>", "<span>").replace("<span class=n>Name", "<span>Name"),
        _stacked_deck("<span class=cl>Qty</span> ")
        .replace("<span class=q>", "<span>")
        .replace("<span class=n>Name", "<span>Name"),
    ),
    "a hidden value, beside one shown in two pieces": Plant(
        "column-lost", _hidden_cell("Commander"), _hidden_cell("Commander", "<mark>Comm</mark>ander")
    ),
    "a hidden value that is only another cell's name": Plant(
        "column-lost", _hidden_cell("Price"), _hidden_cell("Sol")
    ),
    "a table that hides one heading of two": Plant(
        "table-cols",
        _half_headed("<span class=cel>0</span>"),
        _half_headed("<span class=cel><span class=cl>Replies</span> <span class=cv>0</span></span>"),
    ),
    "a stacked deck table with a number that has no name": Plant(
        "table-cols", _stacked_deck(""), _stacked_deck("<span class=cl>Qty</span> ")
    ),
    "an empty side says None": Plant(
        "empty-side",
        "<section class=cmp-col><h2>Only here <span class=n>0</span></h2><div class=ui-table><div class=tr><span>None</span></div></div></section>",
        "<section class=cmp-col><h2>Only here</h2><div class=ui-table><div class=tr><span>Nothing is only in this deck.</span></div></div></section>",
    ),
    "9 two pieces of a wide top bar stand 7 px apart": Plant(
        "bar-overflow", _bar_top("margin-left:-1px"), _bar_top(""), says="not 8px", width=1280
    ),
    "two places in the wide top bar's row stand 7 px apart": Plant(
        "bar-overflow", _bar_places("margin-left:-1px"), _bar_places(""), says="not 8px", width=1280
    ),
    "a menu button off the middle of its own card column": Plant(
        "stranded",
        "<div style='display:flex'><div class=gf-c style='width:340px'><p>Card</p><button style='display:block;margin-left:40px'>Go</button></div></div>",
        "<div style='display:flex'><div class=gf-c style='width:340px'><p>Card</p><button style='display:block;margin:0 auto'>Go</button></div></div>",
    ),
    "the view button of a deck's chat card under its list": Plant(
        "box-button", _deck_card(after=True), _deck_card()
    ),
    "another only button above a deck's chat card list": Plant(
        "box-button", _deck_card(label="Sort", at="sortbtn"), _deck_card()
    ),
    "stacked rows whose value has no name": Plant(
        "table-cols",
        _stacked("Price", "").replace("<span class=cl></span>", ""),
        _stacked("Price", "Price"),
    ),
    "stacked rows whose value has another column's name": Plant(
        "table-cols", _stacked("Price", "Type"), _stacked("Price", "Price")
    ),
    "a hidden cell's value is lost, its own name is not": Plant(
        "column-lost", _hidden_cell("Rare"), _hidden_cell("Sol")
    ),
    "the same words twice in a row of named cells": Plant(
        "label-twice", _twice("Author", "Author"), _twice("Author", "Last reply")
    ),
    "a box's only button above a painted part": Plant(
        "box-button",
        "<div class=mtgbox role=dialog><div class=acts><button>Open</button></div>"
        "<div style='height:120px;background:#999'></div></div>",
        "<div class=mtgbox role=dialog><div style='height:120px;background:#999'></div>"
        "<div class=acts><button>Open</button></div></div>",
    ),
    "a box's only button on a foot that stays": Plant(
        "box-button",
        _long("") + "<p>More words</p></div>",
        _long("position:sticky;bottom:0;") + "</div>",
    ),
    "a purpose line in two parts": Plant(
        "purpose-long",
        SUB.replace("width:150px", "width:270px") * 2,
        SUB.replace("width:150px", "width:270px"),
    ),
    "a box's only button beside a way back": Plant(
        "box-button",
        "<div class=mtgbox role=dialog><button id=back>Back to cards</button><p>Words</p><button>Open</button></div>",
        "<div class=mtgbox role=dialog><button id=back>Back to cards</button><p>Words</p></div>",
    ),
    "a purpose line on three lines": Plant("purpose-long", SUB, SUB.replace("width:150px", "width:330px")),
    "4 a capsule on two lines with room": Plant(
        "two-line-btn",
        "<div style='width:380px'><a class=ui-cap href='#' style='width:90px'>Show the oldest first</a></div>",
        "<div style='width:380px'><a class=ui-cap href='#'>Show the oldest first</a></div>",
    ),
    "4 a fold's capsule on two lines with room": Plant(
        "two-line-btn",
        "<details><summary class=fold-btn style='width:90px'>How to update it</summary></details>",
        "<details><summary class=fold-btn>How to update it</summary></details>",
    ),
    "5 a one-line text box cuts its value": Plant(
        "value-cut",
        "<textarea class=oneline rows=1 style='width:90px;height:24px'>Friday night Commander deck</textarea>",
        "<textarea class=oneline rows=1 style='width:360px;height:44px'>Friday night</textarea>",
    ),
    "5 a text field cuts its value": Plant(
        "value-cut",
        "<input value='Friday night Commander deck' style='width:90px'>",
        "<input value='Friday' style='width:200px'>",
    ),
    "6 a table with one of its four headers": Plant(
        "table-cols", _table("th:nth-child(n+2){visibility:hidden}"), _table("")
    ),
    "6 a table that hides one column's values": Plant(
        "table-cols", _table("td:nth-child(3){visibility:hidden}"), _table("")
    ),
    "6 a table with plain headers and one left": Plant(
        "table-cols",
        _table("tr:first-child th:nth-child(n+2){display:none}").replace(" scope=col", ""),
        _table("").replace(" scope=col", ""),
    ),
    "6 a table whose rows end in one more cell": Plant(
        "table-cols",
        _table("td:nth-child(2){display:none}").replace("</td></tr>", "</td><td>x</td></tr>"),
        _table("").replace("</td></tr>", "</td><td>x</td></tr>"),
    ),
    "6 a header with no size": Plant("table-cols", _table("th:nth-child(3){font-size:0}"), _table("")),
    "7 a dialog's main button first": Plant(
        "save-left", _dialog("primary", ""), _dialog("", "primary"), width=1280, says="not last"
    ),
    "7 a dialog's red button first": Plant(
        "save-left", _dialog("btn-danger", ""), _dialog("", "btn-danger"), says="not last"
    ),
    "7 a dialog's main button under the others": Plant(
        "save-left",
        _dialog("", "primary").replace("class=acts", "class=acts style='display:grid'"),
        _dialog("primary", "").replace("class=acts", "class=acts style='display:grid'"),
        says="not on top",
    ),
    "7 a dialog's buttons stacked beside free room": Plant(
        "save-left",
        _dialog("primary", "").replace("class=acts", "class=acts style='display:grid'"),
        _dialog("", "primary"),
        width=1280,
        says="a row of them fits",
    ),
    "7 a button with a picture without lines": Plant(
        "no-pic",
        "<button><svg class=i width=16 height=16><path d=''/></svg>Save</button>",
        "<button><svg class=i width=16 height=16><circle cx=8 cy=8 r=4 /></svg>Save</button>",
    ),
    "7 a button with its picture twice": Plant(
        "no-pic",
        "<button>" + "<svg class=i width=16 height=16><path d='M1 1h9'/></svg>" * 2 + "Save</button>",
        "<button><svg class=i width=16 height=16><path d='M1 1h9'/></svg>Save</button>",
    ),
    "7 a button with an empty picture": Plant(
        "no-pic",
        "<button><svg class=i width=16 height=16></svg>Save</button>",
        "<button><svg class=i width=16 height=16><path d='M1 1h9'/></svg>Save</button>",
    ),
    "8 a picture of an unknown class doubles": Plant(
        "pic-grow",
        "<div class=zz style='width:6.3em;height:8.8em;background:#987'></div>",
        "<div class=zz style='width:100px;height:140px;background:#987'></div>",
        text=2,
    ),
    "8 a stand-in grows": Plant(
        "pic-grow",
        "<div class=pic style='width:100px'><span class=ph style='display:block;height:8em'>Opt</span></div>",
        "<div class=pic style='width:100px;height:140px'><span class=ph style='display:block;height:140px'>Opt</span></div>",
        text=2,
    ),
    "8 a picture grows in height only": Plant(
        "pic-grow",
        "<div class=pic style='width:100px;height:9em;background:#987'></div>",
        "<div class=pic style='width:100px;height:140px;background:#987'></div>",
        text=2,
    ),
    "8 a picture shrinks by 6%": Plant(
        "pic-grow",
        "<div class=pic style='width:calc(106px - .4em);height:140px;background:#987'></div>",
        "<div class=pic style='width:calc(100px - .04em);height:140px;background:#987'></div>",
        text=2,
    ),
    "9 two pieces of the top bar overlap": Plant(
        "bar-overflow", _bar_top("margin-left:-9.3px"), _bar_top(""), says="overlaps"
    ),
    "9 two pieces of the top bar stand 7 px apart": Plant(
        "bar-overflow", _bar_top("margin-left:-1px"), _bar_top(""), says="not 8px"
    ),
    "9 the top bar stands on two rows": Plant(
        "bar-overflow",
        _bar_top("").replace("class=wrap", "class=wrap style='flex-wrap:wrap;width:120px'"),
        _bar_top(""),
        says="two rows",
    ),
    "10 a count alone under a heading in a span": Plant(
        "head-count",
        "<h2 style='width:300px'><span>Cards in my collection</span><span class=cn style='display:table'>10</span></h2>",
        "<h2 style='width:300px'><span>Cards in my collection</span> <span class=cn>10</span></h2>",
    ),
    "10 a count alone under a heading's own words": Plant(
        "head-count",
        "<h2 style='width:300px'>Cards in my collection<span class=cn style='display:table'>10</span></h2>",
        "<h2 style='width:300px'>Cards in my collection <span class=cn>10</span></h2>",
    ),
    "10 a count that takes the whole line": Plant(
        "head-count",
        "<h2 style='width:300px'><em>Decks</em> <span class=cn style='display:block'>10</span></h2>",
        "<h2 style='width:300px'><em>Decks</em> <span class=cn>10</span></h2>",
    ),
    "11 a filled link in a sentence in a div": Plant(
        "cap-in-text",
        "<div>Read the <a href='#' style='background:#ddd'>guide</a> before you start.</div>",
        "<div>Read the <a href='#'>guide</a> before you start.</div>",
        says="on a fill",
    ),
    "11 a filled link in a sentence in a paragraph": Plant(
        "cap-in-text",
        "<p>Read the <a href='#' style='background:#ddd'>guide</a> before you start.</p>",
        "<p>Read the <a href='#'>guide</a> before you start.</p>",
        says="on a fill",
    ),
    "11 a link in a sentence with no underline": Plant(
        "cap-in-text",
        "<p>Read the <a href='#' style='text-decoration:none'>guide</a> before you start.</p>",
        "<p>Read the <a href='#'>guide</a> before you start.</p>",
        says="no underline",
    ),
    "12 a word column that holds a long card name": Plant(
        "word-column",
        f"<div style='{COLUMN}'><span style='{NARROW.format(w=70)};overflow-wrap:break-word'>"
        f"Add one more {LONG_NAME} card now please</span><b style='flex:1'>Beside it</b></div>",
        f"<div style='{COLUMN}'><span style='{NARROW.format(w=270)};overflow-wrap:break-word'>"
        f"Add one more {LONG_NAME} card now please</span><b style='flex:1'>Beside it</b></div>",
    ),
    "12 a column of plain words": Plant(
        "word-column",
        f"<div style='{COLUMN}'><span style='{NARROW.format(w=70)}'>Add one more card to this deck now please</span>"
        "<b style='flex:1'>Beside it</b></div>",
        f"<div style='{COLUMN}'><span style='{NARROW.format(w=270)}'>Add one more card to this deck now please</span>"
        "<b style='flex:1'>Beside it</b></div>",
    ),
    "a title on three lines, beside one on two with a small count": Plant(
        "word-column",
        f"<div style='{COLUMN}'><h2 style='{NARROW.format(w=110)};font-size:20px'>Category templates here "
        "<span class=cn style='font-size:.55em;vertical-align:middle'>0</span></h2><b style='flex:1'>Beside it</b></div>",
        f"<div style='{COLUMN}'><h2 style='{NARROW.format(w=110)};font-size:20px'>Category templates "
        "<span class=cn style='font-size:.55em;vertical-align:middle'>0</span></h2><b style='flex:1'>Beside it</b></div>",
    ),
    "a table head cut by its box": Plant(
        "cut-text",
        "<div style='width:60px;overflow:hidden;white-space:nowrap'><b>What happens in it</b></div>",
        "<div style='position:absolute;width:1px;height:1px;overflow:hidden;white-space:nowrap'><b>What happens in it</b></div>",
    ),
    "a name twice in one row": Plant(
        "label-twice",
        "<div class=ui-table><div class='tr th'><b>Thread</b><b>By</b></div><div class=tr><span>Old news "
        "<i class=sub>amy</i></span><span class=md-hide>amy</span></div></div>",
        "<div class=ui-table><div class='tr th'><b>Thread</b><b>By</b><b>Last</b></div><div class=tr>"
        "<span>Old news</span><span class=md-hide>amy</span><span><i class=sub>amy</i> · 2 h ago</span></div></div>",
    ),
    "an empty value on the page": Plant(
        "raw-value",
        "<p>Paid to: None</p>",
        "<select><option>TCG Land</option><option>None</option></select>",
    ),
    "the app's Save under the first field": Plant(
        "stranded",
        "<form><input aria-label=Name style='display:block'><div class=form-save style='display:flex;justify-content:flex-end'>"
        "<button>Save profile</button></div><input aria-label=City style='display:block'></form>",
        "<form><div class=form-save style='display:flex;justify-content:flex-end'><button>Save profile</button></div>"
        "<input aria-label=Name style='display:block'><input aria-label=City style='display:block'></form>",
        app=True,
    ),
    "a program value as a choice of a list": Plant(
        "raw-value",
        "<select aria-label=Format><option>Commander</option><option>undefined</option></select>",
        "<select aria-label=Format><option>Commander</option><option>Modern</option></select>",
    ),
    "every name of the bottom bar tiny at normal text": Plant(
        "nav-label", "<style>.lbl{zoom:.3}</style>" + _bar(), "<style>.lbl{zoom:1}</style>" + _bar()
    ),
    "a hidden column after a cell over two columns": Plant(
        "table-cols",
        "<table><tr><th colspan=2>Name</th><th scope=col>Cost</th></tr>"
        "<tr><td>Sol</td><td>Ring</td><td style='visibility:hidden'>1</td></tr></table>",
        "<table><tr><th colspan=2>Name</th><th scope=col>Cost</th></tr>"
        "<tr><td>Sol</td><td style='visibility:hidden'>Ring</td><td>1</td></tr></table>",
    ),
    "a menu button off the arrow's line": Plant(
        "row-end",
        "<div class=mm-item style='display:flex;align-items:flex-start'><details><summary style='display:block;height:44px'><i class=chev aria-hidden=true style='display:inline-block;width:20px;height:20px;margin-top:12px'>v</i></summary></details><button class=kebab style='width:44px;height:44px;margin-top:10px'>⋮</button></div>",
        "<div class=mm-item style='display:flex;align-items:flex-start'><details><summary style='display:block;height:44px'><i class=chev aria-hidden=true style='display:inline-block;width:20px;height:20px;margin-top:12px'>v</i></summary></details><button class=kebab style='width:44px;height:44px;margin-top:0px'>⋮</button></div>",
    ),
    "a value beside its label": Plant(
        "table-cols",
        "<style>.r{display:grid;grid-template-columns:200px 60px 60px;list-style:none}</style><div class='deckview table'><ul class=rows style='padding:0;width:360px'><li class='th r'><span class=n>Name</span><span class=mv>MV</span><span class=mc>Cost</span></li><li class='row r'><span class=n>Sol Ring</span><span class=mv>1</span><span class=mc style='position:relative;left:20px'>1</span></li></ul></div>",
        "<style>.r{display:grid;grid-template-columns:200px 60px 60px;list-style:none}</style><div class='deckview table'><ul class=rows style='padding:0;width:360px'><li class='th r'><span class=n>Name</span><span class=mv>MV</span><span class=mc>Cost</span></li><li class='row r'><span class=n>Sol Ring</span><span class=mv>1</span><span class=mc >1</span></li></ul></div>",
    ),
    "a value over the next one": Plant(
        "table-cols",
        "<style>.r{display:grid;grid-template-columns:200px 60px 60px;list-style:none}</style><div class='deckview table'><ul class=rows style='padding:0;width:360px'><li class='th r'><span class=n>Name</span><span class=mv>MV</span><span class=mc>Cost</span></li><li class='row r'><span class=n>Sol Ring</span><span class=mv>1</span><span class=mc style='margin-left:-60px'>1</span></li></ul></div>",
        "<style>.r{display:grid;grid-template-columns:200px 60px 60px;list-style:none}</style><div class='deckview table'><ul class=rows style='padding:0;width:360px'><li class='th r'><span class=n>Name</span><span class=mv>MV</span><span class=mc>Cost</span></li><li class='row r'><span class=n>Sol Ring</span><span class=mv>1</span><span class=mc >1</span></li></ul></div>",
    ),
    "a badge beside a setting's name": Plant(
        "badge-beside",
        "<div class=set-row style='width:360px'><b class=set-label style='display:inline-block'>Watchlists</b> <span class=set-badge style='display:inline-block'>Default</span></div>",
        "<div class=set-row style='width:360px'><b class=set-label style='display:block'>Watchlists</b> <span class=set-badge style='display:inline-block'>Default</span></div>",
    ),
    "an edged box inside an edged panel": Plant(
        "panel-in-panel",
        "<div class=panel style='background:#eee;border:1px solid #888;padding:12px'><div style='background:#ddd;border:1px solid #888'><p>Red 4</p></div></div>",
        "<div class=panel style='background:#eee;border:1px solid #888;padding:12px'><div style='background:#ddd;'><p>Red 4</p></div></div>",
    ),
    "a paragraph squeezed to 100 px": Plant(
        "word-column",
        "<div style='display:flex;width:380px'><i style='flex:none;width:40px;height:90px;background:#999'>x</i><p style='margin:0;font-size:16px;width:100px'>Legendary Creature enchantment</p></div>",
        "<div style='display:flex;width:380px'><i style='flex:none;width:40px;height:90px;background:#999'>x</i><p style='margin:0;font-size:16px;width:280px'>Legendary Creature enchantment</p></div>",
    ),
    "a count cut by its own box": Plant(
        "cut-text",
        "<ul><li><span style='display:inline-block;max-width:1.6em;overflow:hidden;white-space:nowrap'>15 → 14</span> Sol Ring</li></ul>",
        "<ul><li><span style='display:inline-block;white-space:nowrap'>15 → 14</span> Sol Ring</li></ul>",
    ),
    "words after a mark cut by their own box": Plant(
        "cut-text",
        "<p style='width:90px;overflow:hidden;white-space:nowrap'>1 <b>x</b> Aesi, Tyrant of Gyre Strait</p>",
        "<p style='overflow:hidden;white-space:nowrap'>1 <b>x</b> Aesi, Tyrant</p>",
    ),
    "a wide button at no edge of its column": Plant(
        "loose-button",
        "<div style='width:380px;padding:0 40px 0 0'><div style='width:320px;margin-left:20px'><p>Your account</p>"
        "<div style='padding-left:14px'><button style='width:290px'>Link Archidekt on the Account page now</button></div></div></div>",
        "<div style='width:380px;padding:0 40px 0 0'><div style='width:320px;margin-left:20px'><p>Your account</p>"
        "<div style='text-align:right'><button style='width:290px'>Link Archidekt on the Account page now</button></div></div></div>",
    ),
    "a small link beside a label": Plant(
        "target",
        "<ul><li>Tools <a href='#'>Edit</a></li></ul>",
        "<ul><li>Open <a href='#'>Tools</a>, then save.</li></ul>",
    ),
    "a small link beside another link": Plant(
        "target",
        "<p>Sort: <a href='#'>A</a> <a href='#'>B</a></p>",
        "<p>Open <a href='#'>Home</a> or <a href='#'>Decks</a>: your decks are there.</p>",
    ),
    "a small link alone in a list row": Plant(
        "target",
        "<ul><li><span><a href='#'>Archidekt account</a></span></li></ul>",
        "<ul><li><span>Open <a href='#'>Archidekt account</a>.</span></li></ul>",
    ),
}


PLANTS |= {
    "a grid whose first tile stands off the page's edge": Plant(
        "grid-left", _tiles("justify-items:center"), _tiles("justify-items:start")
    ),
    "a wrapped row of tiles in the middle of its line": Plant(
        "grid-left",
        _tiles("display:flex;flex-wrap:wrap;justify-content:center"),
        _tiles("display:flex;flex-wrap:wrap"),
    ),
    "a text field with a faint edge": Plant(
        "ctl-contrast", _edge("<input style='{}'>", "#ccc"), _edge("<input style='{}'>", "#777")
    ),
    "a select with a faint edge": Plant(
        "ctl-contrast",
        _edge("<select style='{}'><option>A</option></select>", "#ccc"),
        _edge("<select style='{}'><option>A</option></select>", "#777"),
    ),
    "a chip of an in-chat card with a faint edge": Plant(
        "ctl-contrast",
        _edge("<button style='{}'>Foil</button>", "#ccc"),
        _edge("<button style='{}'>Foil</button>", "#777"),
        card=True,
    ),
    "a card's only button with words below it in the box around": Plant(
        "stranded",
        _panel("card", _panel("card", "", pad=0) + "<p>More</p>", False),
        _panel("card", _panel("card", "", pad=0), False),
    ),
    "a card's only button with words below it two boxes out": Plant(
        "stranded",
        _panel("card", _panel("card", _panel("card", "", pad=0), False, 0) + "<p>More</p>", False),
        _panel("card", _panel("card", _panel("card", "", pad=0), False, 0), False),
    ),
    "a card's only button with words below it in the settings panel around": Plant(
        "stranded",
        _panel("sio-p", _panel("card", "", pad=0) + "<p>More</p>", False),
        _panel("sio-p", _panel("card", "", pad=0), False),
    ),
    "a settings panel's only button with words below it": Plant(
        "stranded", _panel("sio-p", "<p>More</p>"), _panel("sio-p", "")
    ),
    "a long value beside its Copy button": Plant(
        "copy-beside",
        _copy("https://gateway.example.org/a/very/long/address/that/never/fits/one/line/at/all"),
        _copy("https://gateway.example.org/abc/mcp"),
    ),
}


def _check(page, plant: Plant, html: str) -> list[str]:
    resize(page, {"width": plant.width, "height": 900})
    outside = html if html.startswith("<header") else ""
    page.set_content(
        "<!doctype html><html><head><meta name=viewport content='width=device-width'>"
        f"<style>{STYLE}</style></head><body>{outside}<main><h1>Page</h1>{'' if outside else html}</main></body></html>"
    )
    page.evaluate(M.GROW_MARK)
    if plant.text > 1:
        page.evaluate(M.TEXT_SCALE, plant.text)
    found = page.evaluate(M.CHECKS, {"touch": True, "text": plant.text, "app": plant.app, "card": plant.card})
    return [f"{f['el']} {f['msg']}" for f in found if f["kind"] == plant.kind and plant.says in f["msg"]]


@pytest.fixture(scope="module")
def page():
    from playwright.sync_api import sync_playwright

    exe = _chromium_path()
    if exe == "missing":
        pytest.skip("no Chromium available for Playwright")
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=exe, args=["--no-sandbox"])
        yield browser.new_page()
        browser.close()


@pytest.mark.parametrize("name", list(PLANTS))
def test_a_planted_fault_is_found_and_the_sound_page_passes(page, name: str) -> None:
    plant = PLANTS[name]
    assert _check(page, plant, plant.fault), f"{plant.kind} missed: {name}"
    assert _check(page, plant, plant.sound) == []


FLOAT = "<a href='#' style='position:fixed;right:8px;bottom:8px;padding:12px;background:#ddd'>Top</a>"


@pytest.mark.parametrize("room, hidden", [("0", True), ("90px", False)])
def test_the_end_of_a_page_stands_clear_of_a_floating_button(page, room: str, hidden: bool) -> None:
    resize(page, {"width": 412, "height": 600})
    page.set_content(
        f"<style>{STYLE}</style><main style='padding-bottom:{room}'><div style='height:900px'></div>"
        f"<p style='text-align:right;margin:0'><a href='#'>Next topic</a></p>{FLOAT}</main>"
    )
    found = page.evaluate(M.PAGE_FOOT)
    assert [f["kind"] for f in found] == (["foot-cover"] if hidden else []), found
    assert page.evaluate("() => scrollY") == 0


def test_a_purpose_line_may_run_longer_at_large_text(page) -> None:
    assert _check(page, Plant("purpose-long", "", "", text=2), SUB) == []


@pytest.mark.parametrize("off, broken", [(1.0, True), (-1.0, False)])
def test_a_word_is_broken_only_where_it_is_longer_than_its_line(page, off: float, broken: bool) -> None:
    plant = Plant("mid-word", "", "")
    word = "Archiveddecksnolongerplayed"
    page.set_content(f"<span id=w style='font:16px sans-serif'>{word}</span>")
    wide = page.evaluate("() => document.getElementById('w').getBoundingClientRect().width")
    html = (
        f"<div style='width:{wide + off}px'><span style='display:inline-block;width:{wide - 20}px;"
        f"overflow-wrap:break-word'>{word}</span></div>"
    )
    assert bool(_check(page, plant, html)) is broken


@pytest.mark.parametrize("spare, holds", [(1.03, False), (1.08, True)])
def test_a_hyphenated_name_needs_the_product_s_own_margin(page, spare: float, holds: bool) -> None:
    page.set_content(
        "<div class=gf-card><span class=ph style='display:block;font:20px sans-serif'>"
        "<span class=nm>Deep‑Fiend</span></span></div>"
    )
    got = page.evaluate(
        f"(spare) => {{ {M.BOX_RULES}\n const box = document.querySelector('.ph'), el = box.firstChild;"
        " box.style.width = wordsWidth(el, el.textContent) * spare + 'px'; return placeHolds(el, box, 1); }",
        spare,
    )
    assert got is holds


@pytest.mark.parametrize("spare, fault", [(1.0, False), (2.5, True)])
def test_a_hint_fits_only_with_a_pixel_to_spare(page, spare: float, fault: bool) -> None:
    page.set_content(
        "<input id=f-o data-ph-full='destroy target' placeholder=destroy"
        " style='font:16px sans-serif;border:0;padding:0'>"
    )
    got = page.evaluate(
        f"(spare) => {{ {M.BOX_RULES}\n const el = document.getElementById('f-o');"
        " el.style.width = Math.ceil(wordsWidth(el, 'destroy target', '::placeholder')) + spare + 'px';"
        " return hintFault(el, ''); }",
        spare,
    )
    assert bool(got) is fault
