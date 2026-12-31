# ruff: noqa: E501
from __future__ import annotations

import pytest

from . import ui_matrix as M
from .test_loop_pass1_browser import _sweep
from .test_overflow_sweep_browser import server  # noqa: F401
from .test_suggest_browser import Server

pytest.importorskip("playwright")

BESIDE = """() => { const vis = e => e && e.getClientRects().length > 0, bad = []; let seen = 0;
  const look = (when) => document.querySelectorAll('.set-row').forEach(r => {
    const name = r.querySelector('.set-label'), b = r.querySelector('.set-badge');
    if (!vis(r) || !vis(b) || !name) return;
    seen++;
    if (b.getBoundingClientRect().top < name.getBoundingClientRect().bottom - 1) bad.push(when + ' ' + r.id); });
  const names = [...document.querySelectorAll('.set-row .set-label')];
  look('own name');
  names.forEach(n => { n.textContent = 'Ab'; });
  look('short name');
  const badge = document.querySelector('#s-row-watchlists_enabled .set-badge');
  let planted = 'none';
  if (%s) { const row = badge.closest('.set-row'), sl = badge.closest('.sl'), set = badge.closest('.set-badges');
    sl.style.display = 'block'; [...set.children].forEach(o => { if (o !== badge) o.style.display = 'none'; });
    set.style.display = badge.style.display = 'inline-flex';
    const before = bad.length; look('planted'); planted = bad.slice(before).join() === 'planted ' + row.id ? 'seen' : 'missed ' + row.id + ':' + bad.slice(before).join();
    bad.length = before; }
  return seen + '|' + planted + '|' + bad.slice(0, 6).join(', '); }"""


def test_every_settings_row_has_its_badge_under_the_name(server: Server) -> None:  # noqa: F811
    res = _sweep(
        server,
        ["/admin/settings"],
        [d.key for d in M.DISPLAYS],
        (1, 2),
        kinds=set(),
        probe=BESIDE % "false",
    )
    assert res.errors == []
    assert len(res.probes) == 2 * len(M.DISPLAYS)
    for p in res.probes:
        seen, _, bad = p[4].split("|")
        assert int(seen) > 2 and bad == "", (p[1], p[3], p[4])


def test_the_badge_check_sees_one_planted_row(server: Server) -> None:  # noqa: F811
    res = _sweep(server, ["/admin/settings"], ["app"], (2,), kinds=set(), probe=BESIDE % "true")
    assert res.errors == []
    assert [p[4].split("|")[1] for p in res.probes] == ["seen"]
