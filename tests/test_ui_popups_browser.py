# ruff: noqa: E501

from __future__ import annotations

import pytest

from . import ui_popups as U
from .test_scan_browser import _chromium_path

pytest.importorskip("playwright")

PAGE = """
<!doctype html><html><head><meta name=viewport content='width=device-width'>
<style>html{font-size:14px} body{margin:0;background:#fff;color:#111;font:1rem sans-serif}
main{display:block;padding:1rem} .bar{position:fixed;left:0;right:0;bottom:0;height:80px;background:#ddd;
z-index:9}
.pop{position:fixed;left:0;right:0;bottom:0;max-height:300px;overflow-y:auto;background:#eee;padding:8px;z-index:5}
.pop[hidden]{display:none} .pop p{margin:0 0 12px} button{font:inherit;min-height:44px}
CSS
</style></head><body><main>
<button aria-haspopup=dialog onclick="document.getElementById('pop').hidden=false">Open…</button>
MAIN
</main><div class=pop id=pop role=dialog hidden>POP</div>BAR
<script>document.addEventListener('keydown',e=>{if(e.key==='Escape')document.getElementById('pop').hidden=true})</script>
</body></html>
"""
ROWS = "".join(f"<p>Row number {i} of the pop-up</p>" for i in range(20))
ONLY = "<button>Save changes</button>"
LAST = f"<div style='text-align:right'>{ONLY}</div>"

GOOD = {
    "CSS": ".pop{bottom:80px}",
    "POP": ROWS + LAST,
    "MAIN": "<p>Plain words</p>",
    "BAR": "<nav class=bar></nav>",
}

LOCKED = (
    "<form class=guarded><p class=guard-hint><svg width=18 height=18><rect width=18 height=18 /></svg>"
    " <span class=t></span></p><button type=button data-guard disabled><span class=lk>"
    "<svg width=18 height=18><rect width=18 height=18 /></svg></span> Apply</button></form>"
)
UNLOCKS = (
    LOCKED
    + "<style>button[data-guard]:not(:disabled) .lk{display:none} .guard-hint[hidden]{display:none}</style>"
    + "<script>new ResizeObserver(()=>{ if(parseFloat(getComputedStyle(document.documentElement).fontSize)<20)"
    " return; document.querySelector('.guard-hint').hidden=true;"
    " document.querySelector('[data-guard]').disabled=false;}).observe(document.querySelector('main'))</script>"
)

PLANTED = {
    "last button under the bottom menu": ("pop-end", "Save changes", {"CSS": ""}),
    "last button in a box that can't scroll": (
        "pop-end",
        "Save changes",
        {"CSS": ".pop{bottom:80px;overflow:hidden}"},
    ),
    "last line cut by its own box": (
        "pop-end",
        "last words",
        {"POP": ROWS + "<div style='height:6px;overflow:hidden'>The last words</div>"},
    ),
    "last button under a bar inside the pop-up": (
        "pop-end",
        "Save changes",
        {
            "POP": ROWS
            + LAST
            + "<div style='position:fixed;left:0;right:0;bottom:80px;height:60px;background:#ccc'></div>"
        },
    ),
    "text that doesn't grow": (
        "text-stays",
        "Fixed words",
        {"MAIN": "<p style='font-size:15px'>Fixed words</p>"},
    ),
    "pop-up text that doesn't grow": (
        "text-stays",
        "Fixed words",
        {"POP": "<p style='font-size:15px'>Fixed words</p>" + LAST},
    ),
    "a picture that grows": (
        "pic-grew",
        "pic",
        {"MAIN": "<span class=pic style='display:block;width:5rem;height:7rem;background:#999'></span>"},
    ),
    "words that disappear": (
        "gone-200",
        "Total price",
        {
            "CSS": ".pop{bottom:80px} main{container-type:inline-size}"
            " @container (max-width:20rem){.wide{display:none}}",
            "MAIN": "<p class=wide>Total price</p><p>Plain words</p>",
        },
    ),
    "words cut off": (
        "cut-200",
        "Cut words",
        {"MAIN": "<div style='height:18px;overflow:hidden;line-height:1.2'>Cut words</div>"},
    ),
    "words shortened to an ellipsis": (
        "cut-200",
        "A long name",
        {
            "MAIN": "<div style='width:200px;overflow:hidden;white-space:nowrap;"
            "text-overflow:ellipsis'>A long name of a card</div>"
        },
    ),
    "a pop-up line shortened to an ellipsis": (
        "pop-end",
        "A long name",
        {
            "POP": "<div style='width:80px;overflow:hidden;white-space:nowrap;"
            "text-overflow:ellipsis'>A long name of a card</div>" + LAST
        },
    ),
    "words over other words": (
        "overlap-200",
        "First words",
        {
            "MAIN": "<div style='position:relative;height:3rem'><span>First words here</span>"
            "<span style='position:absolute;left:130px;top:0'>Second</span></div>"
        },
    ),
}


PLANTED |= {
    "a scrolling pop-up whose ground fades": (
        "pop-through",
        "pop",
        {
            "CSS": ".pop{bottom:80px;-webkit-mask:linear-gradient(#000 60%,transparent);"
            "mask:linear-gradient(#000 60%,transparent)}"
        },
    ),
    "a close button that scrolls away": (
        "close-gone",
        "Close",
        {"POP": "<button aria-label=Close>×</button>" + ROWS + LAST},
    ),
    "a close button with its word that scrolls away": (
        "close-gone",
        "Close",
        {
            "POP": "<div style='position:sticky;top:0'><button>Close tips</button></div>"
            + "<button>Close</button>"
            + ROWS
            + LAST
        },
    ),
    "words that disappear from a pop-up": (
        "gone-200",
        "Total price",
        {
            "CSS": ".pop{bottom:80px;container-type:inline-size}"
            " @container (max-width:20rem){.wide{display:none}}",
            "POP": "<p class=wide>Total price</p>" + LAST,
        },
    ),
    "an icon over a field's hint": (
        "hint-covered",
        "Filter by set",
        {
            "POP": "<span style='position:relative'><svg width=18 height=18 style='position:absolute;left:9px"
            ";top:0'><rect width=18 height=18 /></svg><input placeholder='Filter by set'></span>" + LAST
        },
    ),
}


