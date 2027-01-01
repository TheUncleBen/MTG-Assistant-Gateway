from __future__ import annotations

import re
from pathlib import Path

import pytest

import mtg_gateway

from .fitter_cases import CASES, Case
from .test_scan_browser import _chromium_path
from .waits import frame

pytest.importorskip("playwright")

STATIC = Path(mtg_gateway.__file__).parent / "static"
SCRIPTS = {"page": STATIC / "topbar.js", "card": STATIC / "cards" / "_bridge.js"}
BLANK = """<!doctype html><html><head><style>
body{margin:0;font:20px Lato,sans-serif}
#box{overflow-wrap:break-word} #box *{margin:0;padding:0;font-size:20px} #box h1,#box h2{font-weight:400}
.glue{white-space:nowrap} .hyw{display:inline-block;max-width:100%}
.head>h1{display:inline} .badge{display:inline;white-space:nowrap}
.badge::before{content:"\\2060"} .badge.apart::before{content:"\\200B"}
</style></head><body><div id='box'></div></body></html>"""

PLACE = """([html, line, spare]) => {
  const box = document.querySelector('#box'), ruler = document.createElement('span');
  box.style.width = ''; box.innerHTML = '';
  ruler.style.whiteSpace = 'nowrap'; ruler.textContent = line; box.appendChild(ruler);
  const width = ruler.getBoundingClientRect().width + spare;
  box.style.width = width + 'px'; box.innerHTML = html; }"""

LINES = """(sel) => {
  const out = [], root = document.querySelector(sel);
  const w = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
  let y = null, gap = false, t;
  while ((t = w.nextNode())) {
    if (t.parentElement.closest('.sr-only, svg') || !t.parentElement.getClientRects().length) continue;
    for (let i = 0; i < t.length; i++) {
      const ch = t.data[i];
      if (/\\s/.test(ch)) { gap = true; continue; }
      const r = document.createRange(); r.setStart(t, i); r.setEnd(t, i + 1);
      const q = r.getBoundingClientRect(), at = (q.top + q.bottom) / 2;
      if (y === null || Math.abs(at - y) > q.height / 2) { out.push(ch); y = at; }
      else out[out.length - 1] += (gap ? ' ' : '') + ch;
      gap = false;
    }
  }
  return out.map(s => s.replace(/\\u2011/g, '-')); }"""


@pytest.fixture(scope="module")
def blank():
    from playwright.sync_api import sync_playwright

    exe = _chromium_path()
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=exe, args=["--no-sandbox"])
        held = {}
        for kind, script in SCRIPTS.items():
            page = browser.new_page(viewport={"width": 900, "height": 700})
            page.set_content(BLANK)
            page.add_script_tag(content=script.read_text(encoding="utf-8"))
            held[kind] = page
        yield held
        browser.close()


@pytest.mark.parametrize(
    ("case", "kind"),
    [
        pytest.param(case, kind, id=f"{case.name}-{kind}")
        for case in CASES
        for kind in ("page", "card")
        if case.where in ("both", kind)
    ],
)
def test_pages_and_cards_break_lines_by_the_same_table(blank, kind: str, case: Case) -> None:
    page = blank[kind]
    page.evaluate(PLACE, [case.html, case.line, case.spare])
    for _ in range(6):
        frame(page)
    assert tuple(page.evaluate(LINES, "#t")) == case.lines


HELD_PAIRS = [
    "Legendary Artifact Creature \u2014\u00a0Human Advisor",
    "Save 3\u00a0cards to the deck today",
    "A Nether-Shadow of the Two-Headed Giant",
]
MOVES = """async (texts) => {
  const frames = async (n) => { for (let i = 0; i < n; i++) await new Promise(requestAnimationFrame); };
  const box = document.querySelector("#box"); box.style.width = ""; box.innerHTML = "";
  for (const tag of ["p", "h3"]) for (const text of texts) for (let w = 90; w <= 330; w += 3) {
    const e = document.createElement(tag); e.textContent = text;
    e.style.cssText = `width:${w}px;text-wrap:pretty`; box.append(e); }
  await frames(40);
  const moved = new Set(), watch = new MutationObserver((all) => all.forEach((m) => {
    const e = (m.target.nodeType === 1 ? m.target : m.target.parentElement).closest("p, h3");
    if (e) moved.add(e.tagName + " " + e.style.width + " " + e.textContent); }));
  watch.observe(document.body, {subtree: true, childList: true, characterData: true});
  await frames(15);
  return [...moved]; }"""


@pytest.mark.parametrize("kind", ["page", "card"])
def test_lines_settle_at_every_width(blank, kind: str) -> None:
    assert blank[kind].evaluate(MOVES, HELD_PAIRS) == []


def _core(path: Path) -> str:
    text = path.read_text(encoding="utf-8")
    start = text.index("  var FitText = function (opts) {")
    return text[start : text.index("\n  };\n", start)]


def test_pages_and_cards_compare_a_run_with_its_line_in_the_same_way() -> None:
    rule = "function fits(run, room) { return run <= room - "
    page, card = (SCRIPTS[k].read_text(encoding="utf-8") for k in ("page", "card"))
    assert card.count(rule + "0.5; }") == 1
    assert page.count(rule + "SLACK; }") == 1
    assert "var SLACK = 0.5," in page


READS = r"getBoundingClientRect|getClientRects|offsetWidth|clientWidth|getComputedStyle"


def test_the_page_fitter_reads_first_and_writes_last() -> None:
    core = _core(SCRIPTS["page"])
    step = core[core.index("    function step() {") : core.index("    function now() {")]
    writes = "out.forEach(function (f) { f(); });"
    assert step.count(writes) == 1
    assert step.index("return out.length ? function () {") < step.index(writes)
    assert not re.search(READS, step[step.index(writes) :])


def test_the_card_fitter_reads_first_and_writes_last() -> None:
    text = SCRIPTS["card"].read_text(encoding="utf-8")
    fit = text[text.index("  function fit() {\n    var todo") : text.index("  function later() {")]
    writes = "out.forEach(function (f) { f(); });"
    assert fit.index("plan(t, el, out)") < fit.index(writes)
    assert not re.search(READS, fit[fit.index(writes) :])
