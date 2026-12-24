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
LAST = "<button>Save changes</button>"

GOOD = {
    "CSS": ".pop{bottom:80px}",
    "POP": ROWS + LAST,
    "MAIN": "<p>Plain words</p>",
    "BAR": "<nav class=bar></nav>",
}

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


CARD = "display:block;background:#999;aspect-ratio:63/88;width:"
PLANTED |= {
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
SOUND = {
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
    "a page that a button changes": {
        "MAIN": "<button onclick=\"document.getElementById('row').innerHTML="
        "'<p>Added words</p><span class=pic></span>'\">Show</button><div id=row></div>",
        "CSS": ".pop{bottom:80px} .pic{display:block;background:#999;width:90px;height:126px}",
    },
}


def _run(parts: dict[str, str], modes=U.MODES, seen=(), dead=()) -> dict:
    from playwright.sync_api import sync_playwright

    exe = _chromium_path()
    if exe == "missing":
        pytest.skip("no Chromium available for Playwright")
    html = PAGE
    for key, text in {**GOOD, **parts}.items():
        html = html.replace(key, text, 1)
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=exe, args=["--no-sandbox"])
        page = browser.new_page(viewport={"width": 360, "height": 640})
        page.set_content(html)
        page.evaluate(U.LIB)
        got = page.evaluate(
            "(o) => window.__pp.run(o)", U.options(("light",), modes, list(seen), 60_000, dead=dead)
        )
        browser.close()
    return got


def test_a_sound_page_and_pop_up_pass() -> None:
    got = _run({})
    assert got["found"] == [], got["found"]
    assert got["stuck"] == []
    assert {row["mode"] for row in got["popups"]} == {m["key"] for m in U.MODES}
    assert all(row["steps"] > 0 and row["items"] > 20 for row in got["popups"])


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
    if "button" in page:
        assert [c for c in got["changed"] if "[200% text]" in c], got["changed"]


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
