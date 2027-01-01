from __future__ import annotations

import pytest

from mtg_gateway import pages, theme

from .test_scan_browser import _chromium_path

pytest.importorskip("playwright")

ROWS = [
    {
        "kind": "new_deck",
        "name": "Fetches and Shocks",
        "cards": 0,
        "private": True,
        "package": "keywords “fetchlands, shocklands, dual lands”, budget $$$, for Commander, Modern, Legacy",
    },
    {"kind": "add", "name": "Sol Ring", "quantity": 1},
]

MEASURE = """
() => [...document.querySelectorAll('ul.changes li')].map(li => {
  const name = li.querySelector('.name').getBoundingClientRect();
  const lh = parseFloat(getComputedStyle(li.querySelector('.name')).lineHeight) || 24;
  return {name: li.querySelector('.name').innerText, w: name.width, lines: Math.round(name.height / lh),
          over: li.scrollWidth - li.clientWidth};
})
"""


@pytest.mark.parametrize("width", [375, 840, 1280])
def test_a_new_packages_name_reads_across_beside_its_settings(width: int) -> None:
    from playwright.sync_api import sync_playwright

    exe = _chromium_path()
    if exe == "missing":
        pytest.skip("no Chromium available for Playwright")
    items, _counts, _net = pages._change_rows(ROWS, "")
    assert "New card package" in items
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=exe, args=["--no-sandbox"])
        for mode in ("light", "dark"):
            page = browser.new_page(viewport={"width": width, "height": 800})
            page.set_content(
                f"<!doctype html><html lang='en' data-theme='{mode}'><head><meta charset='utf-8'>"
                "<meta name='viewport' content='width=device-width,initial-scale=1'>"
                f"<style>{theme.CSS}</style></head><body><main><section class='panel'>"
                f"<ul class='changes'>{items}</ul></section></main></body></html>"
            )
            rows = page.evaluate(MEASURE)
            package = rows[0]
            assert package["name"] == "Fetches and Shocks"
            assert package["w"] >= 100 and package["lines"] <= 2, (mode, package)
            assert all(r["over"] <= 0 for r in rows), rows
            page.close()
        browser.close()


LONGEST = "Asmoranomardicadaistinaculdacar"
LABELS = """() => [...document.querySelectorAll('ul.changes li')].map(li => {
  const at = k => li.querySelector(k).getBoundingClientRect();
  const a = at('.act'), n = at('.name'), g = document.createRange(), words = [];
  const own = getComputedStyle(li);
  const room = li.clientWidth - parseFloat(own.paddingLeft) - parseFloat(own.paddingRight);
  const nodes = document.createTreeWalker(li, NodeFilter.SHOW_TEXT);
  for (let t = nodes.nextNode(); t; t = nodes.nextNode()) for (const m of t.nodeValue.matchAll(/[^ ]+/g)) {
    g.setStart(t, m.index); g.setEnd(t, m.index + m[0].length);
    const rs = [...g.getClientRects()];
    const long = rs.reduce((n, r) => n + r.width, 0) >= room;
    if (!long && !/[-/]/.test(m[0]) && new Set(rs.map(r => Math.round(r.top))).size > 1)
      words.push(m[0]); }
  g.selectNodeContents(li.querySelector('.act'));
  const lines = new Set([...g.getClientRects()].map(r => Math.round(r.top))).size;
  return {label: li.querySelector('.act').innerText, lines,
    name: li.querySelector('.name').innerText, broken: words,
    x: Math.round(n.left), under: n.top >= a.bottom - 1}; })"""


def _every_label(name: str) -> list[dict]:
    pair = {"before": "Main", "after": "Draw"}
    return [
        {"kind": "add", "name": name, "qty": 1},
        {"kind": "remove", "name": name, "qty": 12, "zone": "side"},
        {"kind": "change", "name": name, "before": 15, "after": 14, "companion_card": True},
        {"kind": "change", "name": name, "before": 1, "after": 1},
        {"kind": "category", "name": name, **pair, "leaves": 1},
        *(
            {"kind": k, "name": name, **pair}
            for k in ("category", "finish", "label", "mana_value", "companion", "back_face", "printing")
        ),
        {"kind": "commander", "before": "Opt", "after": name},
        {"kind": "clone", "name": name, "source": "Opt", "cards": 100},
        {"kind": "new_deck", "name": name, "package": "x", "cards": 3, "private": True},
    ]


def _lists() -> dict[str, tuple[str, bool]]:
    from mtg_gateway import decks

    details = [
        {"kind": "detail", "field": f, "before": "Sol", "after": "Opt", "name": f} for f in decks.DETAIL_WORDS
    ]
    return {
        "short name": (pages._change_rows(_every_label("Sol Ring"), "")[0], False),
        "long name": (pages._change_rows(_every_label("Aesi, Tyrant of Gyre Strait"), "")[0], False),
        "one long word": (pages._change_rows(_every_label(LONGEST), "")[0], True),
        "counts only": (pages._change_rows(_every_label("Sol Ring")[:3], "")[0], False),
        "settings": (pages._detail_rows(details, "")[0], False),
    }


@pytest.mark.parametrize(
    ("label", "longest"), [("Add", 3), ("New card\npackage", 7), ("Tom &amp; Jerry&#x27;s", 7)]
)
def test_the_label_column_is_sized_by_its_longest_word(label: str, longest: int) -> None:
    rows = (
        f"<li><span class='act'>{label}</span><span class='name'>Asmoranomardicadaistinaculdacar</span></li>"
    )
    assert f"--act:{longest}'" in pages._changes_list(rows, "x")


@pytest.mark.parametrize("font", ["Lato", "Liberation Sans"])
def test_a_long_label_never_pushes_a_name_out_of_line(font: str) -> None:
    from playwright.sync_api import sync_playwright

    from . import ui_matrix as M

    exe = _chromium_path()
    if exe == "missing":
        pytest.skip("no Chromium available for Playwright")
    bad = []
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=exe, args=["--no-sandbox"])
        for key, (items, one_word) in _lists().items():
            for width in (320, 344, 360, 390, 412, 480, 540, 600, 673, 820, 1280):
                for text in (1, 2):
                    page = browser.new_page(viewport={"width": width, "height": 800})
                    page.set_content(
                        "<!doctype html><html lang='en' data-theme='light'>"
                        "<meta name='viewport' content='width=device-width'>"
                        f"<style>{theme.CSS} body, body * {{font-family:'{font}' !important}}</style>"
                        f"<body><main><section class='panel'>{pages._changes_list(items, 'x')}"
                        "</section></main>"
                    )
                    if text != 1:
                        page.evaluate(M.TEXT_SCALE, text)
                    rows = page.evaluate(LABELS)
                    page.close()
                    where = (key, width, text)
                    bad += [(*where, r["label"], r["broken"]) for r in rows if r["broken"]]
                    if text == 1:
                        most = 1 if width >= 600 else 2
                        bad += [(*where, r["label"], r["lines"]) for r in rows if r["lines"] > most]
                    beside = [r for r in rows if not r["under"]]
                    if len({r["x"] for r in beside}) > 1:
                        bad.append((*where, sorted({(r["x"], r["label"]) for r in beside})))
                    if beside and len(beside) < len(rows) and not one_word:
                        bad.append((*where, "under", [r["label"] for r in rows if r["under"]]))
        browser.close()
    assert bad == []