MEMBER = (
    "<details><summary class=mm-sum><span class=nm style='font-size:%s'>Longname</span></summary></details>"
)
CARD = "display:block;background:#999;aspect-ratio:63/88;width:"
GROWN = "<style>@container (max-width:20rem){.wide{display:none!important}} main{container-type:inline-size}</style>"
PRINTING = (
    "<style>.pppreview{height:%s;overflow:auto} .ppbig{display:block;background:#999;aspect-ratio:5/7;"
    "width:calc(230px - 3.5rem)}</style><div class=pppreview><span class='ppbig pic'></span>"
    "<div class=ppacts><button>Use this printing</button></div></div>"
)
ASIDE = (
    "<style>.pppreview{width:%s;height:600px;position:relative} .ppbig{position:absolute;background:#999;"
    "aspect-ratio:5/7;width:calc(230px - 3.5rem)} .ppinfo{margin-left:190px;min-height:260px}</style>"
    "<div class=pppreview><span class='ppbig pic'></span><div class=ppinfo><h3>Set</h3></div>"
    "<div class=ppacts><button>Use</button></div></div>"
)
HALF = (
    "<div class=stacks style='width:calc(310px - 1rem)'><div class=stack><span class=pic style='display:block;"
    "background:#999;aspect-ratio:63/88;width:%s'></span></div></div>"
)
ALONE = (
    "<div class=stacks style='--full-w:278px;width:calc(165px - .875rem)'><div class=stack>"
    "<span class=pic style='display:block;background:#999;aspect-ratio:63/88;width:%s'></span></div></div>"
)
APART = (
    "<style>.pppreview{height:500px;display:flex;flex-direction:column} .ppacts{margin-top:auto}"
    ".ppbig{flex:none;background:#999;aspect-ratio:5/7;width:calc(250px - 3.5rem)}</style><div class=pppreview>"
    "<span class='ppbig pic'></span><div class=ppacts><button>Use this printing</button></div></div>"
)
HERE = "<nav>%s</nav><h1 class=wide style='font-size:1rem'>Binder</h1>%s"
COLUMN = (
    "<div class=stack style='width:calc(270px - 3rem)'><span class=pic style='display:block;"
    "background:#999;aspect-ratio:63/88;width:%s'></span></div>"
)
TWIN = (
    GROWN + "<style>.late{display:none} @container (max-width:20rem){.late{display:inline!important}}</style>"
    "<p class=wide>Color tags</p>%s<p class=tr><b class='cl wide'>Color</b><b class='cl late'>%s</b></p>"
)
PLANTED |= {
    "a stack's picture smaller than its column": (
        "pic-grew",
        "pic",
        {"MAIN": COLUMN % "calc(240px - 3rem)"},
    ),
    "a label that is gone though a longer one names it": (
        "gone-200",
        "Color",
        {"MAIN": TWIN % ("", "Tint")},
    ),
    "a printing that shrinks with free room under its button": (
        "pic-grew",
        "pic",
        {"MAIN": PRINTING % "600px"},
    ),
    "a printing that shrinks though its words leave room beside it": (
        "pic-grew",
        "pic",
        {"MAIN": ASIDE % "420px"},
    ),
    "a stack's picture smaller than half the page": (
        "pic-grew",
        "pic",
        {"MAIN": HALF % "calc(50% - 1.5rem)"},
    ),
    "a lone stack's picture smaller than half the page": (
        "pic-grew",
        "pic",
        {"MAIN": ALONE % "calc(100% - 1.5rem)"},
    ),
    "a stack's picture that shrinks to half of a page it filled": (
        "pic-grew",
        "pic",
        {"MAIN": HALF % "calc(454px - 10rem)"},
    ),
    "a printing that shrinks with free room above its button": ("pic-grew", "pic", {"MAIN": APART}),
    "a printing with its words beside it that shrinks with free room above its button": (
        "pic-grew",
        "pic",
        {"MAIN": ASIDE.replace("<div class=ppacts>", "<div class=ppacts style='margin-top:90px'>") % "290px"},
    ),
    "one of two equal labels that disappears": (
        "gone-200",
        "Color",
        {"MAIN": GROWN + "<p class=tr><b class='cl wide'>Color</b> <b class=cl>Color</b></p>"},
    ),
    "a page title that disappears though the menu's page only begins like it": (
        "gone-200",
        "Binder",
        {
            "MAIN": GROWN
            + HERE % ("<a href='/b' aria-current=page>Binders</a>", "<h1 style='font-size:1rem'>All</h1>")
        },
    ),
    "a second link that disappears from a menu": (
        "gone-200",
        "Binder",
        {
            "MAIN": GROWN + "<nav><a href='/b' aria-current=page>Binder</a></nav>"
            "<nav><a class=wide href='/b'>Binder</a></nav>"
        },
    ),
    "a page title that disappears with no other title": (
        "gone-200",
        "Binder",
        {"MAIN": GROWN + HERE % ("<a href='/b' aria-current=page>Binder</a>", "<p>All cards</p>")},
    ),
    "a page title that disappears though no menu names the page": (
        "gone-200",
        "Binder",
        {"MAIN": GROWN + HERE % ("<a href='/b'>Binder</a>", "<h1 style='font-size:1rem'>All cards</h1>")},
    ),
    "a picture 1.5 px wider": (
        "pic-grew",
        "pic",
        {"MAIN": f"<span class=pic style='{CARD}calc(92px + .107rem)'></span>"},
    ),
    "a picture that shrinks": (
        "pic-grew",
        "pic",
        {"MAIN": f"<span class=pic style='{CARD}calc(120px - 1rem)'></span>"},
    ),
    "a stand-in without a picture class that grows": (
        "pic-grew",
        "span.stand",
        {"POP": f"<span class=stand style='{CARD}5rem'></span>" + LAST},
    ),
    "a page that a button changes, with text that doesn't grow": (
        "text-stays",
        "Fixed words",
        {
            "MAIN": "<button onclick=\"document.getElementById('row').innerHTML="
            "'<p style=font-size:15px!important>Fixed words</p>'\">Show</button><div id=row></div>"
        },
    ),
    "a page that a button changes, with words that disappear": (
        "gone-200",
        "Total price",
        {
            "CSS": ".pop{bottom:80px} main{container-type:inline-size}"
            " @container (max-width:20rem){.wide{display:none}}",
            "MAIN": "<button onclick=\"document.getElementById('row').innerHTML="
            "'<p class=wide>Total price</p>'\">Show</button><div id=row></div>",
        },
    ),
    "a picture that grows after a button changes the page": (
        "pic-grew",
        "pic",
        {
            "MAIN": "<button onclick=\"document.getElementById('row').innerHTML="
            "'<span class=pic></span>'\">Large</button><div id=row></div>",
            "CSS": ".pop{bottom:80px} .pic{display:block;background:#999;width:6rem;height:8rem}",
        },
    ),
    "a picture that grows behind a button that shows and hides it": (
        "pic-grew",
        "pic",
        {
            "MAIN": "<button onclick=\"const r=document.getElementById('row');r.innerHTML="
            "r.innerHTML?'':'<span class=pic></span>'\">Details</button><div id=row></div>",
            "CSS": ".pop{bottom:80px}"
            " .pic{display:block;background:#999;font-size:16px;width:6em;height:8em}",
        },
    ),
    "a picture that grows behind a button that Escape closes": (
        "pic-grew",
        "pic",
        {
            "MAIN": "<script>onkeydown=e=>{if(e.key==='Escape')row.innerHTML=''}</script>"
            "<button onclick=\"row.innerHTML=row.innerHTML?'':'<span class=pic></span>'\">Details"
            "</button><p id=n>0</p><div id=row></div><script>setInterval(()=>{"
            "n.textContent=Math.round(parseFloat(getComputedStyle(document.documentElement).fontSize))},5)</script>",
            "CSS": ".pop{bottom:80px} .pic{display:block;background:#999;width:6rem;height:8rem}",
        },
    ),
    "a running time that is gone at large text": (
        "gone-200",
        "10 min so far",
        {
            "MAIN": "<p id=n>10 min so far.</p><script>new ResizeObserver(()=>{let k=parseFloat("
            "getComputedStyle(n).fontSize)>20;n.textContent=k?'':n.textContent}).observe(n)</script>",
            "CSS": ".pop{bottom:80px} #n{font-size:1rem;width:max-content}",
        },
    ),
    "a picture that grows after a like button in a list": (
        "pic-grew",
        "pic",
        {
            "MAIN": "<ul><li><button onclick=\"row.innerHTML='<p>Added words</p>'\">List</button></li>"
            "<li><button onclick=\"row.innerHTML='<span class=pic></span>'\">Grid</button></li></ul>"
            "<div id=row></div>",
            "CSS": ".pop{bottom:80px} .pic{display:block;background:#999;width:6rem;height:8rem}",
        },
    ),
    "a picture that grows after the second of two like buttons": (
        "pic-grew",
        "pic",
        {
            "MAIN": "<div><button onclick=\"row.innerHTML='<p>Added words</p>'\">List"
            "</button><button onclick=\"row.innerHTML='<span class=pic></span>'\">Grid"
            "</button></div><div id=row></div>",
            "CSS": ".pop{bottom:80px} .pic{display:block;background:#999;width:6rem;height:8rem}",
        },
    ),
}
XCSS = (
    ".pop{bottom:80px;padding-top:0} .bx{width:44px;height:44px;padding:0;border:0;min-height:0}"
    " .head{position:relative} .head .bx{position:absolute;right:0;top:0}"
    " .stay{position:sticky;top:0;height:0;z-index:2} .stay .bx{position:absolute;right:0;top:0}"
    " .solid{position:sticky;top:0;height:3rem;min-height:44px;background:#eee;z-index:2}"
    " .solid .bx{position:absolute;right:0;top:0} .clear p{margin-right:46px}"
)
CROSS = "<button class=bx aria-label=Close><svg width=18 height=18><rect width=18 height=18 /></svg></button>"
WIDE = "".join(f"<p>Row {i} {'with words that fill the whole line ' * 3}</p>" for i in range(12))
STACK_STYLE = (
    GROWN + "<style>.stack{display:none} @container (max-width:20rem){.stack{display:block}}</style>"
)
STACKED = (
    STACK_STYLE + "<div class='ui-table stk'><div class=tr><b>Topic</b><span class=wide>0 replies</span>"
    "<span class='cel stack'><span class=cl>Replies</span> <span class=cv>%s</span></span></div></div>"
)


