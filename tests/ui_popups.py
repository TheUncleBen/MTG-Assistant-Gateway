# ruff: noqa: E501
from __future__ import annotations

import ast
import fnmatch
import heapq
import json
import re
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path

from . import stuck_browser
from . import ui_matrix as M
from . import ui_places as PL
from .waits import open_page

LIB = f"(() => {{\n{M.PICTURES}\n{M.BOX_RULES}\n{(Path(__file__).parent / 'ui_popups.js').read_text(encoding='utf-8')}\n}})();"

MODES = (
    {"key": "100%", "name": "", "factor": 1, "pct": 100},
    {"key": "200% text", "name": "text", "factor": 2, "pct": 200},
    {"key": "200% browser", "name": "browser", "factor": 2, "pct": 200},
)

ALSO = [
    "/decks/47",
    "/decks/42/compare?with=50",
    "/cards?q=s",
    "/forum/Archidekt/General",
    "/forum/thread/700001",
    "/forum/thread/700002",
    "/lists/templates",
    "/lists/tags",
    "/lists/btags",
    "/lists/custom?new=1",
    "/account/details/profile",
    "/account/details/backups",
    "/account/details/notifications",
    "/lists/defaults",
    "/account/details/choices",
    "/account/assistants/claude",
    "/account/assistants/claude?confirm=auto",
    "/binder?list=Friday Night Magic wants",
    "/collection?view=grid&restore=bindercopy1",
    "/history/models?remove=Weird Old Card",
    "/admin/users?open=user-2",
    "/admin/models?remove=weird old card&by=user-1",
]
ASK = "#ask"
PLACED = "#places"
NO_PICTURES = [
    f"{M.BROKEN}{p}"
    for p in (
        "/collection?view=grid",
        "/decks/42?view=grid",
        "/decks/42?view=stacks",
        "/decks/42?view=scroll",
        "/decks/42/goldfish",
        "/watchlist",
        "/cards?q=s",
    )
]
TICK = """() => {
  const box = [...document.querySelectorAll('main input[type=checkbox][name]')].find((e) => !e.checked && e.getClientRects().length);
  if (box) box.click();
}"""
ASKS = {
    "/cards?q=s": "btn.add|Add .* to a deck",
    "/decks/42": r"^LI\|row\|",
    "/decks/42/settings": ".",
    "/proposals": "Reject|Apply",
}
QUESTION = {
    "ok": True,
    "needs_confirm": True,
    "title": "Save this change?",
    "why": "This change touches more cards than usual and can't be undone from here.",
    "text": "This change touches more cards than usual and can't be undone from here.",
    "proposal_id": "p1",
    "version": 1,
}
NOT_OPENED: dict[tuple[str, str], tuple[int, str]] = {
    ("deck.js", "else if (window.MtgBox) window.MtgBox.openElement("): (
        1,
        "used only if the package script is missing; the same box opens through that script",
    ),
}
ELSEWHERE: dict[str, dict[tuple[str, str], tuple[int, str]]] = {
    "app": {
        ("deck.js", 'Menu.open({ head: "More ways to add"'): (
            1,
            "a button of wide screens; checked on laptop",
        ),
    },
    "laptop": {
        ("deck.js", 'Menu.open({ head: "Deck tools"'): (1, "a button of narrow screens; checked on app"),
        ("deck.js", 'Box.open({ title: "View"'): (1, "a button of narrow screens; checked on app"),
        ("searchpanel.js", 'if (Layers) pickLayer = Layers.open({ name: "pickm"'): (
            1,
            "a sheet of narrow screens; checked on app",
        ),
        ("searchpanel.js", 'sheet.setAttribute("role", "dialog")'): (
            1,
            "a sheet of narrow screens; checked on app",
        ),
        ("searchpanel.js", 'if (!sheetLayer && Layers) sheetLayer = Layers.open({ name: "sheet"'): (
            1,
            "a sheet of narrow screens; checked on app",
        ),
        ("sitesearch.js", 'if (!layer && Layers) layer = Layers.open({ name: "topsearch"'): (
            1,
            "the folded search box of narrow screens; checked on app",
        ),
    },
}
RECIPES = [
    {
        "what": "the ? key",
        "key": "?",
    },
]

