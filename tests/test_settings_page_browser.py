from __future__ import annotations

import os
from pathlib import Path

import pytest

from mtg_gateway.config import MANAGED_SETTINGS
from mtg_gateway.modes import MODE_LABELS

from .test_card_search_filters_browser import CONTRAST
from .test_cardsearch_browser import SIZES, _chromium, _page
from .test_overflow_sweep_browser import MEASURE
from .test_suggest_browser import Server
from .test_text_zoom_browser import ROOT_200, TEXT_200
from .waits import open_page, page_ready

pytest.importorskip("playwright")

SHOTS = os.environ.get("MTG_SETTINGS_SHOTS")
TEXT = (
    ".set-group h2, .set-group summary, .set-label, .set-help, .set-src, .field-err, .range, .unit, "
    ".set-sw, .set-choices label, .set-confirm, .set-nav a, .set-save button, .reset, .notice, "
    ".notice li, .set-badge, .set-confirm .lead, .set-confirm .check, code"
)

TAPS = """
() => [...document.querySelectorAll(
    '.set-group:not(#g-scan) input[type=number], .set-group:not(#g-scan) .msel-btn,'
    + ' .set-sw, .set-choices label, .set-save button, .set-nav a, .reset')]
  .filter(e => e.getBoundingClientRect().width)
  .filter(e => e.getBoundingClientRect().height < 38.5)
  .map(e => (e.id || e.textContent.trim()).slice(0, 30) + ' ' + Math.round(e.getBoundingClientRect().height))
"""


@pytest.fixture
def server(tmp_path: Path):
    s = Server(
        tmp_path, admin_group="mtg-admins", deck_sync_minutes=60, env_set=frozenset({"deck_sync_minutes"})
    )
    s.start()
    try:
        yield s
    finally:
        s.stop()


def _admin(server: Server) -> str:
    sid = server.sign_in()
    server.db.upsert_user(
        "user-1", email="alice@example.test", name="Alice", preferred_username="alice", groups=["mtg-admins"]
    )
    return sid


def _shot(page, name: str, locator=None) -> None:
    if not SHOTS:
        return
    Path(SHOTS).mkdir(parents=True, exist_ok=True)
    if locator is None:
        page.screenshot(path=str(Path(SHOTS) / name), full_page=True)
    else:
        locator.screenshot(path=str(Path(SHOTS) / name))


@pytest.mark.parametrize("width,theme", SIZES)
def test_the_settings_page_reads_and_works_everywhere(server: Server, width: int, theme: str) -> None:
    from playwright.sync_api import sync_playwright

    exe = _chromium()
    sid = _admin(server)
    with sync_playwright() as p:
        browser, page, errors = _page(p, server, sid, width, theme, exe)
        open_page(page, f"{server.base}/admin/settings")
        assert page.locator(".set-row").count() >= 40
        assert page.evaluate(MEASURE) == []
        assert page.evaluate(CONTRAST, TEXT) == []
        assert page.evaluate(TAPS) == []
        _shot(page, f"settings-{width}-{theme}.png")

        sync = page.locator("#f-deck_sync_minutes")
        assert sync.is_disabled() and sync.input_value() == "60"
        assert "MTG_DECK_SYNC_MINUTES" in page.locator("#s-deck_sync_minutes").inner_text()

        page.fill("#f-archidekt_backup_copies", "99")
        page.locator("#g-backups button.primary").click()
        page_ready(page, idle=True)
        err = page.locator("#e-archidekt_backup_copies")
        assert err.is_visible() and "Must be between 1 and 50" in err.inner_text()
        assert page.input_value("#f-archidekt_backup_copies") == "99"
        assert "e-archidekt_backup_copies" in page.get_attribute(
            "#f-archidekt_backup_copies", "aria-describedby"
        )
        assert page.evaluate(CONTRAST, TEXT) == []
        assert page.evaluate(MEASURE) == []
        _shot(page, f"settings-error-{width}-{theme}.png", page.locator("#g-backups"))

        page.fill("#f-archidekt_backup_copies", "12")
        page.locator("#s-row-backup_hour_utc input").fill("5")
        page.locator("#g-backups button.primary").click()
        page_ready(page, idle=True)
        assert "saved=backups" in page.url
        notice = page.locator(".notice.ok")
        assert notice.is_visible()
        assert "Backup copies kept per deck: 10 → 12" in notice.inner_text()
        assert "Nightly backup hour (UTC): 3 → 5 (after a restart)" in notice.inner_text()
        src = page.locator("#s-backup_hour_utc").inner_text()
        assert "Changed here by alice" in src and "uses 3 until it restarts" in src
        assert page.evaluate(CONTRAST, TEXT) == []
        assert page.evaluate(MEASURE) == []
        _shot(page, f"settings-saved-{width}-{theme}.png", page.locator("main"))

        assert page.is_checked("#f-update_check")
        page.focus("#f-update_check")
        page.keyboard.press("Space")
        assert not page.is_checked("#f-update_check")

        page.locator("#g-scan summary").click()
        assert page.locator("#f-scan_art_max_distance").is_visible()
        assert page.evaluate(MEASURE) == []
        browser.close()
    assert errors == []