def _stacked(lost: tuple[str, ...], *cells: tuple[str, str]) -> str:
    gone = "".join(f"<p class=wide>{text}</p>" for text in lost)
    new = "".join(
        f"<span class='cel stack'><span class=cl>{name}</span> <span class=cv>{value}</span></span>"
        for name, value in cells
    )
    return STACK_STYLE + f"<div class='ui-table stk'><div class=tr><b>Topic</b>{gone}{new}</div></div>"


FAR = "<div style='display:flex;overflow-x:auto;font-size:1rem'><i style='flex:none;width:{}em'></i>{}</div>"
BELL = "<svg width=20 height=20><rect width=20 height=20 /></svg>"
STACK = "<div class='ui-seg' style='display:flex;flex-direction:column;width:%s'>%s</div>"
TWO = "<button style='width:120px'>Grid</button><button style='width:120px'>List</button>"
LONG = "<button style='width:220px'>Paste a list</button><button style='width:220px'>From a file</button>"
HINTED = (
    "<input id={} placeholder='{}' style='font-size:1rem;width:42%'><script>new ResizeObserver(()=>{{const f=document.querySelector('input');"
    "if(parseFloat(getComputedStyle(f).fontSize)>20)f.placeholder='{}'}}).observe(document.querySelector('input'))</script>"
)
PLACE = (
    "<div class=gf-card style='width:120px;height:160px'><span class=ph style='display:flex;align-items:center;"
    "box-sizing:border-box;width:120px;height:160px;padding:8px;overflow:hidden'>"
    "<span class=nm style='line-height:1.2;font-size:{}'>{}</span></span></div>"
)
TITLE = "<h1 style='font-size:min(2rem,10vw)'>Decks <span class=cn style='font-size:{}'>10</span></h1>"
LONG_SERVER = "The Weekly Commander Table Of Friends And Family"


FOLDED = (
    "<style>#words{{overflow:hidden;font-size:1rem;line-height:1.5;max-height:{}}}#words p{{margin:0}}</style>"
    "<div class='ui-fold folded' id=words><p>First line</p><p>Second line</p><p>Third line</p></div>"
    "<button class=disc aria-expanded=false aria-controls=words {}>Show more</button>"
)


HIDES = "header.topbar .word{display:none}"
LONGEST_SERVER = f"{LONG_SERVER} And {LONG_SERVER}"
DECK_BANNER = "<div class=banner><h1 class=deckname style='font-size:min(2rem,{}vw)'>Atraxa</h1></div>"
DECK_BOX, FOLDER_BOX = "Type the deck's name to confirm", "Type the folder's name to confirm"


def _confirm(label: str, name: str, short: str, width: str) -> dict[str, str]:
    row = _fields(("mb-typed", name, short, width))
    return {"MAIN": f"<label for=mb-typed>{label}</label>{row}"}


def _server(
    name: str, width: int = 700, touch: str = "yes", mark: str = "24px", main: str = "", large: str = HIDES
) -> dict[str, str]:
    return {
        "WIDTH": str(width),
        "TOUCH": touch,
        "MAIN": main or "<p>Plain words</p>",
        "BAR": "<style>header.topbar{container-type:inline-size;position:absolute;top:0;left:0;right:0}"
        f" @container (max-width:36rem){{{large}}}"
        " main{padding-top:90px!important}</style>"
        "<header class=topbar><div class=wrap style='display:flex;gap:8px;align-items:center'>"
        f"<a class=brand href='/' style='display:flex;column-gap:7px'><i class=mark style='width:{mark};height:24px'></i>"
        f"<span class=word style='white-space:nowrap'>{name}</span></a><input id=site-q aria-label=Search"
        " style='font-size:1rem;flex:1;min-width:0'><a href='/account'>AW</a></div></header>",
    }


ACCOUNT = "<h1 style='font-size:min(2rem,10vw)'>Account details</h1><section><h2>This gateway</h2><p>{}</p></section>"


def _fields(*rows: tuple[str, str, str, str]) -> str:
    fields = "".join(
        f"<input id='{at}' placeholder='{full}' data-ph='{short}' style='font-size:1rem;width:{width};box-sizing:border-box'>"
        for at, full, short, width in rows
    )
    return fields + (
        "<script>for(const f of document.querySelectorAll('input[data-ph]')){f.dataset.phFull=f.placeholder;"
        "new ResizeObserver(()=>{f.placeholder=parseFloat(getComputedStyle(f).fontSize)>20?f.dataset.ph:f.dataset.phFull})"
        ".observe(f)}</script>"
    )


CHART = (
    "<style>.x2{{}} @container (max-width:20rem){{.off{{display:none}}}} main{{container-type:inline-size}}</style>"
    "<div class=chart><svg width=300 height=60 style='font-size:1rem'><text x=10 y=40 style='font-size:1rem'>T1</text>"
    "<text x=150 y=40 {} style='font-size:1rem'>T2</text></svg></div>"
)