SITES = r"""
(() => {
  const log = (window.__sites = new Set());
  let depth = 0;
  const note = (skip, opens) => {
    const lines = (new Error().stack || '').split('\n').slice(skip);
    if (opens) window.__opener = '';
    for (const line of lines.slice(0, 4)) {
      const m = /\/([\w.-]+\.js)(?:\?[^:]*)?:(\d+):\d+/.exec(line);
      if (m) log.add(m[1] + ':' + m[2]);
      if (m && opens && !window.__opener) window.__opener = m[1] + ':' + m[2];
    }
  };
  const wrap = (obj, keys) => {
    for (const k of keys) {
      const f = obj && obj[k];
      if (typeof f !== 'function' || f.__pp) continue;
      const w = function () {
        note(2, !depth);
        depth += 1;
        try { return f.apply(this, arguments); } finally { depth -= 1; }
      };
      w.__pp = true;
      try { obj[k] = w; } catch (e) { continue; }
    }
    return obj;
  };
  const watch = { MtgBox: ['open', 'openElement', 'confirm'], MtgMenu: ['open'], MtgPrintPick: ['open'], MtgCardView: ['open'], MtgLayers: ['open'] };
  for (const [k, keys] of Object.entries(watch)) {
    let held;
    Object.defineProperty(window, k, { configurable: true, get: () => held, set: (v) => { held = wrap(v, keys); } });
  }
  const set = Element.prototype.setAttribute;
  Element.prototype.setAttribute = function (k, v) {
    if (k === 'role' && /^(dialog|alertdialog|menu|listbox)$/.test(v)) note(2);
    return set.call(this, k, v);
  };
})();
"""


_ALIAS = re.compile(r"(\w+)\s*=\s*window\.Mtg(?:Box|Menu|PrintPick|CardView|Layers)\b")
_GLOBAL = re.compile(r"window\.Mtg(?:Box|Menu|PrintPick|CardView|Layers)")
_OPENS = re.compile(r"(?<![\w$.])((?:window\.)?[\w$.]+)\.(open|openElement|confirm)\(")
_ROLE = re.compile(r"setAttribute\(\"role\", \"(?:dialog|alertdialog|menu|listbox)\"\)")


def call_sites() -> dict[str, str]:
    from mtg_gateway import theme

    out: dict[str, str] = {}
    for f in sorted((Path(theme.__file__).parent / "static").glob("*.js")):
        text = f.read_text(encoding="utf-8")
        names = set(_ALIAS.findall(text))
        for i, line in enumerate(text.split("\n"), 1):
            opens = any(m[1] in names or _GLOBAL.fullmatch(m[1]) for m in _OPENS.finditer(line))
            if opens or _ROLE.search(line):
                out[f"{f.name}:{i}"] = " ".join(line.split())
    return out


BOX_NAMES = {
    "assistants.py:app_html": "disc",
    "card_models_view.py:confirm_box_html": "rm-mine-*",
    "deck_extras.py:report_box_html": "report",
    "history_view.py:delete_box_html": "rep-del",
    "report_page.py:remove_model_boxes": "rm-model-*",
    "watchlist_page.py:_box": "w-*",
}
BOXES_NOT_OPENED: dict[str, str] = {}


def drawn_boxes() -> dict[str, str]:
    from mtg_gateway import theme

    out: dict[str, str] = {}
    for f in sorted(Path(theme.__file__).parent.rglob("*.py")):
        tree = ast.parse(f.read_text(encoding="utf-8"))
        words = {
            n.targets[0].id: n.value.value
            for n in tree.body
            if isinstance(n, ast.Assign)
            and isinstance(n.targets[0], ast.Name)
            and isinstance(n.value, ast.Constant)
        }
        for fn in [n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef | ast.AsyncFunctionDef)]:
            for n in ast.walk(fn):
                if isinstance(n, ast.Call) and ast.unparse(n.func) == "ui.box":
                    name = n.args[0] if n.args else ast.Constant("")
                    at = f"{f.name}:{fn.name}"
                    known = name.value if isinstance(name, ast.Constant) else words.get(ast.unparse(name))
                    out[f"{f.name}:{n.lineno}"] = str(known or BOX_NAMES.get(at) or f"unnamed in {at}")
    return out