CHOICES_WHOLE = """
() => [...document.querySelectorAll('.set-choices label')]
  .filter(l => l.scrollWidth > l.clientWidth + 1 || l.scrollHeight > l.clientHeight + 1)
  .map(l => l.textContent.trim())
"""


@pytest.mark.parametrize(
    ("width", "zoom"),
    [(344, ""), (360, ""), (1280, ""), (360, "root"), (673, "root"), (360, "text"), (673, "text")],
)
def test_review_round_1_settings_details(server: Server, width: int, zoom: str) -> None:
    from playwright.sync_api import sync_playwright

    exe = _chromium()
    sid = _admin(server)
    with sync_playwright() as p:
        browser, page, errors = _page(p, server, sid, width, "light", exe)
        open_page(page, f"{server.base}/admin/settings")
        if zoom:
            page.evaluate(ROOT_200 if zoom == "root" else TEXT_200)
        code = page.locator("#s-deck_sync_minutes code")
        assert code.inner_text() == "MTG_DECK_SYNC_MINUTES"
        assert page.evaluate(MIDWORD_BREAKS) == []
        modes = page.locator("#s-row-approval_mode_max .set-choices label")
        assert modes.all_inner_texts() == [MODE_LABELS["manual"], MODE_LABELS["semi"], MODE_LABELS["auto"]]
        assert page.evaluate(CHOICES_WHOLE) == []
        assert page.evaluate(MEASURE) == []
        assert page.evaluate(CONTRAST, TEXT) == []
        _shot(page, f"settings-r1-{width}-{zoom or 'plain'}.png", page.locator("#g-approvals"))
        if zoom:
            browser.close()
            assert errors == []
            return

        page.fill("#f-archidekt_backup_copies", "99")
        page.fill("#f-snapshots_per_deck", "10")
        page.locator("#g-backups button.primary").click()
        page_ready(page, idle=True)
        tick = page.locator("#s-row-snapshots_per_deck input[type=checkbox]")
        red = page.locator("#e-archidekt_backup_copies").evaluate("e => getComputedStyle(e).color")
        assert tick.evaluate("t => getComputedStyle(t).borderTopColor") != red
        assert (
            page.locator("#f-archidekt_backup_copies").evaluate("e => getComputedStyle(e).borderTopColor")
            == red
        )

        open_page(page, f"{server.base}/admin/settings")
        page.locator("#s-row-backup_hour_utc input").fill("5")
        page.locator("#g-backups button.primary").click()
        page_ready(page, idle=True)
        page.fill("#f-backup_keep_days", "20")
        page.locator("#s-row-backup_hour_utc .reset").click()
        page_ready(page, idle=True)
        assert page.input_value("#f-backup_keep_days") == "20"
        assert page.input_value("#s-row-backup_hour_utc input") == "3"
        warn = page.locator(".notice.warn", has_text="Not saved yet")
        assert warn.inner_text() == (
            "Not saved yet: “Days of nightly backups kept”. What you typed is still in the form; "
            "press “Save backups” to keep it."
        )
        assert page.evaluate(CONTRAST, TEXT) == []
        browser.close()
    assert errors == []


