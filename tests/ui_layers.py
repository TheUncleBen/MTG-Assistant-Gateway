# ruff: noqa: E501
from __future__ import annotations

import json
from collections import defaultdict
from pathlib import Path

from .waits import open_page

MEASURE = r"""
(el) => {
  const px = (v) => Math.round(parseFloat(v) || 0);
  const col = (c) => { const m = (c || '').match(/[\d.]+/g); if (!m) return 'none'; if (m.length > 3 && +m[3] === 0) return 'none'; return '#' + m.slice(0, 3).map(n => (+n).toString(16).padStart(2, '0')).join(''); };
  const cs = getComputedStyle(el);
  const vis = (x) => x && x.getBoundingClientRect().height > 0 && getComputedStyle(x).visibility !== 'hidden';
  const sig = {radius: px(cs.borderTopLeftRadius) + 'px', bg: col(cs.backgroundColor), border: px(cs.borderTopWidth) + ' ' + col(cs.borderTopColor), shadow: cs.boxShadow === 'none' ? 'none' : 'shadow'};
  if (el.matches('.ui-box, .mtgbox, [role=dialog]')) {
    const h = el.querySelector('.bh h2, h2');
    if (vis(h)) { const hs = getComputedStyle(h); sig.head = px(hs.fontSize) + '/' + hs.fontWeight; }
    const x = el.querySelector('.bx');
    if (vis(x)) sig.close = x.offsetWidth + 'x' + x.offsetHeight;
    const body = el.querySelector(':scope > .body');
    if (body) { const bs = getComputedStyle(body); sig.pad = px(bs.paddingTop) + '/' + px(bs.paddingLeft); }
    const room = innerHeight - (parseFloat(getComputedStyle(el).getPropertyValue('--tab-room')) || 0);
    if (el.matches('.wide')) sig.kind = innerWidth < 600 && el.offsetHeight < room - 1 ? 'wide-sheet' : 'wide';
  } else {
    const items = [...el.querySelectorAll('[role=menuitem], a, button')].filter(vis);
    if (items.length) { const is = getComputedStyle(items[0]); sig.item = px(is.fontSize) + '/' + is.fontWeight + ' h' + items[0].offsetHeight; }
    const h = el.querySelector('.mh, .head, h2, h3');
    if (vis(h)) { const hs = getComputedStyle(h); sig.head = px(hs.fontSize) + '/' + hs.fontWeight; }
  }
  return sig;
}
"""


