"""Overflow sweep in headless Chromium: with realistic data (a deck named like the app's
own copies, a very long deck name, long card names in a full collection, a long member name,
history, a report and a pending proposal) every page is laid out at 18 widths from 320 to 1400
px, with a mouse and on a touch screen, and must never scroll sideways, keep every control
inside the window and inside whatever clips it, and never let two controls overlap. Every
dropdown menu (details.dd) is also opened and its panel must sit inside the window. Skipped
without a Chromium build."""

from __future__ import annotations

import json
import os
import re
from pathlib import Path

import pytest

from mtg_gateway.archidekt_csv import parse_export, to_deck_json

from . import fake_archidekt as FA
from .test_editor_browser import PNG, _link
from .test_history_page import seed_history, store_report
from .test_scan_browser import _chromium_path
from .test_suggest_browser import Server
from .waits import open_page, redrawn

pytest.importorskip("playwright")

LONG_COPY = "Copy of - Sample Commander Deck"
LONGER = "Aesi, Tyrant of Gyre Strait: Lands Matter Big Ramp Value Pile (Budget Upgrade, v3)"
# the longest real card name (141 characters, Unhinged; Scryfall, checked 2026-12-16): the owner's
# pass-4 answer Q3 asks for the longest real text at every phone and tablet size, 100% and 200%
# (tests/test_longest_text_browser.py adds it to the seed's collection)
LONGEST_REAL = (
    "Our Market Research Shows That Players Like Really Long Card Names So We Made this Card to Have "
    "the Absolute Longest Card Name Ever Elemental"
)
CARDS = [
    "Aesi, Tyrant of Gyre Strait",
    "Delver of Secrets // Insectile Aberration",
    "Sol Ring",
    "Arcane Signet",
    "Rampant Growth",
    "Acidic Slime",
    "Opt",
    "Forest",
    "Asmoranomardicadaistinaculdacar",
    "Okiri, Belligerent Bannerkeeper of the Greatest Grand Army",
]
SHEETS_LOADED = """() => [...document.querySelectorAll("link[rel=stylesheet]")].every((l) => l.sheet)"""
WIDTHS = [320, 360, 400, 480, 560, 600, 640, 680, 720, 760, 800, 900, 1000, 1100, 1200, 1300, 1366, 1400]


LONGUSER = "Planeswalker_Archivist_of_the_Multiverse"  # 40 characters, one unbroken word
UNBROKEN = "Superlongunbrokendecknamewithoutanyspace"  # 40 characters, no space to wrap at
UNBROKEN_2 = "Thisisanotherveryveryverylongwordwithnospa"
FOLDERS = [
    "Commander decks in progress and testing builds for Friday Night Magic at the shop",
    "Archiveddecksnolongerplayedbutkeptforreference",
]
LONG_TAGS = ["landfall-and-ramp-synergies-with-an-extra-long-tag-name", "budget under 100 (paper only)"]
LONG64 = "Planeswalker_Archivist_of_the_Multiverse_and_Keeper_of_Every_Dk1"  # 64 characters, unbroken
LONG_CATS = [
    "Rampandlandfallsynergiesunbrokencategorynamenospace",  # 51 characters, no space
    "Card draw and card advantage engines for the long game ahead",
]
# Archidekt's real maximum username length is not verified; 40 unbroken characters is the hostile
# case this sweep uses. Everything a member can type is long and, where possible, unbroken.


def _report_cards() -> list[str]:
    """Every card the seeded report names: its commander and the goldfish run's card lists."""
    from .test_history_page import GOLDFISH

    metrics = json.loads(GOLDFISH.split("```json", 1)[1].split("```", 1)[0])["metrics"]["honesty"]
    names = {"Liesa, Forgotten Archangel", *metrics["modeled_low_impact"]}
    names |= {c["name"] for c in metrics["unrecognized"]}
    names |= {c["name"] for group in metrics["out_of_scope"].values() for c in group}
    return sorted(names)


REPORT_CARDS = _report_cards()


_COLOUR_LETTER = {"White": "W", "Blue": "U", "Black": "B", "Red": "R", "Green": "G"}


