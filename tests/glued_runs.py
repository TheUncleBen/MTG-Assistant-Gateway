# ruff: noqa: E501
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

from . import ui_matrix as M

BROKEN = r"""
() => {
  const HARD = 'textarea, script, style, option, select, input, svg, .sr-only, noscript, [hidden]';
  const styles = new Map();
  const css = e => { let s = styles.get(e); if (!s) { s = getComputedStyle(e); styles.set(e, s); } return s; };
  const block = e => { while (e && e !== document.body && /^(inline|contents)$/.test(css(e).display)) e = e.parentElement; return e; };
  const atom = (e, b) => { let a = null; for (; e && e !== b; e = e.parentElement) if (e.matches('.hyw, .brk') && css(e).display !== 'inline') a = e; return a; };
  const line = r => (r.top + r.bottom) / 2;
  const two = rs => rs.some((r, i) => i && line(r) - line(rs[i - 1]) > Math.min(r.height, rs[i - 1].height) / 2);
  const out = [];
  let cur = null;
  const close = () => {
    const c = cur; cur = null;
    if (!c) return;
    const rs = c.words.flatMap(w => w.rs);
    if (!two(rs)) return;
    const s = css(c.block), room = Math.min(c.block.getBoundingClientRect().width - ['paddingLeft', 'paddingRight', 'borderLeftWidth', 'borderRightWidth']
      .reduce((n, k) => n + (parseFloat(s[k]) || 0), 0), document.documentElement.clientWidth);
    const wide = Math.max(...c.words.map(w => w.wide));
    const what = c.words.map(w => w.s).join('~');
    if (c.glued) { if (wide <= room - .5) out.push({kind: 'glued-run', text: what.slice(0, 90), room: Math.round(room * 10) / 10}); }
    else if (wide <= room - .5) out.push({kind: 'broken-word', text: what.slice(0, 90), room: Math.round(room * 10) / 10});
  };
  const tw = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
  let last = null, lastBlock = null, lastAtom = null, gap = false;
  for (let t = tw.nextNode(); t; t = tw.nextNode()) {
    const p = t.parentElement;
    if (!p || p.closest(HARD) || !p.getClientRects().length) continue;
    const b = block(p), a = atom(p, b);
    if (b !== lastBlock || a !== lastAtom) close();
    if (last) {
      const r = document.createRange(); r.setStartAfter(last); r.setEndBefore(t);
      if (r.cloneContents().querySelector('br, wbr, svg, img, input, button')) close();
    }
    for (let e = p; e && e !== b && !(last && e.contains(last)); e = e.parentElement)
      if (/\u200b/.test(getComputedStyle(e, '::before').content)) close();
    last = t; lastBlock = b; lastAtom = a;
    const glue = p.closest('.glue'), nowrap = css(p).whiteSpace === 'nowrap';
    const re = /[ \t\n\r\f\u200b]+|[\u00a0\u2060]+|[^ \t\n\r\f\u200b\u00a0\u2060]+/g;
    let m;
    while ((m = re.exec(t.nodeValue))) {
      if (/^[ \t\n\r\f\u200b]/.test(m[0])) { if (nowrap && cur) cur.glued = true; else close(); continue; }
      if (/^[\u00a0\u2060]/.test(m[0])) { if (cur) cur.glued = true; continue; }
      const parts = nowrap ? [m[0]] : m[0].split(/(?<=[^\s][-\u2010\u2013\u2026\u2014?}])(?=[^\s])|(?=\u2014)/);
      let at = m.index;
      parts.forEach((s, i) => {
        if (i) close();
        const r = document.createRange(); r.setStart(t, at); r.setEnd(t, at + s.length); at += s.length;
        const rs = [...r.getClientRects()].filter(q => q.width > 0);
        if (!rs.length) return;
        if (!cur) cur = {block: b, words: [], glued: false};
        if (/\u2011/.test(s) || (glue && nowrap)) cur.glued = true;
        let from = at - s.length;
        const widths = s.split(/(?<=\u2011)/).map(x => {
          const g = document.createRange(); g.setStart(t, from); g.setEnd(t, from += x.length);
          return [...g.getClientRects()].reduce((n, q) => n + q.width, 0); });
        cur.words.push({s, rs, wide: Math.max(...widths)});
      });
    }
  }
  close();
  return out;
}
"""

STILL = """() => new Promise(done => {
  let same = 0, was = '';
  const look = () => {
    const now = document.documentElement.scrollHeight + '|' + document.body.innerHTML.length + '|' + document.querySelectorAll('.wide-word, .apart').length;
    same = now === was ? same + 1 : 0; was = now;
    if (same >= 3) done(); else requestAnimationFrame(look);
  };
  requestAnimationFrame(() => requestAnimationFrame(look));
})"""

