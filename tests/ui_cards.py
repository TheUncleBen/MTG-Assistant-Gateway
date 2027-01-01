# ruff: noqa: E501
from __future__ import annotations

import io
import json
import re
from dataclasses import dataclass, field
from pathlib import Path

from . import ui_matrix as M
from .waits import resize

PIC_SLOTS = """() => [...document.querySelectorAll('img, .pic, .thumb, .cover, .art, [class*=picture]')]
  .filter(e => { const r = e.getBoundingClientRect(), cs = getComputedStyle(e);
    return r.width >= 24 && r.height >= 24 && cs.visibility !== 'hidden' && cs.display !== 'none'
      && !e.closest('[hidden],[aria-hidden=true]') && !e.parentElement.closest('img, .pic, .thumb, .cover, .art'); })
  .map(e => { const r = e.getBoundingClientRect();
    let bg = null;
    for (let a = e.parentElement; a; a = a.parentElement) {
      const c = getComputedStyle(a).backgroundColor;
      if (c && c !== 'rgba(0, 0, 0, 0)' && c !== 'transparent') { bg = c; break; }
    }
    return {x: r.left, y: r.top, w: r.width, h: r.height, bg,
      el: e.tagName.toLowerCase() + (e.className && typeof e.className === 'string' ? '.' + e.className.split(' ')[0] : '')}; })"""


def _flat(png: bytes) -> tuple[int, int, int] | None:
    from PIL import Image

    im = Image.open(io.BytesIO(png)).convert("RGB")
    lo, hi = zip(*im.getextrema(), strict=True)
    if all(h - lo_ <= 2 for lo_, h in zip(lo, hi, strict=True)):
        return im.getpixel((0, 0))
    return None


def _rgb(css: str | None) -> tuple[int, int, int] | None:
    if not css:
        return None
    n = [float(x) for x in re.findall(r"[\d.]+", css)]
    return (round(n[0]), round(n[1]), round(n[2])) if len(n) >= 3 else None


PAGE_ONLY = {"no-h1", "h1-look", "topbar-rows", "topbar-more", "android-in-app", "purpose-long", "off-centre"}


@dataclass
class CardFinding:
    card: str
    display: str
    theme: str
    text: float
    kind: str
    el: str
    msg: str

    def line(self) -> str:
        return (
            f"{self.card} {self.display} {self.theme} {M.pct(self.text)}%: {self.kind}: {self.el} {self.msg}"
        )


@dataclass
class CardSweep:
    findings: list[CardFinding] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    shots: dict[tuple, str] = field(default_factory=dict)
    excused: list[dict] = field(default_factory=list)
    panels: set[str] = field(default_factory=set)


PANEL = re.compile(r"<div class=\"[^\"]*\bhidden\b[^\"]*\" id=\"([\w-]+)\" role=\"(?:dialog|region|group)\"")


def panels() -> set[str]:
    from mtg_gateway import theme

    found = set()
    for f in sorted((Path(theme.__file__).parent / "static" / "cards").glob("*.html")):
        found |= {f"{f.stem}#{i}" for i in PANEL.findall(f.read_text(encoding="utf-8"))}
    return found


def _ends_and_text(page, cf, key: str, name: str | None, d, theme: str, kinds, res: CardSweep) -> None:
    from . import ui_popups as U

    resize(page, {"width": d.width + 16, "height": d.height})
    cf.evaluate(U.LIB)
    for mode in U.MODES:
        if mode["name"]:
            cf.evaluate("([m, f]) => window.__pp.setScale(m, f)", [mode["name"], mode["factor"]])
            _follow(page)
        got = cf.evaluate(
            "(o) => window.__pp.card(o)",
            {
                **mode,
                "shorts": U.shorts(),
                "ids": [p.split("#")[1] for p in sorted(panels())],
            },
        )
        res.panels |= {f"{name or 'proposal-card'}#{i}" for i in got["panels"]}
        res.excused += [
            {"page": key, "display": d.key, "theme": theme, "mode": mode["key"], **x} for x in got["excused"]
        ]
        for f in got["found"]:
            if kinds is None or f["kind"] in kinds:
                res.findings.append(
                    CardFinding(
                        key, d.key, theme, mode["factor"], f["kind"], f["el"], f"{f['msg']} [{mode['key']}]"
                    )
                )