def _braced(cost: str) -> str:
    """The export's mana cost ("3GG"; a hybrid symbol is its two colours around a comma, so
    {2}{G/U}{G/U}{G/U} exports as "2G,UG,UG,U") in Archidekt's API spelling ("{3}{G}{G}")."""
    out: list[str] = []
    digits = "".join(ch for ch in cost if ch.isdigit())
    if digits:
        out.append("{" + digits + "}")
    rest = [ch for ch in cost if not ch.isdigit()]
    i = 0
    while i < len(rest):
        if i + 2 < len(rest) and rest[i + 1] == ",":
            out.append("{" + rest[i] + "/" + rest[i + 2] + "}")
            i += 3
        else:
            out.append("{" + rest[i] + "}")
            i += 1
    return "".join(out)


_BASIC = {"Plains": "W", "Island": "U", "Swamp": "B", "Mountain": "R", "Forest": "G", "Wastes": "C"}


def _production(name: str, text: str) -> dict[str, int]:
    """The mana a card makes, from its name (a basic land) or its rules text ("Add {G}{U}")."""
    if name in _BASIC:
        return {_BASIC[name]: 1}
    out: dict[str, int] = {}
    for m in re.finditer(r"Add ((?:\{[WUBRGC]\})+)", text or ""):
        for sym in re.findall(r"\{([WUBRGC])\}", m.group(1)):
            out[sym] = out.get(sym, 0) + 1
    return out


def unpriced(server, deck_id: int = 42) -> None:  # noqa: ANN001
    """Take the prices off one seeded deck again (a test of a deck nobody has priced yet: the
    seed prices every deck since pass-4 item 12)."""
    for row in server.ark.decks[deck_id]["cards"]:
        row.get("card", {}).pop("prices", None)


def _as_live(deck: dict, cards: list) -> None:
    """Give a deck built from the export what the live site sends with each card and the export
    holds too (pass-4 review item 12: the sweep's pages showed empty Cost and Price columns, "No
    mana data" beside a filled curve and a colorless-pips check on a Simic commander): the mana
    cost in braces, the card's colours as its colour identity, and its price."""
    by_name = {c.name: c for c in cards}
    for row in deck["cards"]:
        oracle = row["card"]["oracleCard"]
        c = by_name.get(oracle["name"])
        if c is None:
            continue
        colours = [_COLOUR_LETTER[n] for n in c.colors if n in _COLOUR_LETTER]
        oracle.update(manaCost=_braced(c.mana_cost), colors=colours, colorIdentity=colours)
        # the mana a land or rock makes, as the live site's manaProduction (item 12, T4: with none,
        # the Production bar said "No mana data" beside a filled curve)
        made = _production(c.name, c.card_text)
        if made:
            oracle["manaProduction"] = made
        if c.price is not None:
            row["card"]["prices"] = {"ck": c.price, "tcg": c.price}


