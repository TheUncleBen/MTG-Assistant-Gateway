from __future__ import annotations

import json

import pytest

from . import ui_cohesion as C
from . import ui_matrix as M
from .test_overflow_sweep_browser import _seed, server  # noqa: F401
from .test_scan_browser import _chromium_path
from .test_suggest_browser import Server

pytest.importorskip("playwright")

LIMITS = {
    "title": 2,
    "h2": 7,
    "h3": 4,
    "button:plain": 12,
    "button:primary": 1,
    "button:danger": 2,
    "button:danger-outline": 2,
    "icon-button:plain": 8,
    "capsule": 1,
    "disclosure": 2,
    "chip:plain": 5,
    "chip:chosen": 1,
    "label": 1,
    "tag": 3,
    "badge": 2,
    "field": 5,
    "field:disabled": 1,
    "textarea": 1,
    "switch": 9,
    "tick:checkbox": 1,
    "tick:checkbox:on": 1,
    "tick:radio": 1,
    "tick:radio:on": 1,
    "row:nav": 4,
    "row:setting": 1,
    "row:table": 2,
    "row:menu": 3,
    "row:option": 2,
    "box": 2,
    "menu": 4,
    "list": 2,
    "panel": 36,
}
LAYERS = 12


@pytest.mark.parametrize("theme", ["light", "dark"])
@pytest.mark.parametrize("screen", ["app", "laptop"])
def test_every_page_draws_each_role_in_the_standards_looks(server: Server, screen: str, theme: str) -> None:  # noqa: F811
    if _chromium_path() == "missing":
        pytest.skip("no Chromium available for Playwright")
    sid, pending = _seed(server)
    server.app.state.gateway.decks.archidekt_budget.per_window = 100_000
    paths = [p for p in M.pages(pending) if "#" not in p]
    displays = [d for d in M.DISPLAYS if d.key == screen]
    rows = C.census(server, sid, paths, displays, (theme,), LAYERS)
    assert {p.split("?")[0] for p in paths} <= {r["page"].split("?")[0] for r in rows}
    assert {"box", "menu", "list"} <= {r["role"] for r in rows}
    summary = C.summarize(rows)
    over = []
    for role, limit in LIMITS.items():
        looks = summary.get(role, {}).get(screen, {})
        if len(looks) > limit:
            detail = "; ".join(
                f"{k} on {sorted(v['pages'])[:4]} e.g. {sorted(v['els'])[:2]}"
                for k, v in sorted(looks.items(), key=lambda kv: kv[1]["count"])
            )
            over.append(f"{role}: {len(looks)} looks (at most {limit}): {detail}")
    assert over == [], "\n".join(over) + "\n" + json.dumps(LIMITS)