LOCKED = {
    "apply_in_chat": False,
    "deck_sync_minutes": 60,
    "archidekt_backups": False,
    "watchlists_enabled": False,
    "update_check": False,
}

LOCKED_ROWS = """
(keys) => {
  function rgb(s) { const m = s.match(/[\\d.]+/g); return m ? m.map(Number) : [0, 0, 0, 1]; }
  function lum(c) {
    const v = c.slice(0, 3).map(x => {
      x /= 255;
      return x <= 0.03928 ? x / 12.92 : Math.pow((x + 0.055) / 1.055, 2.4);
    });
    return 0.2126 * v[0] + 0.7152 * v[1] + 0.0722 * v[2];
  }
  function bg(el) {
    for (let e = el; e; e = e.parentElement) {
      const c = rgb(getComputedStyle(e).backgroundColor);
      if (c.length < 4 || c[3] > 0.9) return c;
    }
    return rgb(getComputedStyle(document.body).backgroundColor);
  }
  function ratio(el) {
    const cs = getComputedStyle(el), b = bg(el), f = rgb(cs.webkitTextFillColor || cs.color);
    const op = parseFloat(cs.opacity);
    let c = f.length > 3 ? f.slice(0, 3).map((x, i) => x * f[3] + b[i] * (1 - f[3])) : f;
    if (op < 1) c = c.map((x, i) => x * op + b[i] * (1 - op));
    const a = lum(c), z = lum(b);
    return (Math.max(a, z) + 0.05) / (Math.min(a, z) + 0.05);
  }
  const editable = getComputedStyle(document.querySelector('#f-proposal_expiry_days')).backgroundColor;
  return keys.map(key => {
    const row = document.getElementById('s-row-' + key);
    const ctls = [...row.querySelectorAll('input, select, button')];
    const shown = ctls.filter(c => c.type !== 'hidden' && (c.type !== 'radio' || c.checked))
      .map(c => c.type === 'checkbox' ? (c.checked ? 'on' : 'off') :
        c.type === 'radio' ? c.value : (c.classList.contains('msel-btn') ? c.innerText : c.value))
      .filter(v => v);
    const faces = [...row.querySelectorAll(
      'input:not([type=radio]):not([type=checkbox]), .msel-btn, .set-sw, .set-choices label')]
      .filter(e => e.getBoundingClientRect().width);
    return {
      key,
      locked: row.classList.contains('locked'),
      line: row.querySelector('.set-lock') && row.querySelector('.set-lock').innerText,
      all_disabled: ctls.length > 0 && ctls.every(c => c.disabled),
      shown,
      low: faces.map(e => ratio(e)).filter(r => r < 4.5).map(r => r.toFixed(2)),
      grey: faces.every(e => getComputedStyle(e).backgroundColor !== editable),
      reset: !!row.querySelector('.reset'),
      tick: !!row.querySelector('.set-confirm'),
    };
  });
}
"""


@pytest.fixture
def locked_server(tmp_path: Path):
    s = Server(tmp_path, admin_group="mtg-admins", env_set=frozenset(LOCKED), **LOCKED)
    s.start()
    try:
        yield s
    finally:
        s.stop()