@pytest.fixture
def server(tmp_path: Path):
    # the sweep covers the Watchlist page too; writes on, so the seed can add to the collection
    s = Server(tmp_path, watchlists_enabled=True, writes_enabled=True)
    long_cards = ((9801, CARDS[-2]), (9802, CARDS[-1]))
    for cid, name in long_cards:
        FA.CARD_DB.setdefault(name.lower(), {"id": cid, "oracleCard": {"name": name}})
    # the report's cards are real cards, which Scryfall knows (the card viewer reads their text
    # and links from it); a fake that did not know them would hide the viewer's TCGplayer link
    added = [n.lower() for n in REPORT_CARDS if n.lower() not in FA.CARD_DB]
    for k, name in enumerate(REPORT_CARDS):
        FA.CARD_DB.setdefault(name.lower(), {"id": 9900 + k, "oracleCard": {"name": name}})
    fixture = Path(__file__).parent / "fixtures" / "sample_deck.csv"
    cards = parse_export(fixture.read_text(encoding="utf-8"))
    s.ark.decks[44] = to_deck_json(cards, deck_id=44, name=LONG_COPY, owner="alice")
    s.ark.decks[45] = to_deck_json(cards[:20], deck_id=45, name=LONGER, owner="alice")
    s.ark.decks[46] = to_deck_json(cards[:12], deck_id=46, name=UNBROKEN, owner="alice")
    s.ark.users["alice"]["decks"] += [44, 45, 46]
    # another member with the longest username, owning two long-named decks (profile + deck page Follow)
    s.ark.users[LONGUSER] = {"password": "pw-long", "id": 79, "decks": [47, 48]}
    s.ark.decks[47] = to_deck_json(cards[:15], deck_id=47, name=UNBROKEN_2, owner=LONGUSER)
    s.ark.decks[48] = to_deck_json(cards[:15], deck_id=48, name=LONGER, owner=LONGUSER)
    # the longest username seen by the gate (64 characters) with one deck, and a deck of alice's whose
    # categories are long (the editor's heading and chips, the deck page's category headings and odds table)
    s.ark.users[LONG64] = {"password": "pw-64", "id": 80, "decks": [49]}
    s.ark.decks[49] = to_deck_json(cards[:15], deck_id=49, name=LONGER, owner=LONG64)
    s.ark.decks[50] = to_deck_json(cards[:20], deck_id=50, name="Long categories", owner="alice")
    cats = [{"name": c, "isPremier": False, "includedInDeck": True} for c in LONG_CATS]
    s.ark.decks[50]["categories"] += cats
    for k, c in enumerate(s.ark.decks[50]["cards"]):
        if k % 3 != 2:
            c["categories"] = [LONG_CATS[k % 2]]
    s.ark.users["alice"]["decks"].append(50)
    for i, name in enumerate(FOLDERS, 1):
        s.ark.folders.setdefault("alice", []).append({"id": 500 + i, "name": name, "private": False})
    s.ark.deck_folder[44] = 501
    s.ark.deck_folder[46] = 502
    orig_row = s.ark._listing_row

    def row(d):  # long listing tags on every deck but the sample one
        r = orig_row(d)
        if d["id"] != 42:
            r["tags"] = [{"id": 11 + k, "name": t} for k, t in enumerate(LONG_TAGS + ["ramp"])]
        return r

    s.ark._listing_row = row
    for deck_id in (42, 44, 45, 46, 47, 48, 49, 50):
        _as_live(s.ark.decks[deck_id], cards)
    s.ark.add_side_row(42, "Sol Ring")
    s.start()
    try:
        yield s
    finally:
        s.stop()
        for key in added:  # the pool is shared by the tests after this one
            FA.CARD_DB.pop(key, None)


def _pages(server: Server, pending: str) -> list[str]:
    return [
        "/",
        "/decks",
        "/decks?view=list",
        "/decks/42",
        "/decks/42?view=grid",
        "/decks/44",
        "/decks/45?view=grid",
        "/decks/46",
        "/decks/47",
        "/decks/49",
        "/decks/50",
        f"/decks?folder={FOLDERS[0]}",
        "/decks/42/settings",
        "/decks/new",
        "/decks/42/export",
        "/decks/42/compare",
        "/collection?view=grid",
        "/collection?view=list",
        "/search",
        f"/search?q={UNBROKEN_2}",
        "/precons",
        "/users/alice",
        f"/users/{LONGUSER}",
        f"/users/{LONG64}",
        "/history",
        "/history/reports/r1",
        "/watchlist",
        "/activity",
        "/proposals",
        f"/proposals/{pending}",
        "/account",
        "/guide",
        "/scan",
        "/skill",
        "/app",
        "/admin",
        "/admin/users",
        "/admin/activity",
        "/admin/metrics",
        "/logout",
        "/install",
        # the guided setup's steps, with their copy boxes
        "/install?for=claude",
        "/install?for=claude-code",
        "/install?for=chatgpt",
        "/install?for=codex",
    ]


