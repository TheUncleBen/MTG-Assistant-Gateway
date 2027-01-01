from __future__ import annotations

from pathlib import Path

import pytest

from .test_guide_browser import _EXE, Server, _chromium
from .waits import open_page

pytest.importorskip("playwright")

TABLES = """() => [...document.querySelectorAll('.guide .tbl table')].map(t => {
  const cells = [...t.querySelectorAll('td')];
  let narrow = 99;
  for (const c of cells) {
    const s = getComputedStyle(c), em = parseFloat(s.fontSize), line = parseFloat(s.lineHeight) || em * 1.5;
    const pad = parseFloat(s.paddingTop) + parseFloat(s.paddingBottom);
    const label = s.display === 'block' ? line * 0.85 * 1.2 : 0;
    const wraps = c.getBoundingClientRect().height - pad - label > line * 1.6;
    if (wraps) narrow = Math.min(narrow, c.clientWidth / em);
  }
  return {
    head: t.querySelector('th').textContent,
    rows: t.querySelectorAll('tbody tr').length,
    chars: cells.reduce((n, c) => n + c.textContent.trim().length, 0),
    em: cells.length ? parseFloat(getComputedStyle(cells[0]).fontSize) : 16,
    height: Math.round(t.getBoundingClientRect().height),
    narrow: Math.round(narrow * 10) / 10,
    stacked: getComputedStyle(t.querySelector('tbody tr')).display === 'block',
    roles: t.getAttribute('role') === 'table'
      && cells.every(c => c.getAttribute('role') === 'cell' && c.dataset.label),
  };
})"""

TABLE_TOPICS = ("ref-assistant", "ref-pages", "ref-approval", "ref-keys", "ref-formats", "ref-tools")

SIZES = [(344, 882, True), (390, 844, True), (673, 841, True), (1280, 800, False)]


@pytest.fixture
def server(tmp_path: Path):
    s = Server(tmp_path)
    s.start()
    try:
        yield s
    finally:
        s.stop()


@pytest.mark.parametrize("scheme", ["light", "dark"])
def test_the_guide_tables_stay_readable_at_every_width_and_text_size(server: Server, scheme: str) -> None:
    from playwright.sync_api import sync_playwright

    _chromium()
    sid = server.sign_in()
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=_EXE["path"], args=["--no-sandbox"])
        try:
            for vw, vh, phone in SIZES:
                for text in ("100%", "200%"):
                    ctx = browser.new_context(
                        viewport={"width": vw, "height": vh},
                        color_scheme=scheme,
                        is_mobile=phone,
                        has_touch=phone,
                        service_workers="block",
                    )
                    ctx.add_cookies([{"name": "mtg_session", "value": sid, "url": server.base}])

                    def sized(route, _request, text=text):
                        got = route.fetch()
                        head, _, tail = got.text().rpartition("</body>")
                        body = f"{head}<style>html{{font-size:{text}}}</style></body>{tail}"
                        route.fulfill(response=got, body=body)

                    if text != "100%":
                        ctx.route("**/guide/ref-*", sized)
                    page = ctx.new_page()
                    errors: list[str] = []
                    page.on("pageerror", lambda e, errors=errors: errors.append(str(e)))
                    where = (vw, text, scheme)
                    tables = []
                    for topic in TABLE_TOPICS:
                        open_page(page, f"{server.base}/guide/{topic}")
                        found = page.evaluate(TABLES)
                        assert len(found) == 1, (where, topic, found)
                        tables += found
                        width = page.evaluate("() => document.documentElement.scrollWidth")
                        assert width <= vw, (where, topic, width)
                    print(where, tables)
                    assert len(tables) == 6, where
                    for t in tables:
                        assert t["narrow"] >= 5, (where, t)
                        assert t["roles"], (where, t)
                        assert t["height"] <= (8 * t["rows"] + 0.2 * t["chars"]) * t["em"], (where, t)
                    if text == "100%" and vw >= 1280:
                        assert not any(t["stacked"] for t in tables), (where, tables)
                    if vw >= 1280 and text == "200%":
                        beside = {t["head"] for t in tables if not t["stacked"]}
                        assert beside == {"Ask your assistant", "Ask"}, (where, tables)
                    elif vw <= 390 or text == "200%":
                        assert all(t["stacked"] for t in tables), (where, tables)
                    assert not errors, (where, errors)
                    ctx.close()
        finally:
            browser.close()