LONG_TITLE = "1× Aesi, Tyrant of Gyre Strait and the Great Distortion of a Thousand Faces"


def _account(mode: str, **more) -> dict:
    from mtg_gateway import __version__, modes

    return {
        "name": "Alexandra Montgomery",
        "gateway_version": __version__,
        "writes_enabled": True,
        "account_page": "https://mtg.test/account",
        "approval_mode": mode,
        "approval_mode_label": modes.MODE_LABELS[mode],
        "approval_mode_note": modes.assistant_note(mode),
        **more,
    }


def cases() -> list[tuple]:
    from mtg_gateway.approve import APPROVAL_META_KEY, APPROVAL_SET_META_KEY

    from . import test_card_browser as pb
    from . import test_cards_browser as cb
    from .test_cards_audit_browser import DECK_RESULT
    from .test_cards_pickers_browser import RESULT as PRINT_RESULT
    from .test_track_a_cards_browser import PROPOSAL, SET_LINES, WAITING, WAITING_META

    def open_row(card):
        card.locator(".row.cardrow").first.click()
        card.locator("#dtext", has_text="Add").wait_for()

    def long_name(card):
        open_row(card)
        card.locator("#dname").evaluate("(e, n) => { e.textContent = n; }", LONG_TITLE)

    def pick(card):
        card.locator(".tile").first.click()
        card.locator("#detail:not(.hidden)").wait_for(timeout=5_000)

    def row(card):
        card.locator(".picbtn").first.click()
        card.locator("#detail:not(.hidden)").wait_for(timeout=5_000)

    def ask(card):
        card.locator("#apply-all:not(:disabled)").click()
        card.locator("#confirm:not(.hidden)").wait_for(timeout=5_000)
        card.locator("#go:not(:disabled)").wait_for(timeout=5_000)

    def ask_all(card):
        card.locator("#also:not(.hidden)").wait_for(timeout=5_000)
        card.locator("#apply-all:not([disabled])").click()
        card.locator("#also-list:not(.hidden)").wait_for(timeout=5_000)

    return [
        ("printings", "printings-card", PRINT_RESULT, ".tile", {"printings": cb.PRINTINGS}, None),
        ("printings-chosen", "printings-card", PRINT_RESULT, ".tile", {"printings": cb.PRINTINGS}, pick),
        (
            "picker",
            "picker-card",
            {"structuredContent": {"ok": True}, "_meta": {"mtg/card": {"rows": cb.ROWS}}},
            ".row",
            {},
            None,
        ),
        (
            "picker-detail",
            "picker-card",
            {"structuredContent": {"ok": True}, "_meta": {"mtg/card": {"rows": cb.ROWS}}},
            ".row",
            {},
            row,
        ),
        ("deck", "deck-card", DECK_RESULT, ".row.cardrow", {"deck": cb.DECK}, None),
        ("deck-detail", "deck-card", DECK_RESULT, ".row.cardrow", {"deck": cb.DECK}, open_row),
        ("deck-detail-long", "deck-card", DECK_RESULT, ".row.cardrow", {"deck": cb.DECK}, long_name),
        (
            "account",
            "account-card",
            {"structuredContent": _account("manual", linked=False)},
            "#open",
            {},
            None,
        ),
        (
            "account-ready",
            "account-card",
            {"structuredContent": _account("semi", linked=True, archidekt_username="longest_player_name_1")},
            "#open",
            {},
            None,
        ),
        ("compare", "compare-card", {"structuredContent": cb.COMPARE}, "#list .row", {}, None),
        ("stats", "stats-card", {"structuredContent": cb.STATS}, "#curve .col", {}, None),
        ("decklist", "deck-list-card", {"structuredContent": cb.MY_DECKS}, "#list .row.deck", {}, None),
        ("search", "deck-list-card", {"structuredContent": cb.SEARCH}, "#list .row.deck", {}, None),
        ("scan", "scan-card", {"structuredContent": cb.SCAN}, "#list .row", {}, None),
        (
            "waiting",
            "waiting-card",
            {"structuredContent": WAITING, "_meta": WAITING_META},
            "#apply-all:not(:disabled)",
            {},
            None,
        ),
        (
            "proposal",
            None,
            {"structuredContent": pb.PROPOSAL, "_meta": {APPROVAL_META_KEY: "code-123"}},
            "#title",
            {},
            None,
        ),
        (
            "waiting-confirm",
            "waiting-card",
            {"structuredContent": WAITING, "_meta": WAITING_META},
            "#apply-all:not(:disabled)",
            {},
            ask,
        ),
        (
            "proposal-also",
            None,
            {
                "structuredContent": PROPOSAL,
                "_meta": {
                    APPROVAL_META_KEY: "code-2",
                    APPROVAL_SET_META_KEY: {"ids": ["p1", "p2"], "code": "set-code", "lines": SET_LINES},
                },
            },
            "#title",
            {},
            ask_all,
        ),
    ]