# Measures the page as laid out now: the document's scroll width against its client width, every
# visible control against the window and the nearest ancestor that clips, and pairs of controls
# against each other. Returns the problems found, each a short string.
MEASURE = """
() => {
  const vw = document.documentElement.clientWidth;
  const out = [];
  if (document.documentElement.scrollWidth > vw) out.push('document scrolls sideways by ' +
    (document.documentElement.scrollWidth - vw) + 'px');
  const name = (el) => {
    let s = el.tagName.toLowerCase();
    if (el.id) s += '#' + el.id;
    else if (el.classList.length) s += '.' + [...el.classList].slice(0, 3).join('.');
    const t = (el.getAttribute('aria-label') || el.innerText || el.value || '').trim().slice(0, 28);
    return t ? s + ' "' + t + '"' : s;
  };
  const visible = (el) => {
    const cs = getComputedStyle(el);
    if (cs.display === 'none' || cs.visibility === 'hidden' || parseFloat(cs.opacity) === 0) return false;
    const r = el.getBoundingClientRect();
    if (!(r.width > 0 && r.height > 0)) return false;
    if (el.closest('[hidden],[aria-hidden=true]')) return false;
    for (let d = el.parentElement && el.parentElement.closest('details:not([open])'); d;
         d = d.parentElement && d.parentElement.closest('details:not([open])')) {
      const sm = d.querySelector(':scope > summary');
      if (!(sm && sm.contains(el))) return false;
    }
    return true;
  };
  const clipper = (el) => {
    for (let a = el.parentElement; a && a !== document.body; a = a.parentElement) {
      const cs = getComputedStyle(a);
      if (/(auto|scroll|hidden|clip)/.test(cs.overflowX + cs.overflow)) return a;
    }
    return null;
  };
  const sel = 'button, a.btn, .btn, summary, input:not([type=hidden]), select, textarea, [role=combobox]';
  const pinned = (el) => {
    for (let a = el; a && a !== document.body; a = a.parentElement) {
      const p = getComputedStyle(a).position;
      if (p === 'fixed' || p === 'sticky') return true;
    }
    return false;
  };
  const ctrls = [...document.querySelectorAll(sel)].filter(visible)
    .filter(el => !el.matches('select[aria-hidden=true]'))
    .map(el => ({ el, r: el.getBoundingClientRect(), pinned: pinned(el) }));
  // what a row that scrolls sideways shows of a control: the part inside the row (a chip scrolled
  // past the row's edge is not drawn over its neighbour; loop pass 1: the deck stats' chip row)
  const seen = (el, r) => {
    const c = clipper(el);
    const rolls = c && c.scrollWidth > c.clientWidth && /(auto|scroll)/.test(getComputedStyle(c).overflowX);
    if (!rolls) return r;
    const cr = c.getBoundingClientRect();
    const left = Math.max(r.left, cr.left), right = Math.min(r.right, cr.right);
    return { left, right, top: r.top, bottom: r.bottom };
  };
  for (const { el, r } of ctrls) {
    if (r.right <= 0 || r.left >= vw) continue; // parked off screen on purpose (a hidden file input)
    const c = clipper(el);
    // a control in a row that scrolls sideways (the filter chips, as iOS draws them) is scrolled to
    const scrolls = c && c.scrollWidth > c.clientWidth && /(auto|scroll)/.test(getComputedStyle(c).overflowX);
    if (!scrolls && (r.left < -1 || r.right > vw + 1))
      out.push(name(el) + ' outside the window (' + Math.round(r.left) + '..' + Math.round(r.right) +
        ' of ' + vw + ')');
    if (c) {
      const cr = c.getBoundingClientRect();
      if (r.left < cr.left - 1 || r.right > cr.right + 1)
        if (!(c.scrollWidth > c.clientWidth && getComputedStyle(c).overflowX !== 'hidden'))
          out.push(name(el) + ' clipped by ' + name(c) + ' (' + Math.round(r.left) + '..' +
            Math.round(r.right) + ' of ' + Math.round(cr.left) + '..' + Math.round(cr.right) + ')');
    }
  }
  const flow = ctrls.filter(c => !c.pinned).sort((a, b) => a.r.top - b.r.top);
  for (let i = 0; i < flow.length; i++) for (let j = i + 1; j < flow.length; j++) {
    const a = flow[i], b = flow[j];
    if (b.r.top >= a.r.bottom - 1) break;
    if (a.el.contains(b.el) || b.el.contains(a.el)) continue;
    // Card search's Watch button sits on its picture's corner by design
    const pa = a.el.parentElement;
    if (pa === b.el.parentElement && pa.classList.contains('picwrap')) continue;
    // the one search field's magnifier is its form's submit button, drawn inside the field
    // (ui.search_field, docs/UI-STANDARD.md)
    if (pa === b.el.parentElement && pa.classList.contains('ui-search')) continue;
    const ra = seen(a.el, a.r), rb = seen(b.el, b.r);
    const ox = Math.min(ra.right, rb.right) - Math.max(ra.left, rb.left);
    const oy = Math.min(ra.bottom, rb.bottom) - Math.max(ra.top, rb.top);
    if (ox > 1 && oy > 1)
      out.push(name(a.el) + ' overlaps ' + name(b.el) + ' by ' + Math.round(ox) + 'x' + Math.round(oy) +
        'px');
  }
  return out;
}
"""