@pytest.mark.parametrize("width,theme", [*SIZES, (673, "light"), (673, "dark"), (344, "light")])
def test_a_setting_the_stack_sets_shows_greyed_out_and_cannot_be_changed(
    locked_server: Server, width: int, theme: str
) -> None:
    from playwright.sync_api import sync_playwright

    exe = _chromium()
    sid = _admin(locked_server)
    with sync_playwright() as p:
        browser, page, errors = _page(p, locked_server, sid, width, theme, exe)
        open_page(page, f"{locked_server.base}/admin/settings")
        rows = {r["key"]: r for r in page.evaluate(LOCKED_ROWS, list(LOCKED))}
        for key, r in rows.items():
            env = "MTG_" + key.upper()
            assert r["locked"] and r["all_disabled"] and not r["reset"] and not r["tick"], r
            assert r["line"] == (
                f"Set in your stack as {env}, so it can't be changed here. Change or remove it in your "
                "stack, then redeploy."
            )
            assert r["low"] == [] and r["grey"], r
        for key in ("apply_in_chat", "archidekt_backups", "watchlists_enabled", "update_check"):
            assert rows[key]["shown"] == ["off"], key
        assert rows["deck_sync_minutes"]["shown"] == ["60"]
        assert page.locator(".set-stack").count() == 0
        for key in LOCKED:
            assert "Set in your stack" in page.locator(f"#s-row-{key} .sl .set-badge").all_inner_texts(), key
        chip = page.locator(".set-nav .lockchip")
        assert chip.inner_text().split() == ["Set", "in", "your", "stack", "5"]
        chip.click()
        assert chip.get_attribute("aria-pressed") == "true" and page.url.endswith("?locked=1")
        shown = page.evaluate(
            "() => [...document.querySelectorAll('.set-row')].filter(r => r.offsetHeight).map(r => r.id)"
        )
        assert shown == [f"s-row-{k}" for k in MANAGED_SETTINGS if k in LOCKED]
        assert page.evaluate(MEASURE) == []
        _shot(page, f"settings-locked-only-{width}-{theme}.png")
        chip.click()
        assert chip.get_attribute("aria-pressed") == "false"
        assert page.locator(".set-row:visible").count() > len(LOCKED)
        landed = set()
        for _ in range(150):
            page.keyboard.press("Tab")
            landed.add(page.evaluate("() => (document.activeElement.closest('.set-row') || {}).id || ''"))
        assert not {f"s-row-{k}" for k in LOCKED} & landed
        num = page.locator("#f-deck_sync_minutes")
        assert num.get_attribute("disabled") is not None
        assert "s-deck_sync_minutes" in num.get_attribute("aria-describedby")
        assert page.evaluate(MEASURE) == []
        assert page.evaluate(CONTRAST, TEXT) == []
        _shot(page, f"settings-locked-{width}-{theme}.png", page.locator("#g-general"))
        _shot(page, f"settings-locked-approvals-{width}-{theme}.png", page.locator("#g-approvals"))
        browser.close()
    assert errors == []


MIDWORD_BREAKS = """
() => [...document.querySelectorAll('.set-lock code')].flatMap(c => {
  const text = c.textContent, out = [];
  const walker = document.createTreeWalker(c, NodeFilter.SHOW_TEXT);
  const chars = [];
  for (let n = walker.nextNode(); n; n = walker.nextNode())
    for (let i = 0; i < n.length; i++) chars.push([n, i]);
  let top = null;
  chars.forEach(([n, i], k) => {
    const r = document.createRange(); r.setStart(n, i); r.setEnd(n, i + 1);
    const t = Math.round(r.getBoundingClientRect().top);
    if (top !== null && t > top + 2 && text[k - 1] !== '_') out.push(text.slice(0, k) + '|' + text.slice(k));
    top = t;
  });
  return out;
})
"""

LOCKED_CHOICES = """
(keys) => keys.map(key => {
  const row = document.getElementById('s-row-' + key);
  const labels = [...row.querySelectorAll('.set-sw, .set-choices label')];
  return {
    key,
    words: labels.map(l => l.innerText.trim()),
    chosen: labels.filter(l => l.querySelector('input').checked).map(l => l.innerText.trim()),
    segInputs: [...row.querySelectorAll('.set-sw input')].map(i => getComputedStyle(i).opacity),
    dashedRadios: [...row.querySelectorAll('input[type=radio], input[type=checkbox]')]
      .filter(i => getComputedStyle(i).borderTopStyle === 'dashed').length,
  };
})
"""