def unopened(opened: set[str], drawn: set[str], boxes: dict[str, str], known: dict[str, str]) -> list[str]:
    out = [f"#{i} is on a page and never opened" for i in sorted(drawn - opened)]
    for at, name in boxes.items():
        if not fnmatch.filter(opened, name) and name not in known:
            out.append(f"{at} #{name} never opened")
    out += [
        f"#{name} is listed as not opened, but it opens" for name in known if fnmatch.filter(opened, name)
    ]
    out += [f"#{name} is listed, but no code draws it" for name in known if name not in boxes.values()]
    return out


def missed(
    reached: set[str], sites: dict[str, str], known: dict[tuple[str, str], tuple[int, str]]
) -> list[str]:
    left: dict[tuple[str, str] | None, list[str]] = {}
    for at, code in sites.items():
        if at in reached:
            continue
        fits = [k for k in known if at.split(":")[0] == k[0] and code.startswith(k[1])]
        left.setdefault(max(fits, key=lambda k: len(k[1]), default=None), []).append(at)
    out = [f"{at} never opened: {sites[at][:160]}" for at in left.pop(None, [])]
    for key, (count, _) in known.items():
        got = left.get(key, [])
        if len(got) != count:
            out.append(f"{key[0]}: {len(got)} not opened, {count} listed: {key[1]} {got}")
    return out


@contextmanager
def pictured(server):
    from . import fake_archidekt as FA

    cards = [v for v in FA.CARD_DB.values() if "uid" not in v]
    cards += [
        c["card"] for deck in server.ark.decks.values() for c in deck["cards"] if "uid" not in c["card"]
    ]
    given = [c for i, c in enumerate(cards) if i % 4 != 3]
    for i, card in enumerate(given):
        card["uid"] = f"00000000-0000-4000-9000-{i:012d}"
    try:
        yield
    finally:
        for card in given:
            card.pop("uid", None)


def furnish(server) -> None:
    from mtg_gateway import collection_bulk

    root = 300042
    server.ark.comments[root] = [
        {
            "id": 555001 + i,
            "text": text,
            "owner": {"id": server.ark._user_id(who), "username": who, "avatar": None, "frame": None},
            "parent": root,
            "originalPost": root,
            "createdAt": "2026-10-10T12:00:00Z",
            "editedAt": None,
            "points": 0,
            "userInput": 0,
            "childrenCount": 0,
            "children": {"count": 0, "results": []},
            "archived": False,
            "locked": False,
            "type": 4,
        }
        for i, (who, text) in enumerate((("amy", "Try Cultivate."), ("alice", "Good idea, thanks.")))
    ]
    for event, title in (("applied", "Applied · Sample Commander Deck"), ("price", "Price drop · Sol Ring")):
        server.db.add_gateway_alert("user-1", event, title, "2 changes applied.", "/history")
    server.db.upsert_user(
        "user-2", email="bob@example.test", name="Bob Builder", preferred_username="bob", groups=[]
    )
    server.db.save_client(
        "app-1", {"client_name": "Claude", "redirect_uris": ["https://claude.ai/api/mcp/auth_callback"]}
    )
    server.db.save_token(
        "token-1",
        kind="access",
        client_id="app-1",
        sub="user-1",
        scopes=[],
        resource=None,
        family="family-1",
        expires_at=2**31,
    )
    card = {"card_id": 9003, "name": "Sol Ring", "quantity": 2, "set": "cmr", "collector_number": "472"}
    card |= {"finish": "nonfoil", "condition": "NM", "language": "EN", "tags": [], "scryfall_id": ""}
    server.db.save_snapshot(
        "bindercopy1",
        owner_sub="user-1",
        deck_id=collection_bulk.TARGET,
        proposal_id=None,
        fingerprint="",
        deck={"name": collection_bulk.NAME, "kind": "binder", "tags": [], "cards": [card]},
    )
    with server.db.tx() as c:
        c.execute("UPDATE watch_cards SET list_name = 'Friday Night Magic wants' WHERE id = 'w1'")
    PL.stock(server)