# Opens each dropdown menu in turn (its summary's click runs feedback.js's placement) and checks
# the panel against the window; closes it again.
MENUS = """
async () => {
  const vw = document.documentElement.clientWidth, out = [];
  const name = (d) => {
    const s = d.querySelector(':scope > summary');
    const t = (s && (s.getAttribute('aria-label') || s.innerText)) || d.className;
    return 'menu of ' + t.trim().slice(0, 30);
  };
  for (const d of document.querySelectorAll('details.dd')) {
    const sm = d.querySelector(':scope > summary');
    if (!sm) continue;
    const cs = getComputedStyle(sm);
    if (cs.display === 'none' || cs.visibility === 'hidden') continue;
    if (sm.getBoundingClientRect().width === 0) continue;
    sm.click();
    await new Promise(r => setTimeout(r, 0));
    // a row's menu (details.rowmenu) opens as the shared menu (cardmenu.js) instead of the details
    const shared = !d.open && window.MtgMenu && MtgMenu.isOpen() ? document.querySelector('.ctxmenu') : null;
    if (!d.open && !shared) { out.push(name(d) + ' did not open'); continue; }
    const m = shared || d.querySelector(':scope > .menu');
    if (m) {
      const r = m.getBoundingClientRect();
      if (r.left < -1 || r.right > vw + 1 || r.width > vw + 1)
        out.push(name(d) + ' panel outside the window (' + Math.round(r.left) + '..' + Math.round(r.right) +
          ' of ' + vw + ')');
      if (document.documentElement.scrollWidth > vw)
        out.push(name(d) + ' open: document scrolls sideways by ' +
          (document.documentElement.scrollWidth - vw) + 'px');
    }
    if (shared) {
      MtgMenu.close();
      continue;
    }
    sm.click();
    await new Promise(r => setTimeout(r, 0));
    if (d.open) d.removeAttribute('open');
  }
  return out;
}
"""


# After Follow was pressed: the question chip's buttons must be inside the window, uncovered (the
# topmost element at each one's centre is the button itself), and the page must not scroll sideways.
CONFIRM = """
() => {
  const vw = document.documentElement.clientWidth, out = [];
  const chip = document.querySelector('.social .confirm');
  if (!chip) return ['no follow question appeared'];
  const r = chip.getBoundingClientRect();
  if (r.left < -1 || r.right > vw + 1) out.push('question chip outside the window (' + Math.round(r.left) +
    '..' + Math.round(r.right) + ' of ' + vw + ')');
  for (const b of chip.querySelectorAll('button')) {
    const br = b.getBoundingClientRect();
    if (!(br.width > 0 && br.height > 0)) { out.push('"' + b.innerText + '" has no size'); continue; }
    if (br.top < r.top - 1 || br.bottom > r.bottom + 1) out.push('"' + b.innerText + '" is outside the chip');
    const cx = br.left + br.width / 2, cy = br.top + br.height / 2;
    const top = document.elementFromPoint(cx, cy);
    if (!top || !(top === b || b.contains(top))) {
      const t = top ? top.tagName.toLowerCase() + ' "' + (top.innerText || '').trim().slice(0, 24) + '"'
        : 'nothing';
      out.push('"' + b.innerText + '" is covered by ' + t);
    }
  }
  if (document.documentElement.scrollWidth > vw) out.push('document scrolls sideways by ' +
    (document.documentElement.scrollWidth - vw) + 'px with the question open');
  return out;
}
"""