PLANTED |= {
    "a fold button that opens nothing": (
        "dead-fold",
        "Filters",
        {"POP": ROWS + "<button aria-expanded=false>Filters</button>" + LAST},
    ),
    "a fold button covered at large text only": (
        "pop-end",
        "Filters",
        {
            "POP": ROWS + "<style>.fb{container-type:inline-size;position:relative} .fb i{display:none;"
            "position:absolute;inset:0;background:#eee} @container (max-width:20rem){.fb i{display:block}}"
            "</style><div class=fb><button aria-expanded=false"
            " onclick=\"this.setAttribute('aria-expanded','true')\">Filters</button><i></i></div>" + LAST
        },
    ),
    "a Close button that scrolls away": (
        "close-away",
        "bx",
        {"CSS": XCSS, "POP": f"<div class=head><h2>New deck</h2>{CROSS}</div>" + ROWS + LAST},
    ),
    "words under the Close button's corner": (
        "close-covers",
        "with words",
        {"CSS": XCSS, "POP": f"<div class=stay>{CROSS}</div>" + WIDE + LAST},
    ),
    "a small Close button with words in its 44 px corner": (
        "close-covers",
        "with words",
        {
            "CSS": XCSS
            + " .stay .bx{width:20px;height:20px;right:12px;top:12px} .near p{margin-right:36px;word-break:break-all}",
            "POP": f"<div class=stay>{CROSS}</div><div class=near>{WIDE}</div>" + LAST,
        },
    ),
    "a long title under the Close button of its own bar": (
        "close-covers",
        "New deck",
        {
            "CSS": XCSS,
            "POP": "<div class=solid style='white-space:nowrap'>New deck with a long title that runs right under"
            f" the corner{CROSS}</div>" + ROWS + LAST,
        },
    ),
    "rows seen through the Close button's clear bar": (
        "close-covers",
        "with words",
        {"CSS": XCSS + " .solid{background:none}", "POP": f"<div class=solid>{CROSS}</div>" + WIDE + LAST},
    ),
    "a picture under the Close button's corner": (
        "close-covers",
        "pic",
        {
            "CSS": XCSS,
            "POP": f"<div class=stay>{CROSS}</div><span class=pic style='{CARD}auto'></span>" + LAST,
        },
    ),
    "a Close button that stays at the left": (
        "close-away",
        "bx",
        {
            "CSS": XCSS + " .stay .bx{right:auto;left:0} .clear p{margin:0 0 12px 46px}",
            "POP": f"<div class=stay>{CROSS}</div><div class=clear>{WIDE}</div>" + LAST,
        },
    ),
    "a Close button behind another round button": (
        "close-away",
        "bx",
        {
            "CSS": XCSS,
            "POP": f"<div class=stay>{CROSS.replace('Close', 'Remove')}</div><div class=head>{CROSS}</div>"
            f"<div class=clear>{WIDE}</div>" + LAST,
        },
    ),
    "a hint that disappears": (
        "gone-200",
        "Sample deck",
        {
            "MAIN": GROWN + "<style>@container (max-width:20rem){#n::placeholder{color:transparent}}</style>"
            "<input id=n placeholder='Sample deck' style='font-size:1rem'>",
        },
    ),
    "an icon that disappears with its plain box": (
        "gone-200",
        "svg",
        {
            "MAIN": GROWN
            + "<div class=wide><svg width=18 height=18><rect width=18 height=18 /></svg></div><p>Words</p>"
        },
    ),
    "a small picture that disappears": (
        "gone-200",
        "img",
        {
            "MAIN": GROWN
            + "<p>Sort <img class=wide alt='' width=20 height=20 src='data:image/gif;base64,R0lGODlhAQABAAAAACw='></p>"
        },
    ),
    "words moved off the screen": (
        "gone-200",
        "Price",
        {
            "MAIN": GROWN
            + "<style>@container (max-width:20rem){.off{position:absolute;left:-9999px}}</style>"
            "<p class=off>Price</p><p>Type</p>",
        },
    ),
    "words that turn transparent": (
        "gone-200",
        "Price",
        {
            "MAIN": GROWN + "<style>@container (max-width:20rem){.off{color:transparent}}</style>"
            "<p class=off>Price</p><p>Type</p>",
        },
    ),
    "small words that show only at large text": (
        "text-stays",
        "Price: low",
        {
            "MAIN": GROWN
            + "<style>.narrow{display:none} @container (max-width:20rem){.narrow{display:block}}</style>"
            "<p class=wide>Price</p><p class=narrow style='font-size:14px'>Price: low</p>",
        },
    ),
    "a count far from any heading": (
        "text-stays",
        "12 cards",
        {
            "MAIN": "<span class=cn style='font-size:min(1rem,5.05vw)'>12 cards in all</span>"
            "<div><h2 style='font-size:max(1rem,min(1.2rem,6vw))'>Cards</h2></div>",
        },
    ),
    "a box's only button at the left": ("box-button", "Save changes", {"POP": f"<p>Words</p>{ONLY}"}),
    "a box's only button in the middle": (
        "box-button",
        "Save changes",
        {"POP": f"<p>Words</p><div style='text-align:center'>{ONLY}</div>"},
    ),
    "a stacked switch in a pop-up whose line holds it": (
        "seg-wrap",
        "ui-seg",
        {"POP": STACK % ("100%", TWO) + ROWS + LAST},
    ),
    "text that grows 1.75 times": (
        "text-stays",
        "Nearly doubled",
        {"MAIN": "<p style='font-size:max(16px,1rem)'>Nearly doubled</p>"},
    ),
    "fixed text in a section heading at its limit": (
        "text-stays",
        "Fixed",
        {
            "MAIN": "<h2 style='font-size:max(1rem,min(1.2rem,6vw))'>Cards <span style='font-size:14px'>Fixed</span></h2>"
        },
    ),
    "a member's name on its summary that never grows": (
        "text-stays",
        "Longname",
        {"MAIN": MEMBER % "28px"},
    ),
    "a picture that grows in a dashboard tile": (
        "pic-grew",
        "pic",
        {"MAIN": f"<div class=wdg><span class=pic style='{CARD}5rem'></span></div>"},
    ),
    "a sub-heading below the text": (
        "text-stays",
        "Below",
        {"MAIN": "<h3 style='font-size:min(1.05rem,6vw)'>Below the text</h3>"},
    ),
    "a sub-heading that never grows": (
        "text-stays",
        "Never",
        {"MAIN": "<h3 style='font-size:28px'>Never grows</h3>"},
    ),
    "a section heading a little below the text": (
        "text-stays",
        "Nearly",
        {"MAIN": "<h2 style='font-size:min(1.2rem,27px)'>Nearly the text</h2>"},
    ),
    "a sub-heading a little below the text": (
        "text-stays",
        "Nearly",
        {"MAIN": "<h3 style='font-size:min(1.05rem,25px)'>Nearly the text</h3>"},
    ),
    "a section heading below the text": (
        "text-stays",
        "Below",
        {"MAIN": "<h2 style='font-size:min(1.2rem,6vw)'>Below the text</h2>"},
    ),
    "a deck name below the text": (
        "text-stays",
        "Below",
        {"MAIN": "<div class=banner><h1 class=deckname style='font-size:min(1.357rem,6vw)'>Below</h1></div>"},
    ),
    "text that grows 1.95 times": (
        "text-stays",
        "Nearly doubled",
        {"MAIN": "<p style='font-size:calc(.95rem + .7px)'>Nearly doubled</p>"},
    ),
    "a field whose type grows 1.75 times": (
        "text-stays",
        "Deck name",
        {"MAIN": "<input aria-label='Deck name' style='font-size:max(16px,1rem)'>"},
    ),
    "one of two like words that disappears": (
        "gone-200",
        "Price",
        {"MAIN": GROWN + "<p class=wide>Price</p><p>Price</p>"},
    ),
    "words that leave only their name for screen readers": (
        "gone-200",
        "Search",
        {
            "MAIN": GROWN
            + "<button aria-label=Search><span class=wide>Search</span><svg width=20 height=20></svg></button>"
        },
    ),
    "a button without words that disappears": (
        "gone-200",
        "Menu",
        {
            "MAIN": GROWN
            + f"<button class=wide aria-label=Menu>{CROSS[CROSS.index('<svg') : CROSS.index('</button')]}</button><p>Words</p>"
        },
    ),
    "an icon that disappears from its button": (
        "gone-200",
        "svg",
        {
            "MAIN": GROWN
            + "<button><svg class=wide width=18 height=18><rect width=18 height=18 /></svg> Sort</button>"
        },
    ),
    "a lock sign that disappears while its button is still locked": (
        "gone-200",
        "svg",
        {"MAIN": GROWN + LOCKED.replace("class=lk", "class='lk wide'")},
    ),
    "a lock hint's sign that disappears while the hint shows": (
        "gone-200",
        "svg",
        {"MAIN": GROWN + LOCKED.replace("<svg width", "<svg class=wide width", 1)},
    ),
    "a hint that turns into another": (
        "gone-200",
        "Sample deck",
        {
            "MAIN": "<input id=n placeholder='Sample deck' style='font-size:1rem'><script>new ResizeObserver(()=>{"
            "if(parseFloat(getComputedStyle(n).fontSize)>20)n.placeholder='Deck name'}).observe(n)</script>",
        },
    ),
    "words far along a strip that disappear": (
        "gone-200",
        "Far card",
        {"MAIN": GROWN + FAR.format(180, "<p class=wide>Far card</p><p>Next</p>")},
    ),
    "a button that leaves only another button's words": (
        "gone-200",
        "Alerts",
        {
            "MAIN": GROWN
            + f"<button class=wide aria-label=Alerts>{BELL}</button><button>{BELL} Alerts off</button>"
        },
    ),
    "an icon button that leaves only a like button in words": (
        "gone-200",
        "Delete",
        {
            "MAIN": GROWN
            + f"<button class=wide aria-label=Delete>{BELL}</button><p>Words</p><button>Delete</button>"
        },
    ),
    "an icon link to nowhere beside another in words": (
        "gone-200",
        "Delete",
        {
            "MAIN": GROWN
            + f"<a class='btn wide' href='#' aria-label=Delete>{BELL}</a><a class=btn href='#'>Help</a>"
        },
    ),
    "an icon button that leaves only a like button switched off": (
        "gone-200",
        "Delete",
        {
            "MAIN": GROWN
            + "<style>.side{display:none} @container (max-width:20rem){.side{display:block!important}}</style>"
            + f"<button class=wide aria-label=Delete>{BELL}</button><p>Words</p>"
            + "<button class=side disabled>Delete</button>"
        },
    ),
    "a chart label that disappears": ("gone-200", "T2", {"MAIN": CHART.format("class=off")}),
    "a value lost beside a cell that held its number before": (
        "gone-200",
        '"1"',
        {
            "MAIN": GROWN + "<div class='ui-table stk'><div class=tr><b>Sol Ring</b><span class=wide>1</span>"
            "<span class=cel><span class=cl>MV</span> <span class=cv>1</span></span></div></div>"
        },
    ),
    "a value that stands in its cell only as part of another": (
        "gone-200",
        "0 replies",
        {"MAIN": STACKED % "12 · 0 views"},
    ),
    "two values lost and one new cell": (
        "gone-200",
        "2 days ago",
        {"MAIN": _stacked(("2 days ago", "Changed 2 days ago"), ("Changed", "2 days ago"))},
    ),
    "a lost value that is only the name of a new cell": (
        "gone-200",
        "Commander",
        {"MAIN": _stacked(("Commander",), ("Commander", "Not set"))},
    ),
    "a lost value whose new cell holds a like word": (
        "gone-200",
        "Plains",
        {"MAIN": _stacked(("Plains",), ("Land", "Plain"))},
    ),
    "one of three lost parts has no cell": (
        "gone-200",
        "ABC",
        {"MAIN": _stacked(("Creature — Elf · ABC · 12",), ("Type", "Creature — Elf"), ("Number", "12"))},
    ),
    "a caption whose new cell has another value": (
        "gone-200",
        "Archidekt",
        {"MAIN": _stacked(("<i>Archidekt</i> alice",), ("Archidekt", "not linked"))},
    ),
    "an arrow whose link shows no words": (
        "gone-200",
        "›",
        {
            "MAIN": GROWN
            + "<p>Row <a href='/n' aria-label=Details>&nbsp;<b class=wide>›</b><svg width=20 height=20></svg></a></p>"
        },
    ),
    "a sign lost beside words that stood there before": (
        "gone-200",
        "↑",
        {"MAIN": GROWN + "<p>Row <a href='/n'><b class=wide>↑</b> <span>Price</span></a></p>"},
    ),
    "a value that its named cell does not repeat": ("gone-200", "0 replies", {"MAIN": STACKED % "none"}),
    "a chart label whose group disappears": (
        "gone-200",
        "T2",
        {
            "MAIN": GROWN
            + "<div class=chart><svg width=300 height=60><text x=10 y=40 style='font-size:1rem'>T1</text>"
            "<g class=wide><text x=150 y=40 style='font-size:1rem'>T2</text></g></svg></div>"
        },
    ),
    "a count that grows less than its title": (
        "text-stays",
        "10",
        {"MAIN": TITLE.format("min(1.1rem,17px)")},
    ),
    "a count beside a title under its limit": (
        "text-stays",
        "10",
        {"MAIN": TITLE.replace("10vw", "9vw").format(".55em")},
    ),
    "a deck name under its limit": (
        "text-stays",
        "Atraxa",
        {
            "MAIN": "<div class=banner><h1 class=deckname style='font-size:min(1.357rem,5.5vw)'>Atraxa</h1></div>"
        },
    ),
    "a deck name's limit on another title": (
        "text-stays",
        "Atraxa",
        {"MAIN": "<h1 style='font-size:max(1rem,min(1.357rem,6vw))'>Atraxa</h1>"},
    ),
    "an approved hint in a field that is not on the list": (
        "gone-200",
        "Set name or code",
        {"MAIN": _fields(("f-a", "Set name or code", "Set or code", "120px"))},
    ),
    "an approved field with another short hint": (
        "gone-200",
        "destroy target",
        {"MAIN": _fields(("f-o", "destroy target", "target", "120px"))},
    ),
    "an approved short hint where the full one fits": (
        "gone-200",
        "destroy target",
        {"MAIN": _fields(("f-o", "destroy target", "destroy", "300px"))},
    ),
    "the shortest hint where the middle one fits": (
        "gone-200",
        "Set name or code",
        {"MAIN": _fields(("p-s", "Set name or code", "Set", "200px"))},
    ),
    "a name in an empty place with room to grow": (
        "text-stays",
        "Sol Ring",
        {"MAIN": PLACE.format("min(1rem,18px)", "Sol Ring")},
    ),
    "a name in an empty place broken at large text": (
        "place-name",
        "Reclamation",
        {"MAIN": PLACE.format("1rem;word-break:break-all", "Reclamation")},
    ),
    "a small text that is no name in an empty place": (
        "text-stays",
        "Artifact",
        {"MAIN": PLACE.replace("class=nm", "class=ty").format("min(1rem,18px)", "Artifactlandcreature")},
    ),
    "a server name left out where it fits": ("server-name", "Home Table", _server("Home Table")),
    "a server name left out with a mouse": ("server-name", LONG_SERVER, _server(LONG_SERVER, touch="no")),
    "a server name left out on a wider touch screen": (
        "server-name",
        LONG_SERVER,
        _server(LONG_SERVER, width=900),
    ),
    "a folded text with half a line": ("cut-200", "Third line", {"MAIN": FOLDED.format("105px", "")}),
    "a folded text without its button": ("cut-200", "Third line", {"MAIN": FOLDED.format("84px", "hidden")}),
    "a server name cut short": (
        "server-name",
        "Home Table",
        _server(
            "Home Table", large="header.topbar .word{max-width:3ch;overflow:hidden;text-overflow:ellipsis}"
        ),
    ),
    "a server name that does not grow": (
        "server-name",
        "Home Table",
        _server("Home Table", large="header.topbar .word{font-size:14px!important}"),
    ),
    "a long server name left out at 599 px": (
        "server-name",
        LONG_SERVER,
        _server(LONG_SERVER, width=599),
    ),
    "a long server name left out at 885 px": (
        "server-name",
        LONGEST_SERVER,
        _server(LONGEST_SERVER, width=885),
    ),
    "a deck name under its limit on a wide screen": (
        "text-stays",
        "Atraxa",
        {"MAIN": DECK_BANNER.format("4.5"), "WIDTH": "700"},
    ),
    "a mark beside a title that is no count": (
        "text-stays",
        "new",
        {"MAIN": TITLE.format(".55em").replace("10</span>", "new</span>")},
    ),
    "a name in an empty place one size under double": (
        "text-stays",
        "Stone Raven",
        {"MAIN": PLACE.format("min(1rem,24px);line-height:1.25", "Stone Raven Grove Storm")},
    ),
    "a folder's hint in a deck's box": (
        "gone-200",
        "My own deck",
        _confirm(DECK_BOX, "My own deck of dragons and more", "Folder name", "220px"),
    ),
    "a deck's hint in a folder's box": (
        "gone-200",
        "My own folder",
        _confirm(FOLDER_BOX, "My own folder of dragons and more", "Deck name", "220px"),
    ),
    "neither server name nor logo": ("server-name", LONG_SERVER, _server(LONG_SERVER, mark="0px")),
    "a server name missing on Account details": (
        "server-name",
        LONG_SERVER,
        _server(LONG_SERVER, main=ACCOUNT.format("Version 1")),
    ),
    "the printings hint in another field": (
        "gone-200",
        "Filter by set",
        {"MAIN": HINTED.format("other-q", "Filter by set name or code", "Set or code")},
    ),
    "a title that stops under its limit": (
        "text-stays",
        "Page title",
        {"MAIN": "<h1 style='font-size:min(1.4rem,8vw)'>Page title</h1>"},
    ),
    "an approved hint in another field": (
        "gone-200",
        "Cards and decks",
        {"MAIN": HINTED.format("other-q", "Cards and decks", "Search")},
    ),
    "another hint in an approved field": (
        "gone-200",
        "Cards and decks",
        {"MAIN": HINTED.format("site-q", "Cards and decks", "Find")},
    ),
    "words moved out of reach in a sideways strip": (
        "gone-200",
        "Price",
        {
            "MAIN": "<style>main{container-type:inline-size}"
            " @container (max-width:20rem){.off{position:absolute;left:-9999px}}</style>"
            "<div style='overflow-x:auto;position:relative'><div style='width:800px'>"
            "<p class=off>Price</p><p>Words</p></div></div>"
        },
    ),
    "a fixed count in a heading at its limit": (
        "text-stays",
        "12 cards",
        {
            "MAIN": "<h2 style='font-size:22px'>Deck <span class=cn style='font-size:11px'>12 cards</span></h2>"
        },
    ),
    "one of two pictures that disappears": (
        "gone-200",
        "pic",
        {
            "MAIN": GROWN
            + f"<span class='pic wide' style='{CARD}92px'></span><span class=pic style='{CARD}92px'></span>"
        },
    ),
}
GUARD = (
    "<button data-guard disabled>Apply</button><script>const guard = document.querySelector('[data-guard]');"
    "const lock = (shut) => { guard.disabled = shut; const said = document.getElementById('said');"
    " if (said) said.hidden = shut; };"
    "window.MtgGuard = {restart: () => lock(true)};"
    "document.addEventListener('pointermove', () => setTimeout(() => lock(false), 200));</script>"
)
PLANTED["words that disappear only while the buttons are unlocked"] = (
    "gone-200",
    "Ready to send",
    {
        "MAIN": "<style>main{container-type:inline-size} [hidden]{display:none!important}"
        " @container (max-width:20rem){.off{display:none}}</style><p class=off id=said hidden>Ready to send</p>"
        + GUARD
    },
)
SOUND = {
    "a printing's picture drawn anew while its filter opens": {
        "CSS": ".pop{bottom:80px} .ppbig{position:absolute;right:0;top:0;width:120px;height:60px;background:#999}",
        "MAIN": "<style>#sc{position:fixed;inset:0;background:#fff;z-index:8} #sc[hidden]{display:none}</style>"
        '<div class=pppreview><span class=ppbig>Sol Ring printing</span></div><button aria-haspopup=menu onclick="'
        "document.querySelector('.pppreview').innerHTML='<span class=ppbig>Sol Ring printing</span>';"
        "document.getElementById('sc').hidden=false\">"
        "Finish</button><div id=sc hidden><p>Any finish</p></div>"
        "<script>addEventListener('keydown',(e)=>{if(e.key==='Escape')document.getElementById('sc').hidden=true})</script>",
    },
    "a page's link that moves from one menu to another": {
        "MAIN": GROWN
        + "<style>.side{display:none} @container (max-width:20rem){.side{display:block}}</style>"
        + "<nav class=wide><a href='/b' aria-current=page>Binder</a></nav>"
        + "<nav class=side><a href='/b' aria-current=page><b>Binder</b></a></nav>"
        + "<h1 class=wide style='font-size:1rem'>Binder</h1><h1 style='font-size:1rem'>All cards</h1>"
    },
    "a stack's picture as wide as its narrower column": {"MAIN": COLUMN % "100%"},
    "a stack's picture as wide as half the narrower page": {"MAIN": HALF % "calc(50% - .375rem)"},
    "a lone stack's picture as wide as half the narrower page": {"MAIN": ALONE % "calc(100% - 10px)"},
    "a printing with its words beside it": {"MAIN": ASIDE % "290px"},
    "a label that moves to its second place while other words fold": {
        "MAIN": (TWIN % ("", "Color")).replace(
            "<p class=wide>Color tags</p>",
            "<button class=late aria-expanded=false aria-controls=pn>Tabs</button><div id=pn class=wide>Color tags</div>",
        )
    },
    "a printing that makes room for its button": {"MAIN": PRINTING % "max-content"},
    "a page title the menu keeps while the part's title stands": {
        "MAIN": GROWN
        + HERE % ("<a href='/b' aria-current=page>Binder</a>", "<h1 style='font-size:1rem'>All cards</h1>")
    },
    "words that stay while the buttons are unlocked": {
        "MAIN": "<style>[hidden]{display:none!important}</style><p id=said hidden>Ready to send</p>" + GUARD
    },
    "a page whose lock opens between two readings": {
        "MAIN": "<p id=hint>Locked for a moment</p><script>const hint = document.getElementById('hint');"
        "window.MtgGuard = {restart() { hint.hidden = false; }};"
        "addEventListener('resize', () => { hint.hidden = true; });</script>"
    },
    "a button that unlocks while the page is read": {"MAIN": UNLOCKS},
    "a button that becomes a link in the side menu": {
        "MAIN": GROWN
        + "<style>.side{display:none} @container (max-width:20rem){.side{display:block!important}}</style>"
        + f"<button class=wide aria-label=Alerts>{BELL}</button><a class='btn side' href='/n'>{BELL} Alerts</a>"
    },
    "a value that moves into its named cell": {"MAIN": STACKED % "0"},
    "one line whose parts move into two named cells": {
        "MAIN": _stacked(
            ("Creature — Elf 2/2 · ABC · 12",),
            ("Type", "<span>Creature — Elf <span class=muted>2/2</span></span>"),
            ("Set · number", "ABC · 12"),
        )
    },
    "one line whose parts move into labels of one cell": {
        "MAIN": _stacked(("In deck · In price",), ("Flags", "<i>In deck</i> <i>In price</i>"))
    },
    "two like rows whose values each have a new cell": {
        "MAIN": _stacked(("0 replies",), ("Replies", "0")) + _stacked(("0 replies",), ("Replies", "0"))
    },
    "values that move into cells named in the plural": {
        "MAIN": _stacked(
            ("1 match", "1 loss", "in 7 days"), ("Matches", "1"), ("Losses:", "1"), ("Change", "7 days")
        )
    },
    "a caption that becomes the name of its value's cell": {
        "MAIN": _stacked(
            ("<i>Archidekt</i> alice", "Last seen <time>today</time>"),
            ("Archidekt", "<b>Linked</b> alice"),
            ("Last seen", "today"),
        )
    },
    "an arrow that becomes words in its link": {
        "MAIN": STACK_STYLE
        + "<p>Row <a href='/n' aria-label=Details><b class=wide>›</b><span class=stack>Details</span></a></p>"
    },
    "an icon that moves with its words": {
        "MAIN": GROWN
        + "<style>.low{display:none} @container (max-width:20rem){.low{display:block}}</style>"
        + f"<p class=wide><span>{BELL} On</span></p><p class=low><span>{BELL} On</span></p>"
    },
    "a title with a name of its own class": {
        "MAIN": "<h1 style='font-size:min(2rem,10vw)'>Deck <span class=n>Atraxa</span></h1>"
    },
    "a chart that keeps its labels": {"MAIN": CHART.format("")},
    "a count that keeps its title's limit": {"MAIN": TITLE.format(".55em")},
    "a count at its title's own size": {"MAIN": TITLE.format("1em")},
    "a deck name at its limit": {
        "MAIN": "<div class=banner><h1 class=deckname style='font-size:max(1rem,min(1.357rem,6vw))'>Atraxa</h1></div>"
    },
    "approved short hints where the longer ones don't fit": {
        "MAIN": _fields(
            ("p-s", "Set name or code", "Set", "70px"),
            ("f-o", "destroy target", "destroy", "130px"),
            ("p-t", "Creature, Goblin, Equipment…", "Goblin, Equipment…", "300px"),
            ("mb-ref", "Archidekt link or deck ID", "Link or ID", "150px"),
        )
    },
    "a name in an empty place at the largest size that holds": {
        "MAIN": PLACE.format("min(1rem,17px)", "Reclamation Sage")
        + "<script>addEventListener('resize',()=>{const n=document.querySelector('.nm');"
        "if(parseFloat(getComputedStyle(n).fontSize)>17)n.style.setProperty('font-size','17px','important')})</script>"
    },
    "a folded text with its button": {"MAIN": FOLDED.format("84px", "")},
    "a deck name at its limit on a wide screen": {"MAIN": DECK_BANNER.format("5"), "WIDTH": "700"},
    "a long server name left out at 600 px": _server(LONG_SERVER, width=600),
    "a long server name left out at 884 px": _server(LONGEST_SERVER, width=884),
    "a folder's short hint where the middle one doesn't fit": _confirm(
        FOLDER_BOX, "My own folder of dragons and more", "Name", "158px"
    ),
    "a long server name left out on a small touch screen": _server(LONG_SERVER),
    "a server name on Account details": _server(LONG_SERVER, main=ACCOUNT.format(LONG_SERVER)),
    "a title at its written limit": {"MAIN": "<h1 style='font-size:min(2rem,10vw)'>Page title</h1>"},
    "the search field's approved short hint": {"MAIN": HINTED.format("site-q", "Cards and decks", "Search")},
    "the contest field's approved short hint": {
        "MAIN": HINTED.format("dx-ec", U.M.CONTEST_HINT, "Contest link")
    },
    "the delete box's approved short hint": {"MAIN": HINTED.format("mb-typed", "Sample deck", "Deck name")},
    "words far along a strip": {"MAIN": FAR.format(100, "<p>Far card</p>")},
    "a button that moves into the side menu with its words": {
        "MAIN": GROWN
        + "<style>.side{display:none} @container (max-width:20rem){.side{display:block!important}}</style>"
        + f"<button class=wide aria-label='Alerts, 2 new'>{BELL}</button>"
        + f"<button class=side aria-label='Alerts, 2 new'>{BELL} Alerts 2</button>"
    },
    "a Close button that stays, with a clear corner": {
        "CSS": XCSS,
        "POP": f"<div class=stay>{CROSS}</div><div class=clear>{WIDE}</div>" + LAST,
    },
    "a Close button on a solid title bar that stays": {
        "CSS": XCSS,
        "POP": f"<div class=solid>New deck{CROSS}</div>" + WIDE + LAST,
    },
    "a page that a button changes, with a word that shows for a moment": {
        "MAIN": "<button onclick=\"row.innerHTML='<p>Copied</p>';setTimeout(()=>{row.innerHTML='<p>Copy</p>'},"
        'row.dataset.n?0:120);row.dataset.n=1">Copy it</button><div id=row></div>',
    },
    "a stacked switch beside words that need the room": {
        "POP": "<div style='display:flex;gap:8px'><span>Show the cards of this deck as a</span>"
        + STACK % ("150px;flex:none", TWO.replace("120px", "140px"))
        + "</div>"
        + LAST,
    },
    "a box's only button at its bottom right": {
        "POP": f"<p>Words</p><div style='text-align:right'>{LAST}</div>"
    },
    "a stacked switch where one line is too narrow": {"POP": STACK % ("100%", LONG) + ROWS + LAST},
    "a member's name on its summary at its written limit": {
        "MAIN": MEMBER % "max(1rem,min(1.2rem,6vw))",
    },
    "a dashboard tile of a card's shape": {
        "MAIN": "<div class=wdg style='width:5rem;height:calc(5rem*88/63);background:#999'>4</div>",
    },
    "a sub-heading at its written limit": {
        "MAIN": "<h3 style='font-size:max(1rem,min(1.05rem,6vw))'>Cards</h3>",
    },
    "a section heading at its written limit": {
        "MAIN": "<h2 style='font-size:max(1rem,min(1.2rem,6vw))'>Cards</h2>",
    },
    "words that move below": {
        "MAIN": "<style>main{container-type:inline-size} .two{display:flex}"
        " @container (max-width:20rem){.two{display:block}}</style>"
        "<div class=two><p>Price</p><p>Type</p></div>",
    },
    "a picture that keeps its size": {"MAIN": f"<span class=pic style='{CARD}92.4px'></span>"},
    "a table and a post's head of a card's shape": {
        "MAIN": "<div class=ui-table><div class=tr>Added a card</div></div>"
        "<div class=ph><span class=avatar>A</span> alice</div>",
        "CSS": ".pop{bottom:80px} .ui-table,.ph{background:#eee;font-size:1rem;width:6.3em;height:8.8em}",
    },
    "a running time that moves on": {
        "MAIN": "<p id=n>10 min so far.</p><script>new ResizeObserver(()=>{let k=parseFloat("
        "getComputedStyle(n).fontSize)>20;n.textContent=k?'11 min so far.':n.textContent})"
        ".observe(n)</script>",
        "CSS": ".pop{bottom:80px} #n{font-size:1rem;width:max-content}",
    },
    "a late answer that scrolls an opened part into view": {
        "POP": ROWS + "<button aria-expanded=false onclick=\"this.setAttribute('aria-expanded','true');"
        "const b=this.closest('.pop'),t=performance.now(),go=()=>{b.scrollTop=b.scrollHeight;"
        'if(performance.now()-t<400)requestAnimationFrame(go)};go()">Rulings</button>' + LAST,
    },
    "a page that a button changes": {
        "MAIN": "<button onclick=\"document.getElementById('row').innerHTML="
        "'<p>Added words</p><span class=pic></span>'\">Show</button><div id=row></div>",
        "CSS": ".pop{bottom:80px} .pic{display:block;background:#999;width:90px;height:126px}",
    },
}