def layers(server, sid: str, paths: list[str], displays) -> list[dict]:
    import re
    import threading

    from playwright.sync_api import sync_playwright

    from .test_editor_browser import PNG
    from .test_scan_browser import _chromium_path
    from .waits import redrawn

    rows: list[dict] = []
    exe = _chromium_path()
    errors: list[BaseException] = []

    def run() -> None:
        try:
            with sync_playwright() as p:
                browser = p.chromium.launch(executable_path=exe, args=["--no-sandbox"])
                for d in displays:
                    ctx = browser.new_context(**d.context())
                    ctx.add_cookies([{"name": "mtg_session", "value": sid, "url": server.base}])
                    ctx.route(
                        re.compile(r"https://cards\.scryfall\.io/.*"),
                        lambda route: route.fulfill(status=200, content_type="image/png", body=PNG),
                    )
                    ctx.route(re.compile(r"/decks/[^/]+/check(\?|$)"), lambda route: route.abort())
                    page = ctx.new_page()
                    for path in paths:
                        try:
                            r = open_page(page, f"{server.base}{path}", timeout=30_000)
                        except Exception:
                            continue
                        if r is None or r.status != 200:
                            continue
                        redrawn(page)
                        ids = page.evaluate(
                            "() => [...document.querySelectorAll('.ui-box[id]')].map(b => b.id)"
                        )
                        for bid in ids:
                            opened = page.evaluate(
                                "(id) => { if (!window.MtgBox) return false; MtgBox.openElement(id); const b = document.getElementById(id); return !!b && !b.hidden && b.getBoundingClientRect().height > 0; }",
                                bid,
                            )
                            if not opened:
                                continue
                            sig = page.eval_on_selector(f"#{bid}", MEASURE)
                            rows.append(
                                {"page": path, "display": d.key, "role": "box", "el": bid, "sig": sig}
                            )
                            page.keyboard.press("Escape")
                            page.wait_for_function(
                                "(id) => { const b = document.getElementById(id); return !b || b.hidden || b.getBoundingClientRect().height === 0; }",
                                arg=bid,
                                timeout=3000,
                            )
                        kebab = page.locator("main .kebab:visible").first
                        try:
                            if kebab.count():
                                kebab.click(timeout=3000)
                            else:
                                row = page.locator(
                                    "main .ui-table .tr:not(.th), main .deckview .row, main ul.decklist .deck"
                                ).first
                                if not row.count():
                                    continue
                                row.click(button="right", timeout=3000)
                            page.wait_for_selector(".ctxmenu:visible, [role=menu]:visible", timeout=2500)
                        except Exception:
                            page.keyboard.press("Escape")
                            continue
                        menu = page.locator(".ctxmenu:visible, [role=menu]:visible").first
                        sig = menu.evaluate(MEASURE)
                        rows.append(
                            {"page": path, "display": d.key, "role": "menu", "el": "first menu", "sig": sig}
                        )
                        page.keyboard.press("Escape")
                    ctx.close()
                browser.close()
        except BaseException as e:
            errors.append(e)

    t = threading.Thread(target=run)
    t.start()
    t.join()
    if errors:
        raise errors[0]
    return rows


def summarize(rows: list[dict]) -> dict:
    out: dict = defaultdict(lambda: defaultdict(dict))
    for r in rows:
        key = json.dumps(r["sig"], sort_keys=True)
        slot = out[r["role"]][r["display"]].setdefault(key, {"pages": set(), "els": set(), "count": 0})
        slot["pages"].add(r["page"])
        slot["els"].add(r["el"])
        slot["count"] += 1
    return out


def write(rows: list[dict], out: Path) -> None:
    out.mkdir(parents=True, exist_ok=True)
    (out / "layers.json").write_text(json.dumps(rows, indent=1))
    lines = ["# Layers census", ""]
    for role, by in summarize(rows).items():
        for disp, sigs in by.items():
            lines.append(f"## {role} on {disp}: {len(sigs)} looks")
            for k, v in sorted(sigs.items(), key=lambda kv: -kv[1]["count"]):
                lines.append(
                    f"- **{v['count']}x** `{k}` pages: {', '.join(sorted(v['pages'])[:10])}; e.g. {', '.join(sorted(v['els'])[:4])}"
                )
            lines.append("")
    (out / "layers.md").write_text("\n".join(lines))


def main(argv: list[str] | None = None) -> int:
    import argparse
    import tempfile

    ap = argparse.ArgumentParser()
    ap.add_argument("out", type=Path)
    ap.add_argument("--pages", default="")
    ap.add_argument("--displays", default="app,laptop")
    a = ap.parse_args(argv)

    from . import conftest  # noqa: F401
    from . import test_overflow_sweep_browser as OS
    from .ui_matrix import DISPLAYS, pages

    tmp = Path(tempfile.mkdtemp(prefix="uilayers"))
    fx = OS.server
    gen = (fx._get_wrapped_function() if hasattr(fx, "_get_wrapped_function") else fx.__wrapped__)(tmp)
    s = next(gen)
    try:
        sid, pending = OS._seed(s)
        s.app.state.gateway.decks.archidekt_budget.per_window = 100_000
        paths = a.pages.split(",") if a.pages else [p for p in pages(pending) if "#" not in p]
        disp = [d for d in DISPLAYS if d.key in a.displays.split(",")]
        rows = layers(s, sid, paths, disp)
        write(rows, a.out)
        print(f"{len(rows)} layers -> {a.out / 'layers.md'}")
    finally:
        try:
            next(gen)
        except StopIteration:
            pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