def _seed(server: Server) -> tuple[str, str]:
    import httpx

    sid = _link(server)
    object.__setattr__(server.app.state.gateway.settings, "admin_group", "mtg-admins")
    server.db.upsert_user(
        "user-1",
        email="alice@example.test",
        name="Alexandria Winterbourne-Castellanos",
        preferred_username="alice",
        groups=["mtg-admins"],
    )
    h = httpx.Client(base_url=server.base, cookies={"mtg_session": sid}, timeout=30)
    csrf = re.search(r"name='csrf' value='([0-9a-f]+)'", h.get("/collection").text).group(1)
    r = h.post(
        "/collection/api/add",
        headers={"X-CSRF-Token": csrf},
        json={"items": [{"name": n, "quantity": 1 + i % 3} for i, n in enumerate(CARDS)], "source": "scan"},
    )
    assert r.status_code == 200, r.text
    tags = [{"id": 21, "name": LONG_TAGS[0]}, {"id": 22, "name": "trade binder page 12"}]
    for i, row in enumerate(server.ark.collections.get("alice", {}).values()):  # long collection tags
        if i % 2 == 0:
            row["tags"] = [dict(t) for t in tags]
    # the member's own tag list holds them too, as on Archidekt, so a write of such a record is accepted
    server.ark.collection_tag_lists.setdefault("alice", {}).update(
        {t["id"]: {**t, "color": "#6b7280"} for t in tags}
    )
    server.ark.next_collection_tag_id = max(server.ark.next_collection_tag_id, 22)
    import time

    seed_history(server.db, "user-1", now=int(time.time()))
    store_report(server.db, "user-1", "r1", deck_name=LONGER)
    # saved card models (the Card models page; one is a card the report plays without its effect,
    # one has the longest name, one was saved for an older solo test)
    from mtg_gateway import card_models as CM

    models = [
        (
            "Aegis of the Gods",
            {"statics": [{"kind": "anthem", "power": 1, "toughness": 1, "keywords": ["hexproof"]}]},
        ),
        (
            "Cathars' Crusade",
            {
                "triggers": [
                    {"on": "creature_etb", "do": "pump", "power": 1, "toughness": 1, "duration": "permanent"}
                ]
            },
        ),
        ("Cleric Class", {"triggers": [{"on": "upkeep", "do": "gain_life", "count": "per_creature"}]}),
        (
            CARDS[-1],
            {
                "activated": [{"cost": "{2}{W}{T}", "do": "draw", "count": 2}],
                "grants": {"power": 2, "toughness": 0, "keywords": ["first strike", "vigilance"]},
            },
        ),
        ("Smothering Tithe", {"triggers": [{"on": "upkeep", "do": "treasure", "count": 3}]}),
        ("Archangel of Thune", {"triggers": [{"on": "attack", "do": "gain_life"}]}),
        ("Weird Old Card", {"inert": True}),
    ]
    for i, (name, body) in enumerate(models):
        server.db.put_card_model(
            CM.card_key(name),
            name,
            json.dumps({"name": name, **body}),
            "user-1",
            int(time.time()) - 86400 * (i + 1),
            sim_version="mystic-forge 0000000" if name == "Cleric Class" else CM.SIM_VERSION,
            most=CM.MAX_PER_MEMBER,
        )
    # a watchlist with long, unbroken names and a few days of prices (prices.py)
    with server.db.tx() as c:
        for i, name in enumerate(CARDS[-2:]):
            c.execute(
                "INSERT INTO watch_cards (id, sub, name, set_code, collector_number, finish, scryfall_id, "
                "alert_pct, created_at) VALUES (?, 'user-1', ?, 'cmm', '1234', 'etched', ?, 12.5, 0)",
                (f"w{i}", name, f"id-{i}"),
            )
            for d in range(5):
                c.execute(
                    "INSERT INTO price_points (scryfall_id, day, usd_etched) VALUES (?, date('now', ?), ?)",
                    (f"id-{i}", f"-{d} day", 1234.5 + d),
                )
        c.execute(
            "INSERT INTO watch_decks (sub, deck_id, deck_name, cards_json, refreshed_at, created_at) "
            "VALUES ('user-1', '45', ?, '[]', 0, 0)",
            (UNBROKEN,),
        )
        for d in range(3):
            c.execute(
                "INSERT INTO deck_values (sub, deck_id, day, usd, eur) "
                "VALUES ('user-1', '45', date('now', ?), ?, 1)",
                (f"-{d} day", 9876.5 + d),
            )
    pending = next(p["id"] for p in server.db.list_proposals("user-1", limit=100) if p["state"] == "pending")
    return sid, pending