@dataclass
class PopSweep:
    findings: list[M.Finding] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    excused: list[dict] = field(default_factory=list)
    popups: list[dict] = field(default_factory=list)
    sites: set[str] = field(default_factory=set)
    fixed: set[str] = field(default_factory=set)
    ids: set[str] = field(default_factory=set)
    drawn: set[str] = field(default_factory=set)


def paths_of(pending: str) -> list[str]:
    listed = [p for p in M.pages(pending) if "#" not in p] + ALSO
    return listed + PL.PAGES + [f"{p}{PLACED}" for p in PL.PLACES] + NO_PICTURES


COST = {
    "/decks/42": 284,
    "/decks/42?view=grid": 222,
    "/decks/42?view=stacks": 184,
    "/decks/42?view=table": 153,
    "/decks/42?view=scroll": 122,
    "/decks/50": 108,
    "/cards?q=s": 93,
    "/collection?view=grid": 69,
    "/decks/47": 64,
    "/decks": 61,
    "/history/reports/r2": 58,
    "/cards": 41,
    "/watchlist": 36,
    "/history/reports/r1": 34,
    "/decks?view=list": 30,
    "/": 29,
    "/decks/45#places": 29,
    "/decks/42/settings": 24,
    "/account/details": 23,
    "/decks/42/goldfish": 20,
    "/binder?show=all": 19,
    "/collection/wants": 18,
    "/lists/custom": 17,
    "/collection?view=list": 16,
    "/history/reports/r3": 15,
    "/collection?view=grid&restore=bindercopy1": 14,
}
OTHER_COST = 5


def part_of(paths: list[str], part: int, parts: int) -> list[str]:
    bins = [(0, n) for n in range(parts)]
    mine = set()
    for path in sorted(paths, key=lambda p: -COST.get(p, OTHER_COST)):
        spent, n = heapq.heappop(bins)
        if n == part:
            mine.add(path)
        heapq.heappush(bins, (spent + COST.get(path, OTHER_COST), n))
    return [p for p in paths if p in mine]


def shorts() -> list[list[str]]:
    return [[a, b] for _, a, b in M.SHORT_WORDS]


def preview(request) -> bool:
    sent = request.post_data or ""
    if request.url.endswith("/proposals/select"):
        return "box=1" in sent
    return request.url.endswith("/proposals/undo") and "action=undo" not in sent


def options(
    themes: tuple[str, ...],
    modes,
    seen: list[str],
    budget: int,
    recipes=(),
    bars=(),
    dead=(),
    pops=True,
    only=None,
    first=None,
    boxes=(),
    rest=False,
    places=None,
) -> dict:
    return {
        "themes": list(themes),
        "scales": list(modes),
        "seen": seen,
        "budget": budget,
        "depth": 3,
        "bars": list(bars),
        "dead": list(dead),
        "pops": pops,
        "only": only,
        "first": first,
        "boxes": list(boxes),
        "rest": rest,
        "places": places and [{**at, "go": i} for i, at in enumerate(places)],
        "recipes": list(recipes or RECIPES),
        "shorts": shorts(),
    }


def sweep(
    server,
    sid: str,
    paths: list[str],
    *,
    displays: list[M.Display] = M.POP_DISPLAYS,
    themes: tuple[str, ...] = M.THEMES,
    modes=MODES,
    pops: bool = True,
    rest: bool = False,
    log=None,
    into: PopSweep | None = None,
    patience: float = 1200,
) -> PopSweep:
    res = into or PopSweep()
    stuck_browser.with_a_new_browser(
        lambda watch, skip: _sweep(
            server, sid, paths, displays, themes, modes, pops, rest, log, res, watch, skip
        ),
        res.errors,
        patience,
    )
    return res