HOLD = (
    "<div class=bxhold style='position:sticky;top:-8px;height:0;z-index:3'><i style='position:absolute;top:0;right:-8px;"
    "width:{};height:60px;background:#eee'></i><button class=bx aria-label=Close style='position:absolute;top:8px;"
    "right:0;width:44px;height:44px;border:0;border-radius:50%;background:none'>×</button></div>"
    "<h2 style='margin:60px 60px 10px 0;font-size:1rem'>Title</h2>"
)
FULL = "".join(
    f"<p style='text-align:justify;text-align-last:justify'>Row number {i} runs to the end</p>"
    for i in range(20)
)
PANE = "<div style='height:120px;overflow:auto'><p style='height:{}px'>Words</p><button class=primary>Use this</button></div>"
FIELD = "<div class=xpane style='height:200px;overflow:{}'><textarea style='display:block;box-sizing:border-box;width:100%;font-size:1rem;height:{}px'>1 Opt</textarea></div>"
PLANTED |= {
    "rows cut at their end beside the Close button's own ground": (
        "close-cuts",
        "Row number",
        {"POP": HOLD.format("60px") + FULL + LAST},
    ),
    "a pane's main button out of sight when it opens": (
        "act-away",
        "Use this",
        {"POP": PANE.format(200) + LAST},
    ),
    "a field that ends below its pane": (
        "field-pane",
        "textarea",
        {"POP": FIELD.format("hidden", 240) + LAST},
    ),
    "a field that ends high above its pane's end": (
        "field-pane",
        "textarea",
        {"POP": FIELD.format("hidden", 90) + LAST},
    ),
}
SOUND |= {
    "a message that fades only where it was scrolled away": {
        "POP": "<div id=roll tabindex=0 style='height:120px;overflow:auto;background:#fff'>"
        + "<p>Words of a long message</p>" * 9
        + "</div><script>const roll = document.getElementById('roll'); roll.addEventListener('scroll', () => {"
        "roll.style.maskImage = roll.scrollTop > 1 ? 'linear-gradient(to top, #000 calc(100% - 24px), transparent)'"
        " : 'none'; });</script>" + LAST,
    },
    "a pop-up's title with one long word, held at the text size": {
        "MAIN": "<script>const fit = () => { document.getElementById('held').style.zoom = parseFloat(getComputedStyle("
        "document.documentElement).fontSize) > 20 ? 0.8 : 1; }; setTimeout(fit); new ResizeObserver(fit)"
        ".observe(document.documentElement); addEventListener('resize', fit)</script><h2 id=held style="
        "'font-size:max(1rem,min(1.25rem,10vw));overflow-wrap:break-word'>Donaudampfschifffahrtsgesellschaft</h2>"
    },
    "fold buttons that are locked": {
        "POP": ROWS + "<button aria-expanded=false disabled>Rulings</button>"
        "<button aria-expanded=false aria-disabled=true>Prices</button>" + LAST,
    },
    "two folds that open late and close each other": {
        "POP": ROWS + "<script>function one(b){setTimeout(()=>document.querySelectorAll('.fo').forEach((o)=>"
        "o.setAttribute('aria-expanded',String(o===b&&o.getAttribute('aria-expanded')==='false'))),30)}</script>"
        "<button class=fo aria-expanded=false onclick='one(this)'>Rulings</button>"
        "<button class=fo aria-expanded=false onclick='one(this)'>Prices</button>" + LAST,
    },
    "rows that go away under a strip over the whole width": {"POP": HOLD.format("100vw") + FULL + LAST},
    "a pane that shows its main button when it opens": {"POP": PANE.format(20) + ROWS + LAST},
    "a field as high as its pane": {"POP": FIELD.format("hidden", 195) + ROWS + LAST},
}