@pytest.mark.parametrize("touch", [False, True], ids=["mouse", "touch"])
def test_no_page_scrolls_sideways_or_clips_a_control(server: Server, touch: bool) -> None:
    from playwright.sync_api import sync_playwright

    exe = _chromium_path()
    if exe == "missing":
        pytest.skip("no Chromium available for Playwright")
    sid, pending = _seed(server)
    problems: list[str] = []
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=exe, args=["--no-sandbox"])
        kw = {"has_touch": True, "is_mobile": True} if touch else {}
        ctx = browser.new_context(viewport={"width": 1366, "height": 900}, **kw)
        ctx.add_cookies([{"name": "mtg_session", "value": sid, "url": server.base}])
        ctx.route(
            re.compile(r"https://cards\.scryfall\.io/.*"),
            lambda route: route.fulfill(status=200, content_type="image/png", body=PNG),
        )
        # a deck view loaded after the page's kept read has aged (20 s) starts the
        # /decks/{id}/check long-poll (up to 25 s), which "networkidle" would wait out on a starved
        # runner (audit, section 6); without an answer the strip hides, as it does for an
        # unchanged deck, so every other request still settles before the measurement
        ctx.route(re.compile(r"/decks/[^/]+/check(\?|$)"), lambda route: route.abort())
        page = ctx.new_page()
        errors: list[str] = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        for path in _pages(server, pending):
            # a remembered View as (the mtg_view_* cookies) would carry one address's view into the
            # next: each address is swept in the view it names, or the default
            ctx.clear_cookies(name=re.compile(r"^mtg_view_"))
            server.db.delete_prefs("user-1", prefixes=("view.",))  # on the account from 0.7.29
            r = open_page(page, f"{server.base}{path}")
            assert r is not None and r.status == 200, (path, r and r.status)
            # measure only once every stylesheet has applied: on a busy runner a page was once
            # measured unstyled (17 px inline links overlapping, a 493 px wide document)
            page.wait_for_function(SHEETS_LOADED, timeout=10_000)
            for w in WIDTHS:
                page.set_viewport_size({"width": w, "height": 900})
                redrawn(page)
                found = page.evaluate(MEASURE) + page.evaluate(MENUS)
                problems += [f"{path} @{w}px: {f}" for f in found]
        browser.close()
    if os.environ.get("SWEEP_OUT"):
        Path(os.environ["SWEEP_OUT"]).write_text("\n".join(problems))
    assert errors == []
    more = f"\n… {len(problems)} in all" if len(problems) > 80 else ""
    assert problems == [], "\n".join(problems[:80]) + more


FOLLOW_PAGES = [f"/users/{LONGUSER}", f"/users/{LONG64}", "/decks/47", "/decks/49"]