def _sweep(server, sid, paths, displays, themes, modes, pops, rest, log, res, watch, skip) -> None:
    from playwright.sync_api import sync_playwright

    from .test_editor_browser import PNG
    from .test_scan_browser import _chromium_path
    from .waits import redrawn

    turn = -1
    armed: dict = {"on": False, "ask": False, "places": False, "bare": False}
    exe = _chromium_path()
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=exe, args=["--no-sandbox"])
        for d in displays:
            ctx = browser.new_context(**d.context(), reduced_motion="reduce", service_workers="block")
            ctx.add_cookies([{"name": "mtg_session", "value": sid, "url": server.base}])
            ctx.add_init_script(SITES)
            ctx.route(
                re.compile(r"https://cards\.scryfall\.io/.*"),
                lambda route: (
                    route.fulfill(status=404)
                    if armed["bare"]
                    else route.fulfill(status=200, content_type="image/png", body=PNG)
                ),
            )
            ctx.route(re.compile(r"/decks/[^/]+/check(\?|$)"), lambda route: route.abort())

            def leave(route):
                moves = route.request.is_navigation_request()
                if armed["places"] and "/decks/api/packages?" in route.request.url:
                    route.fulfill(status=200, json=PL.PACKAGES)
                elif armed["on"] and armed["ask"] and not moves and preview(route.request):
                    route.fallback()
                elif armed["on"] and armed["ask"] and not moves and route.request.method != "GET":
                    cut = armed["places"] and '"remove"' in (route.request.post_data or "")
                    route.fulfill(status=200, json=PL.REMOVAL if cut else QUESTION)
                elif armed["on"] and (moves or route.request.method != "GET"):
                    route.fulfill(status=204)
                elif not route.request.url.startswith((server.base, "https://cards.scryfall.io/", "data:")):
                    route.abort()
                else:
                    route.fallback()

            ctx.route("**/*", leave)
            seen: list[str] = []
            bars: list[str] = []
            dead: list[str] = []
            boxes: list[str] = []
            asks = [f"{path}{ASK}" for path in paths if pops and not rest and path in ASKS]
            for path in [*paths, *asks]:
                turn += 1
                if turn < skip:
                    continue
                watch.page(turn, f"{path} {d.key}", res.findings, res.errors, res.popups, res.excused)
                armed["places"] = path.endswith(PLACED)
                armed["bare"] = path.startswith(M.BROKEN)
                places = PL.PLACES[path.removesuffix(PLACED)] if armed["places"] else None
                armed["ask"] = path.endswith(ASK) or armed["places"]
                first = ASKS[path.removesuffix(ASK)] if path.endswith(ASK) else None
                known: set[tuple] = set()
                count = [0, 0]
                rounds: list[tuple[str | None, list[str] | None]] = [(None, None)]
                for alone, only in rounds:
                    armed["on"] = False
                    for old in ctx.pages:
                        old.close()
                    page = ctx.new_page()
                    page.on("pageerror", lambda e, at=f"{path} {d.key}": res.errors.append(f"{at}: {e}"))
                    server.db.delete_prefs("user-1", prefixes=("view.",))
                    r = open_page(page, f"{server.base}{path.removeprefix(M.BROKEN)}", timeout=30_000)
                    if r is None or r.status != 200:
                        res.errors.append(f"{path} {d.key}: status {r and r.status}")
                        break
                    redrawn(page)
                    armed["on"] = True
                    if first:
                        page.evaluate(TICK)
                    page.evaluate(LIB)
                    if places:
                        steps = ", ".join(f"({at['go']})" for at in places)
                        page.evaluate(f"() => {{ window.__pp.places = [{steps}]; }}")
                    fresh = alone or armed["ask"]
                    scales = modes[:2] if first else modes
                    if alone:
                        scales = [m for m in modes if m["key"] == alone] + list(modes[:1])
                    o = options(
                        themes,
                        scales,
                        [] if fresh else seen,
                        900_000,
                        (),
                        bars,
                        [] if armed["ask"] else dead,
                        pops and not armed["bare"],
                        only,
                        first,
                        boxes,
                        rest,
                        places,
                    )
                    try:
                        got = page.evaluate("(o) => window.__pp.run(o)", o)
                    except Exception as exc:
                        if watch.hit:
                            raise
                        res.errors.append(f"{path} {d.key}: {str(exc)[:300]}")
                        break
                    if not fresh:
                        seen, bars, dead = got["seen"], got["bars"], got["dead"]
                    res.excused += [{"page": path, "display": d.key, **x} for x in got["excused"]]
                    res.sites |= set(page.evaluate("() => [...window.__sites]"))
                    for f in got["found"]:
                        key = (f["theme"], f["mode"], f["kind"], f["el"], f["msg"], f["at"])
                        if key in known:
                            continue
                        known.add(key)
                        count[1] += 1
                        res.findings.append(
                            M.Finding(
                                path,
                                d.key,
                                f["theme"],
                                1 if f["mode"] == "100%" else 2,
                                f["kind"],
                                f["el"],
                                f"{f['msg']} [{f['mode']}: {f['at']}]",
                            )
                        )
                    for row in got["popups"]:
                        count[0] += 1
                        res.popups.append({"page": path, "display": d.key, **row})
                        res.fixed |= set(row["fixed"])
                    boxes = got["boxes"]
                    res.ids |= set(boxes)
                    res.drawn |= set(got["dialogs"])
                    res.errors += [f"{path} {d.key}: {s}" for s in got["stuck"]]
                    for _, at, key in got["lost"]:
                        if alone:
                            count[1] += 1
                            msg = f"opens at 100% text and can't be opened at 200% [{key}]"
                            res.findings.append(M.Finding(path, d.key, themes[0], 2, "gone-200", at, msg))
                        elif key not in [row[0] for row in rounds]:
                            rounds.append((key, [row[0] for row in got["lost"] if row[2] == key]))
                if log:
                    log(f"{d.key} {path}: {count[0]} pop-ups, {count[1]} findings")
            ctx.close()
        browser.close()