WIDTHS = range(320, 901, 4)


def open_at(page, base: str, path: str, width: int, text: float) -> None:
    from .waits import open_page, redrawn, resize

    url, _, state = path.partition("#")
    resize(page, {"width": width, "height": 900})
    open_page(page, base + url)
    if state:
        page.evaluate(M.STATES[state][0])
        page.wait_for_selector(M.STATES[state][1], state="visible", timeout=5_000)
    if text != 1:
        page.evaluate(M.TEXT_SCALE, text)
    redrawn(page)


def sweep(page, base: str, paths: list[str], widths=WIDTHS, texts=(1, 2), words: bool = True) -> list[dict]:
    from .waits import resize

    found: list[dict] = []
    for path in paths:
        for text in texts:
            open_at(page, base, path, max(widths), text)
            for width in sorted(widths, reverse=True):
                resize(page, {"width": width, "height": 900})
                page.evaluate(STILL)
                hits = page.evaluate(BROKEN)
                if words:
                    hits += [
                        {"kind": f["kind"], "text": f["el"] + " " + f["msg"], "room": 0}
                        for f in page.evaluate(M.CHECKS, {"touch": True, "text": text, "app": False})
                        if f["kind"] == "mid-word"
                    ]
                found += [{"page": path, "width": width, "text_size": text, **h} for h in hits]
    return found


def sweep_cards(browser, cards: list[tuple], widths=WIDTHS, texts=(1, 2)) -> list[dict]:
    from . import ui_cards as C
    from .waits import frame, settled

    found: list[dict] = []
    for key, tool, result, ready, routes, then in cards:
        for text in texts:
            ctx = browser.new_context(has_touch=True, viewport={"width": max(widths) + 16, "height": 900})
            page = ctx.new_page()
            card = C._open(page, key, tool, result, routes, max(widths), "light")
            card.locator(ready).first.wait_for(timeout=15_000)
            inner = page.frames[1]
            settled(inner)
            if then:
                then(card)
                settled(inner)
            if text != 1:
                inner.evaluate(M.TEXT_SCALE, text)
            for width in sorted(widths, reverse=True):
                page.evaluate("w => { document.getElementById('f').style.width = w + 'px'; }", width)
                frame(inner)
                inner.evaluate(STILL)
                hits = inner.evaluate(BROKEN) + [
                    {"kind": f["kind"], "text": f["el"] + " " + f["msg"], "room": 0}
                    for f in inner.evaluate(M.CHECKS, {"touch": True, "text": text, "app": False})
                    if f["kind"] == "mid-word"
                ]
                found += [{"page": f"card {key}", "width": width, "text_size": text, **h} for h in hits]
            ctx.close()
    return found


def main() -> int:
    from playwright.sync_api import sync_playwright

    from .test_editor_browser import PNG
    from .test_scan_browser import _chromium_path

    if sys.argv[1] == "cards":
        from .ui_cards import cases

        exe = _chromium_path()
        with sync_playwright() as p:
            browser = p.chromium.launch(executable_path=exe, args=["--no-sandbox"])
            found = sweep_cards(browser, cases()[int(sys.argv[2]) :: int(sys.argv[3])])
            browser.close()
        Path(sys.argv[4]).write_text(json.dumps(found, indent=1))
        print(f"{len(found)} findings")
        return 0
    info = json.loads(Path(sys.argv[1]).read_text())
    part, parts, out = int(sys.argv[2]), int(sys.argv[3]), Path(sys.argv[4])
    step = int(sys.argv[5]) if len(sys.argv) > 5 else 4
    paths = sys.argv[6].split(",") if len(sys.argv) > 6 else M.pages(info["pending"])[part::parts]
    exe = _chromium_path()
    found: list[dict] = []
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=exe, args=["--no-sandbox"])
        ctx = browser.new_context(has_touch=True, is_mobile=True, viewport={"width": 900, "height": 900})
        ctx.add_cookies([{"name": "mtg_session", "value": info["sid"], "url": info["base"]}])
        ctx.route(
            re.compile(r"https://cards\.scryfall\.io/.*"),
            lambda r: r.fulfill(status=200, content_type="image/png", body=PNG),
        )
        ctx.route(re.compile(r"/decks/[^/]+/check(\?|$)"), lambda r: r.abort())
        page = ctx.new_page()
        for path in paths:
            try:
                hits = sweep(page, info["base"], [path], widths=range(320, 901, step))
            except Exception as exc:
                hits = [{"page": path, "kind": "error", "text": str(exc)[:200], "width": 0}]
            found += hits
            print(path, len(hits), flush=True)
            out.write_text(json.dumps(found, indent=1))
        browser.close()
    print(f"{len(found)} findings")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