def _run(parts: dict[str, str], modes=U.MODES, seen=(), dead=(), ask: str = "") -> dict:
    from playwright.sync_api import sync_playwright

    exe = _chromium_path()
    if exe == "missing":
        pytest.skip("no Chromium available for Playwright")
    html, parts = PAGE, dict(parts)
    width, touch = int(parts.pop("WIDTH", "360")), parts.pop("TOUCH", "") == "yes"
    for key, text in {**GOOD, **parts}.items():
        html = html.replace(key, text, 1)
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=exe, args=["--no-sandbox"])
        page = browser.new_page(viewport={"width": width, "height": 640}, has_touch=touch, is_mobile=touch)
        page.set_content(html)
        page.evaluate(U.LIB)
        got = page.evaluate(
            ask or "(o) => window.__pp.run(o)", U.options(("light",), modes, list(seen), 60_000, dead=dead)
        )
        browser.close()
    return got


def test_a_sound_page_and_pop_up_pass() -> None:
    got = _run({})
    assert got["found"] == [], got["found"]
    assert got["stuck"] == []
    assert {row["mode"] for row in got["popups"]} == {m["key"] for m in U.MODES}
    assert all(row["steps"] > 0 and row["items"] > 20 for row in got["popups"])


@pytest.mark.parametrize("clears", [True, False])
def test_a_message_that_clears_itself_is_not_a_pop_up_left_open(clears: bool) -> None:
    later = "setTimeout(()=>{document.getElementById('said').textContent=''},1500)" if clears else ""
    row = f"<button onclick=\"document.getElementById('said').textContent='Copied';{later}\">Copy</button><span id=said role=status style='position:absolute;font-size:2rem'></span>"
    left = _run(
        {"MAIN": row},
        ask="async () => { const P = window.__pp; P.mark(); document.getElementById('said').previousElementSibling.click(); return P.closeAll(); }",
    )
    assert left == ([] if clears else ["span#said"])


