from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from . import test_overflow_sweep_browser as sweep
from . import ui_popups
from .test_editor_browser import PNG
from .test_scan_browser import _chromium_path
from .waits import frame, open_page, settled

PHONES = (360, 412)
FOLDS = (600, 673, 720, 800, 884)
WIDE = (984, 1280)
READ = r"""
const one = (s, e) => (e || document).querySelector(s);
const all = (s, e) => [...(e || document).querySelectorAll(s)].filter((x) => x.getClientRects().length);
const box = (e) => {
  const b = e.getBoundingClientRect();
  return { l: b.left, t: b.top, r: b.right, b: b.bottom, w: b.width, h: b.height,
           x: (b.left + b.right) / 2, y: (b.top + b.bottom) / 2 };
};
const words = (e) => { const r = document.createRange(); r.selectNodeContents(e); return r; };
const line = (e, last) => {
  const q = [...words(e).getClientRects()].filter((x) => x.width > 1);
  return box({ getBoundingClientRect: () => q[last ? q.length - 1 : 0] });
};
const row = (name, e) => one(`.row[data-card^="${name}"]`, e);
const em = (e) => parseFloat(getComputedStyle(e).fontSize);
const near = (a, b, by) => Math.abs(a - b) <= (by === undefined ? 1.5 : by);
const wait = (ms) => new Promise((r) => setTimeout(r, ms));
const drawn = () => new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(() => r())));
const bad = [];
const ask = (ok, what,
  ...got) => { if (!ok) bad.push(what + ": " + got.map((g) => Math.round(g * 10) / 10).join(", ")); };
"""
MENU = """async (name) => {
  const r = document.querySelector(`.deckview .row[data-card^="${name}"]`);
  r.scrollIntoView({ block: "center" });
  const b = r.getBoundingClientRect();
  r.dispatchEvent(new MouseEvent("contextmenu", { bubbles: true, cancelable: true, clientX: b.x + 20,
    clientY: b.y + 5 }));
}"""


@contextmanager
def served(tmp_path: Path) -> Iterator[tuple]:
    make = getattr(sweep.server, "__wrapped__", None) or sweep.server._get_wrapped_function()
    run = make(tmp_path)
    server = next(run)
    try:
        sid, _ = sweep._seed(server)
        ui_popups.furnish(server)
        server.app.state.gateway.decks.archidekt_budget.per_window = 10**6
        with _browser() as browser:
            yield server.base, sid, browser
    finally:
        next(run, None)


@contextmanager
def _browser() -> Iterator:
    from playwright.sync_api import sync_playwright

    exe = _chromium_path()
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=exe)
        try:
            yield browser
        finally:
            browser.close()


@contextmanager
def page_at(
    site, path: str, width: int, zoom: int = 100, *, height: int = 860, theme: str = "light"
) -> Iterator:
    base, sid, browser = site
    ctx = browser.new_context(
        viewport={"width": width, "height": height}, color_scheme=theme, has_touch=width < 1000
    )
    ctx.add_cookies([{"name": "mtg_session", "value": sid, "url": base}])
    ctx.route("https://cards.scryfall.io/**", lambda r: r.fulfill(content_type="image/png", body=PNG))
    if zoom != 100:
        ctx.add_init_script(
            "addEventListener('DOMContentLoaded', () => document.documentElement.style"
            f".setProperty('font-size', '{zoom * 0.14}px', 'important'))"
        )
    page = ctx.new_page()
    page.set_default_timeout(15000)
    try:
        open_page(page, base + path)
        settled(page)
        frame(page)
        yield page
    finally:
        ctx.close()


def faults(
    site, path: str, sizes, js: str, *, before=None, height: int = 860, themes=("light",)
) -> list[str]:
    out = []
    for theme in themes:
        for width, zoom in sizes:
            with page_at(site, path, width, zoom, height=height, theme=theme) as page:
                if before:
                    before(page)
                found = page.evaluate("async () => {" + READ + js + "\nreturn bad; }")
                out += [f"{width}px {zoom}% {theme}: {f}" for f in found]
    return out


def printings_of(name: str):
    def go(page) -> None:
        page.evaluate(MENU, name)
        page.locator(".ctxmenu [role=menuitem]", has_text="Printings…").click()
        page.locator(".pptile").first.wait_for()
        page.wait_for_function("() => !document.querySelector('.ppstatus .ui-spin')")
        frame(page)

    return go


def viewer_of(name: str):
    def go(page) -> None:
        page.locator(f'.deckview .row[data-card^="{name}"] .name').first.click()
        page.locator(".cardview.open .head h3").wait_for()
        frame(page)

    return go


def box_of(which: str):
    def go(page) -> None:
        page.evaluate("(id) => window.MtgBox.openElement(id)", which)
        page.locator(f"#{which}").wait_for()
        frame(page)

    return go
