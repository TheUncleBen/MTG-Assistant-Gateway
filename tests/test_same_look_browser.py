from __future__ import annotations

import re
from collections import Counter, defaultdict

import pytest

from .test_look_points_browser import site, visit
from .waits import redrawn, reload_page, resize, settled

pytest.importorskip("playwright")

__all__ = ["site", "visit"]

LOADS = 10
SHAPE = """() => {
  scrollTo(0, 0);
  const out = [];
  for (const e of document.querySelectorAll("body *")) {
    if (["SCRIPT", "STYLE", "TEMPLATE"].includes(e.tagName) || !e.checkVisibility()) continue;
    if (e.matches(".glue") || e.closest("svg, time, .when") || e.querySelector(":scope > time")) continue;
    const r = e.getBoundingClientRect();
    if (r.width < 1 || r.height < 1) continue;
    const name = e.id ? "#" + e.id : e.tagName.toLowerCase() + (e.classList[0] ? "." + e.classList[0] : "");
    const at = [r.left, r.top + scrollY, r.width, r.height].map((v) => Math.round(v / 2) * 2);
    out.push(name + " " + at.join(","));
  }
  return out;
}"""
AGES = re.compile(r"\bjust now\b|\b\d+\s(?:min|hours?)\b")
PATHS = [
    "/",
    "/decks",
    "/decks/42?view=grid",
    "/decks/42?view=stacks",
    "/decks/42/compare?with=50",
    "/collection?view=grid",
    "/collection?view=list",
    "/collection/lists",
    "/collection/wants",
    "/watchlist",
    "/cards?q=s",
    "/forum",
    "/users/alice",
    "/notifications",
    "/history",
    "/account",
    "/admin/users",
]
SWITCH = """() => [...document.querySelectorAll(".seg-col")].filter((n) => n.checkVisibility()).map((n) => {
  const cs = getComputedStyle(n), kids = [...n.children].filter((k) => k.checkVisibility());
  const need = kids.reduce((w, k) => {
    const c = k.cloneNode(true); c.style.cssText = "position:absolute;width:max-content;white-space:nowrap";
    n.appendChild(c); const v = c.getBoundingClientRect().width; c.remove(); return w + v; }, 0);
  return [need, n.parentElement.clientWidth, n.className];
}).filter(([need, room]) => need + 8 < room)"""


@pytest.mark.parametrize("width", [673, 1280])
@pytest.mark.parametrize("path", PATHS)
def test_a_page_looks_the_same_on_every_load(visit, path: str, width: int) -> None:
    looks: defaultdict[tuple[str, ...], Counter[tuple[str, ...]]] = defaultdict(Counter)
    page = visit(path, width, touch=width < 1000)
    page.emulate_media(reduced_motion="reduce")
    page.clock.set_fixed_time(page.evaluate("() => Date.now()"))
    cdp = page.context.new_cdp_session(page)
    for n in range(LOADS):
        cdp.send("Emulation.setCPUThrottlingRate", {"rate": 1 + 3 * (n % 2)})
        reload_page(page)
        cdp.send("Emulation.setCPUThrottlingRate", {"rate": 1})
        settled(page)
        redrawn(page)
        looks[tuple(AGES.findall(page.inner_text("body")))][tuple(page.evaluate(SHAPE))] += 1
    assert len(looks) < LOADS / 2, f"{path} at {width} px: the ages changed at almost every load"
    for at_one_age in looks.values():
        first, *more = [k for k, _ in at_one_age.most_common()]
        told = [sorted(set(other) ^ set(first))[:6] for other in more]
        assert not more, f"{path} at {width} px came out in {list(at_one_age.values())} looks: {told}"


def test_a_small_switch_stands_in_a_row_wherever_the_row_fits(visit) -> None:
    page = visit("/watchlist", 940)
    wrong = []
    for n in range(10):
        reload_page(page)
        settled(page)
        wrong += [f"load {n}: {w}" for w in page.evaluate(SWITCH)]
    for n in range(10):
        resize(page, {"width": 320 if n % 2 else 940, "height": 900})
        redrawn(page)
        wrong += [f"change {n}: {w}" for w in page.evaluate(SWITCH)] if not n % 2 else []
    assert wrong == [], wrong