def test_a_close_button_that_stays_in_view_passes() -> None:
    shut = "<div style='position:sticky;top:0;height:0'><button aria-label=Close>×</button></div>"
    end = "<button aria-label='Close-up picture'>Look</button>" + ROWS + "<button>Close</button>"
    got = _run({"POP": shut + "<p>Title</p>" + end}, modes=U.MODES[:1])
    assert [f for f in got["found"] if f["kind"] == "close-gone"] == [], got["found"]


@pytest.mark.parametrize("fault", list(PLANTED))
def test_each_planted_fault_is_found(fault: str) -> None:
    kind, words, parts = PLANTED[fault]
    got = _run(parts)
    hits = [f for f in got["found"] if f["kind"] == kind and words in f["el"]]
    assert hits, (fault, got["found"])


@pytest.mark.parametrize("page", list(SOUND))
def test_each_sound_page_stays_silent(page: str) -> None:
    got = _run(SOUND[page])
    assert got["found"] == [], got["found"]
    if page.startswith("a page that a button"):
        assert [c for c in got["changed"] if "[200% text]" in c], got["changed"]


def test_a_page_whose_buttons_never_unlock_is_reported() -> None:
    assert _run({"MAIN": GUARD.replace("lock(false)", "lock(true)")})["stuck"] == ["its buttons never unlock"]
    assert _run({"MAIN": GUARD})["stuck"] == []