CARDS = [
    "printings",
    "printings-chosen",
    "picker",
    "picker-detail",
    "deck",
    "deck-detail",
    "deck-detail-long",
    "account",
    "account-ready",
    "compare",
    "stats",
    "decklist",
    "search",
    "scan",
    "waiting",
    "proposal",
    "waiting-confirm",
    "proposal-also",
]


def _open(page, key: str, name: str | None, result: dict, routes: dict, width: int, theme: str):
    from . import test_card_browser as pb
    from . import test_cards_browser as cb

    if name is None:
        page.set_content("")
        host = (
            pb.HOST.replace("width:600px", f"width:{width}px")
            .replace('theme: "dark"', f'theme: "{theme}"')
            .replace('styles: {variables: {"--color-text-primary": "rgb(1, 2, 3)"}},', "")
            .replace(
                "<body>",
                f'<body style="margin:0;background:{"#262624" if theme == "dark" else "#ffffff"}">',
                1,
            )
        )
        old = pb.HOST
        pb.HOST = host
        try:
            return pb._open(page, result, arm_ms=0)
        finally:
            pb.HOST = old
    cb._route(page, **routes)
    return cb._open(page, name, result, width=width, theme=theme)


def _follow(page) -> None:
    from .waits import poll

    def same() -> bool:
        return page.evaluate(
            "() => { const f = document.getElementById('f'); const d = f.contentDocument;"
            " if (!d) return true;"
            " return Math.abs(f.getBoundingClientRect().height - d.documentElement.scrollHeight) <= 4; }"
        )

    try:
        poll(page, same, timeout=5_000)
    except Exception:
        pass


