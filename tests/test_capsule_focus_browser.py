from __future__ import annotations

import pytest

from . import ui_matrix as M
from .test_overflow_sweep_browser import _seed, server  # noqa: F401
from .test_scan_browser import _chromium_path
from .waits import open_page, redrawn, sized

pytest.importorskip("playwright")

PAGES = ["/reports", "/watchlist"]

CUT_RINGS = r"""() => {
  const out = [];
  let seen = 0;
  for (const cap of document.querySelectorAll('.ui-dots .ui-cap:is(a, button, [tabindex])')) {
    if (!cap.getClientRects().length) continue;
    cap.focus({ focusVisible: true });
    if (document.activeElement !== cap || !cap.matches(':focus-visible')) continue;
    seen++;
    const box = cap.getBoundingClientRect(), look = getComputedStyle(cap);
    const past = parseFloat(look.outlineOffset) + parseFloat(look.outlineWidth);
    const ring = { left: box.left - past, top: box.top - past,
                   right: box.right + past, bottom: box.bottom + past };
    for (let up = cap.parentElement; up && up !== document.body; up = up.parentElement) {
      const css = getComputedStyle(up), area = up.getBoundingClientRect();
      const inset = /^inset\((.+)\)$/.exec(css.clipPath);
      if (!inset && css.overflowX === 'visible') continue;
      const side = inset ? inset[1].split(' ').map(parseFloat) : [0, 0, 0, 0];
      const [t, r = t, b = t, l = r] = side;
      if (ring.left < area.left + l - 0.5 || ring.right > area.right - r + 0.5 ||
          ring.top < area.top + t - 0.5 || ring.bottom > area.bottom - b + 0.5)
        out.push(cap.textContent.trim() + ' in ' + up.className);
    }
  }
  return { seen, out };
}"""


def _rings(server, path: str, key: str, text: int, fault: str = "") -> dict:  # noqa: F811
    from playwright.sync_api import sync_playwright

    sid, _ = _seed(server)
    exe = _chromium_path()
    shown = next(d for d in M.DISPLAYS if d.key == key)
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=exe, args=["--no-sandbox"])
        ctx = browser.new_context(**shown.context())
        ctx.add_cookies([{"name": "mtg_session", "value": sid, "url": server.base}])
        page = ctx.new_page()
        open_page(page, server.base + path)
        page.evaluate(sized("(px) => { document.documentElement.style.fontSize = px + 'px' }"), 14 * text)
        if fault:
            page.add_style_tag(content=fault)
        redrawn(page)
        got = page.evaluate(CUT_RINGS)
        browser.close()
    return got


@pytest.mark.parametrize("text", [1, 2])
@pytest.mark.parametrize("key", ["phone", "fold-600", "laptop"])
@pytest.mark.parametrize("path", PAGES)
def test_the_focus_ring_of_a_capsule_in_a_line_of_facts_is_whole(server, path, key, text):  # noqa: F811
    got = _rings(server, path, key, text)
    assert got["seen"] and got["out"] == [], got


def test_the_ring_check_sees_a_planted_fault(server):  # noqa: F811
    fault = ".ui-dots .ui-cap:focus-visible{outline-offset:2px!important}"
    fault += ".ui-dots{clip-path:inset(0)}"
    got = _rings(server, "/reports", "phone", 1, fault)
    assert got["seen"] and got["out"], got