@pytest.mark.parametrize("touch", [False, True], ids=["mouse", "touch"])
def test_follow_question_can_be_answered(server: Server, touch: bool) -> None:
    """Pressing Follow on a profile or deck page with a long owner name shows a question
    whose Follow and No buttons are visible, inside the chip and not under another control, at
    every sweep width, with no sideways scroll (fresh load and press at each width)."""
    from playwright.sync_api import sync_playwright

    exe = _chromium_path()
    if exe == "missing":
        pytest.skip("no Chromium available for Playwright")
    sid, _pending = _seed(server)
    problems: list[str] = []
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=exe, args=["--no-sandbox"])
        kw = {"has_touch": True, "is_mobile": True} if touch else {}
        ctx = browser.new_context(viewport={"width": 1366, "height": 900}, **kw)
        ctx.add_cookies([{"name": "mtg_session", "value": sid, "url": server.base}])
        ctx.route(
            re.compile(r"https://cards\.scryfall\.io/.*"),
            lambda route: route.fulfill(status=200, content_type="image/png", body=PNG),
        )
        # a deck view loaded after the page's kept read has aged (20 s) starts the
        # /decks/{id}/check long-poll (up to 25 s), which "networkidle" would wait out on a starved
        # runner (audit, section 6); without an answer the strip hides, as it does for an
        # unchanged deck, so every other request still settles before the measurement
        ctx.route(re.compile(r"/decks/[^/]+/check(\?|$)"), lambda route: route.abort())
        page = ctx.new_page()
        errors: list[str] = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        for path in FOLLOW_PAGES:
            for w in WIDTHS:
                page.set_viewport_size({"width": w, "height": 900})
                r = open_page(page, f"{server.base}{path}")
                assert r is not None and r.status == 200, (path, r and r.status)
                btn = page.locator("[data-social=follow]")
                btn.wait_for(state="visible")
                if touch:
                    box = btn.bounding_box()
                    page.touchscreen.tap(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
                else:
                    btn.click()
                page.locator(".social .confirm").wait_for(state="visible")
                found = page.evaluate(CONFIRM) + page.evaluate(MEASURE)
                problems += [f"{path} @{w}px: {f}" for f in found]
        browser.close()
    if os.environ.get("SWEEP_OUT"):
        Path(os.environ["SWEEP_OUT"]).write_text("\n".join(problems))
    assert errors == []
    assert problems == [], "\n".join(problems[:80])


def test_the_reports_card_viewer_offers_the_same_shops_as_the_deck_pages(server: Server) -> None:
    """A card pressed on the seeded report opens the one card viewer with EDHREC, TCGplayer and
    Scryfall, as on the deck page: the review seed's fake Scryfall knows the report's cards, so the
    eye review and the click sweep see what the app shows with real Scryfall."""
    from playwright.sync_api import sync_playwright

    exe = _chromium_path()
    if exe == "missing":
        pytest.skip("no Chromium available for Playwright")
    sid, _pending = _seed(server)
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=exe, args=["--no-sandbox"])
        ctx = browser.new_context(viewport={"width": 1366, "height": 900})
        ctx.add_cookies([{"name": "mtg_session", "value": sid, "url": server.base}])
        ctx.route(
            re.compile(r"https://cards\.scryfall\.io/.*"),
            lambda route: route.fulfill(status=200, content_type="image/png", body=PNG),
        )
        page = ctx.new_page()
        failed: list[str] = []
        page.on(
            "response",
            lambda r: failed.append(r.url) if "/cards/api/text" in r.url and r.status != 200 else None,
        )
        open_page(page, f"{server.base}/history/reports/r1")
        page.locator("button.cardlink[data-card]").first.click()
        page.wait_for_selector("[data-shop='tcgplayer']", timeout=10_000)
        shops = page.eval_on_selector_all(
            "a[aria-label$='(opens a new tab)']",
            "as => as.filter(a => a.offsetParent).map(a => a.textContent)",
        )
        browser.close()
    assert failed == []
    assert [s.split(" ")[0] for s in shops if s.split(" ")[0] in ("EDHREC", "TCGplayer", "Scryfall")] == [
        "EDHREC",
        "TCGplayer",
        "Scryfall",
    ]