def _save(out: Path, res: PopSweep) -> None:
    reached = {
        "sites": sorted(res.sites),
        "fixed": sorted(res.fixed),
        "ids": sorted(res.ids),
        "drawn": sorted(res.drawn),
    }
    (out / "findings.json").write_text(json.dumps([f.__dict__ for f in res.findings], indent=1))
    (out / "excused.json").write_text(json.dumps(res.excused, indent=1))
    (out / "popups.json").write_text(json.dumps(res.popups, indent=1))
    (out / "reached.json").write_text(json.dumps(reached, indent=1))
    (out / "errors.txt").write_text("\n".join(res.errors))


def main(argv: list[str] | None = None) -> int:
    import argparse
    import tempfile
    import time

    ap = argparse.ArgumentParser()
    ap.add_argument("out", type=Path)
    ap.add_argument("--pages", default="")
    ap.add_argument("--displays", default="")
    ap.add_argument("--part", default="", help="only one part of the pages, such as 0/3")
    ap.add_argument("--no-pops", action="store_true")
    ap.add_argument("--open-only", action="store_true")
    ap.add_argument("--boxes-only", action="store_true")
    a = ap.parse_args(argv)
    from . import conftest  # noqa: F401
    from . import test_overflow_sweep_browser as OS

    a.out.mkdir(parents=True, exist_ok=True)
    tmp = Path(tempfile.mkdtemp(prefix="uipopups"))
    fx = OS.server
    gen = (fx._get_wrapped_function() if hasattr(fx, "_get_wrapped_function") else fx.__wrapped__)(tmp)
    s = next(gen)
    look = pictured(s)
    look.__enter__()
    try:
        sid, pending = OS._seed(s)
        furnish(s)
        s.app.state.gateway.decks.archidekt_budget.per_window = 100_000
        paths = [p.replace("PENDING", pending) for p in a.pages.split(",")] if a.pages else paths_of(pending)
        if a.part:
            paths = part_of(paths, *(int(n) for n in a.part.split("/")))
        disp = [d for d in M.POP_DISPLAYS if not a.displays or d.key in a.displays.split(",")]
        t0 = time.time()
        res = PopSweep()

        def saved(line: str) -> None:
            _save(a.out, res)
            print(f"{time.time() - t0:.0f}s {line}", flush=True)

        sweep(
            s,
            sid,
            paths,
            displays=disp,
            **({"themes": ("light",), "modes": MODES[:1]} if a.open_only else {}),
            pops=not a.no_pops,
            rest=a.boxes_only,
            log=saved,
            into=res,
        )
        _save(a.out, res)
        print(
            f"{len(res.popups)} pop-ups, {len(res.findings)} findings, {len(res.errors)} errors, {time.time() - t0:.0f}s"
        )
    finally:
        look.__exit__(None, None, None)
        try:
            next(gen)
        except StopIteration:
            pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