@pytest.mark.parametrize(
    ("width", "theme", "zoom"),
    [
        (344, "light", "text"),
        (360, "light", "text"),
        (360, "dark", "root"),
        (1280, "light", ""),
        (1280, "dark", ""),
    ],
)
def test_a_locked_setting_shows_its_value_in_words_and_its_variable_whole(
    locked_server: Server, width: int, theme: str, zoom: str
) -> None:
    from playwright.sync_api import sync_playwright

    exe = _chromium()
    sid = _admin(locked_server)
    with sync_playwright() as p:
        browser, page, errors = _page(p, locked_server, sid, width, theme, exe)
        open_page(page, f"{locked_server.base}/admin/settings")
        if zoom:
            page.evaluate(ROOT_200 if zoom == "root" else TEXT_200)
        assert page.evaluate(MIDWORD_BREAKS) == []
        (backups,) = page.evaluate(LOCKED_CHOICES, ["archidekt_backups"])
        assert backups["words"] == ["Off"] and backups["chosen"] == [], backups
        assert backups["segInputs"] and set(backups["segInputs"]) == {"0"}, backups
        assert backups["dashedRadios"] == 0
        assert page.evaluate(MEASURE) == []
        assert page.evaluate(CONTRAST, TEXT) == []
        _shot(page, f"settings-locked-r2-{width}-{theme}-{zoom or 'plain'}.png", page.locator("#g-backups"))
        browser.close()
    assert errors == []


CONFIRMS = """
() => [...document.querySelectorAll('.set-confirm')].filter(b => b.offsetHeight)
  .map(b => b.closest('.set-row').id + ': ' + b.querySelector('.lead').innerText.trim())
"""


@pytest.mark.parametrize(("width", "theme"), [(344, "light"), (390, "dark"), (673, "light"), (1280, "dark")])
def test_a_confirmation_tick_shows_only_after_lowering_or_turning_off(
    server: Server, width: int, theme: str
) -> None:
    from playwright.sync_api import sync_playwright

    exe = _chromium()
    sid = _admin(server)
    with sync_playwright() as p:
        browser, page, errors = _page(p, server, sid, width, theme, exe)
        open_page(page, f"{server.base}/admin/settings")
        assert page.evaluate(CONFIRMS) == []
        hint = page.locator("#g-backups .set-save .unsaved")
        assert hint.inner_text() == ""
        page.fill("#f-archidekt_backup_copies", "5")
        assert page.evaluate(CONFIRMS) == [
            "s-row-archidekt_backup_copies: You lowered this from 10 to 5. Tick the box below to confirm "
            "lowering this."
        ]
        assert hint.inner_text() == "1 change not saved yet"
        page.locator("#s-row-archidekt_backups .set-sw").click()
        assert len(page.evaluate(CONFIRMS)) == 2 and hint.inner_text() == "2 changes not saved yet"
        assert "You turned this off." in page.evaluate(CONFIRMS)[0]
        assert page.evaluate(MEASURE) == []
        assert page.evaluate(CONTRAST, TEXT) == []
        _shot(page, f"settings-confirm-{width}-{theme}.png", page.locator("#g-backups"))
        page.locator("#s-row-archidekt_backups .set-sw").click()
        page.fill("#f-archidekt_backup_copies", "20")
        assert page.evaluate(CONFIRMS) == [] and hint.inner_text() == "1 change not saved yet"
        page.fill("#f-snapshots_per_deck", "10")
        page.locator("#g-backups button.primary").click()
        page_ready(page, idle=True)
        assert page.evaluate(CONFIRMS) == [
            "s-row-snapshots_per_deck: You lowered this from 25 to 10. Tick the box below to confirm "
            "lowering this."
        ]
        page.check("input[name=confirm_snapshots_per_deck]")
        page.locator("#g-backups button.primary").click()
        page_ready(page, idle=True)
        assert "saved=backups" in page.url
        browser.close()
    assert errors == []