def test_a_pop_up_known_from_an_earlier_page_is_still_compared() -> None:
    parts = PLANTED["words that disappear from a pop-up"][2]
    before = _run(parts, U.MODES[:1])
    got = _run(parts, seen=before["seen"])
    assert [f for f in got["found"] if f["kind"] == "gone-200"], got["found"]


def test_a_press_that_makes_the_page_wider_than_the_screen_is_found() -> None:
    wide = "document.getElementById('wide').style.width='500px'"
    parts = {"MAIN": f'<button aria-haspopup=menu onclick="{wide}">Tag…</button><div id=wide>Row</div>'}
    got = _run(parts)
    assert [f for f in got["found"] if f["kind"] == "page-wide" and "Tag…" in f["el"]], got["found"]


def test_a_button_that_changes_the_page_is_pressed_again_on_the_next_page() -> None:
    def parts(width: int) -> dict[str, str]:
        grow = f"document.getElementById('row').innerHTML='<p style=width:{width}px>Added</p>'"
        return {
            "MAIN": "<div id=row></div>",
            "POP": f'<button>Nothing</button><button onclick="{grow}">Add here</button>',
        }

    before = _run(parts(50))
    assert before["found"] == []
    assert [k for k in before["dead"] if "Nothing" in k]
    assert not [k for k in before["dead"] if "Add here" in k]
    got = _run(parts(500), dead=before["dead"])
    assert [f for f in got["found"] if f["kind"] == "page-wide" and "Add here" in f["el"]], got["found"]


def test_a_new_pop_up_that_nobody_listed_is_reported() -> None:
    sites = {
        "new.js:5": "Box.open({ title: 'New' });",
        "old.js:7": "Menu.open({ items: items });",
        "old.js:9": "Menu.open({ items: others });",
    }
    known = {("old.js", "Menu.open({ items"): (1, "opens only from a server answer")}
    assert U.missed({"new.js:5", "old.js:9"}, sites, known) == []
    assert U.missed({"old.js:9"}, sites, known) == ["new.js:5 never opened: Box.open({ title: 'New' });"]
    assert len(U.missed({"new.js:5"}, sites, known)) == 1
    assert len(U.missed(set(sites), sites, known)) == 1


def test_a_new_dialog_that_nobody_opens_is_reported() -> None:
    boxes = {"new.py:5": "new-box", "old.py:7": "w-*", "old.py:9": "rare"}
    known = {"rare": "drawn only while a test is running"}
    assert U.unopened({"new-box", "w-add"}, {"w-add"}, boxes, known) == []
    assert U.unopened({"w-add"}, set(), boxes, known) == ["new.py:5 #new-box never opened"]
    assert U.unopened({"new-box", "w-add"}, {"w-add", "other"}, boxes, known) == [
        "#other is on a page and never opened"
    ]
    assert len(U.unopened({"new-box", "w-add", "rare"}, set(), boxes, known)) == 1