def sweep(
    *,
    cards: list[str] | None = None,
    displays: list[M.Display] = M.DISPLAYS,
    themes: tuple[str, ...] = M.THEMES,
    texts: tuple[float, ...] = M.TEXT,
    kinds: set[str] | None = None,
    shots_dir: Path | None = None,
    ends: bool = True,
) -> CardSweep:
    from playwright.sync_api import sync_playwright

    from .test_consent_browser import _launch
    from .test_scan_browser import _chromium_path
    from .waits import frame, settled

    res = CardSweep()
    exe = _chromium_path()
    with sync_playwright() as p:
        browser = _launch(p, None if exe == "missing" else exe)
        try:
            for d in displays:
                kw = d.context()
                kw["viewport"] = {"width": d.width + 16, "height": d.height}
                ctx = browser.new_context(**kw)
                for key, name, result, ready, routes, then in cases():
                    if cards and key not in cards:
                        continue
                    for theme in themes:
                        for text in texts:
                            page = ctx.new_page()
                            where = f"{key} {d.key} {theme} {M.pct(text)}%"
                            try:
                                card = _open(page, key, name, result, routes, d.width, theme)
                                card.locator(ready).first.wait_for(timeout=15_000)
                                cf = page.frames[1]
                                settled(cf)
                                if then:
                                    then(card)
                                    settled(cf)
                                cf.evaluate(M.GROW_MARK)
                                if text != 1:
                                    cf.evaluate(M.TEXT_SCALE, text)
                                frame(cf)
                                settled(cf)
                                _follow(page)
                                page.evaluate(
                                    "async () => { const h = document.documentElement.scrollHeight;"
                                    " for (let y = 0; y < h; y += innerHeight / 2) { scrollTo(0, y);"
                                    " await new Promise(r => requestAnimationFrame(r)); } scrollTo(0, 0); }"
                                )
                                cf.evaluate(
                                    "() => Promise.race([Promise.all([...document.images].filter(i => !i.complete)"
                                    ".map(i => new Promise(r => { i.addEventListener('load', r); i.addEventListener('error', r); }))),"
                                    " new Promise(r => setTimeout(r, 3000))])"
                                )
                                for f in page.frames:
                                    frame(f)
                                for f in cf.evaluate(
                                    M.CHECKS, {"touch": d.touch, "text": text, "app": False, "card": True}
                                ):
                                    if f["kind"] in PAGE_ONLY:
                                        continue
                                    if kinds is None or f["kind"] in kinds:
                                        res.findings.append(
                                            CardFinding(key, d.key, theme, text, f["kind"], f["el"], f["msg"])
                                        )
                                fr = page.locator("#f")
                                pic = fr.screenshot()
                                if (kinds is None or "flat-picture" in kinds) and _flat(pic) is not None:
                                    res.findings.append(
                                        CardFinding(
                                            key,
                                            d.key,
                                            theme,
                                            text,
                                            "flat-picture",
                                            "#f",
                                            "the card's picture is one flat colour",
                                        )
                                    )
                                if kinds is None or "blank-picture" in kinds:
                                    box = fr.bounding_box()
                                    for s in cf.evaluate(PIC_SLOTS):
                                        if s["w"] < 24 or s["h"] < 24:
                                            continue
                                        clip = {
                                            "x": box["x"] + s["x"] + 2,
                                            "y": box["y"] + s["y"] + 2,
                                            "width": s["w"] - 4,
                                            "height": s["h"] - 4,
                                        }
                                        one = _flat(page.screenshot(clip=clip, full_page=True))
                                        bg = _rgb(s["bg"])
                                        if (
                                            one is not None
                                            and bg is not None
                                            and all(abs(a - b) <= 6 for a, b in zip(one, bg, strict=True))
                                        ):
                                            res.findings.append(
                                                CardFinding(
                                                    key,
                                                    d.key,
                                                    theme,
                                                    text,
                                                    "blank-picture",
                                                    s["el"],
                                                    "a picture slot drawn in its background colour: nothing to see",
                                                )
                                            )
                                            break
                                if shots_dir is not None:
                                    shot = f"card_{key}__{d.key}__{theme}__{M.pct(text)}.png"
                                    fr.screenshot(path=str(shots_dir / shot))
                                    res.shots[(key, d.key, theme, text)] = shot
                                if text == 1 and ends:
                                    _ends_and_text(page, cf, key, name, d, theme, kinds, res)
                            except Exception as exc:
                                res.errors.append(f"{where}: {type(exc).__name__}: {str(exc)[:200]}")
                            finally:
                                page.close()
                ctx.close()
        finally:
            browser.close()
    return res


def main(argv: list[str] | None = None) -> int:
    import argparse

    ap = argparse.ArgumentParser()
    ap.add_argument("out", type=Path)
    ap.add_argument("--cards", default="")
    ap.add_argument("--displays", default="")
    ap.add_argument("--themes", default="light,dark")
    ap.add_argument("--text", default="1,2")
    ap.add_argument("--kinds", default="")
    ap.add_argument("--no-shots", action="store_true")
    a = ap.parse_args(argv)
    from . import conftest  # noqa: F401

    shots = None if a.no_shots else a.out / "shots"
    if shots:
        shots.mkdir(parents=True, exist_ok=True)
    res = sweep(
        cards=a.cards.split(",") if a.cards else None,
        displays=[d for d in M.DISPLAYS if not a.displays or d.key in a.displays.split(",")],
        themes=tuple(a.themes.split(",")),
        texts=tuple(float(t) if "." in t else int(t) for t in a.text.split(",")),
        kinds=set(a.kinds.split(",")) if a.kinds else None,
        shots_dir=shots,
    )
    a.out.mkdir(parents=True, exist_ok=True)
    (a.out / "findings.json").write_text(json.dumps([f.__dict__ for f in res.findings], indent=1))
    (a.out / "excused.json").write_text(json.dumps(res.excused, indent=1))
    (a.out / "errors.txt").write_text("\n".join(res.errors))
    kinds: dict[str, int] = {}
    for f in res.findings:
        kinds[f.kind] = kinds.get(f.kind, 0) + 1
    print(f"{len(res.findings)} findings, {len(res.errors)} errors: {kinds}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
