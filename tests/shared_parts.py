from __future__ import annotations

import importlib
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "src" / "mtg_gateway"
BASELINE = Path(__file__).resolve().parent / "shared_parts_baseline.json"

SHARED = {"theme.py", "menus.py", "ui.py", "box.js", "cardmenu.js", "menus.js", "layers.js", "topbar.js"}

PARTS = {
    "title": r"(^|[\s>+~,])h1\b",
    "heading": r"(^|[\s>+~,])h[23]\b",
    "button": r"(^|[\s>+~,])button\b|\.btn\b|\.ui-cap\b|\.kebab\b",
    "chip": r"\.ui-chip\b|\.chip\b|\.pill\b|\.ui-tag\b|\.ui-lbl\b",
    "panel": r"\.panel\b|\.ui-card\b",
    "box": r"\.ui-box\b|\.mtgbox\b|\[role=dialog\]|(^|[\s>+~,])dialog\b",
    "menu": r"\.ctxmenu\b|\.mtgmenu\b|\.menu\b|\[role=menu\]",
}
LOOK = {
    "font-size",
    "font-weight",
    "font-family",
    "border-radius",
    "border",
    "border-color",
    "border-width",
    "background",
    "background-color",
    "padding",
    "padding-left",
    "padding-right",
    "padding-top",
    "padding-bottom",
    "height",
    "min-height",
    "box-shadow",
    "color",
    "text-transform",
    "letter-spacing",
    "line-height",
}

RULE_RE = re.compile(r"([^{}]+)\{([^{}]*)\}")


def _strip_at(css: str) -> str:
    return re.sub(r"@[^{]+\{", "", re.sub(r"/\*.*?\*/", "", css, flags=re.S))


def restyles(css: str) -> list[tuple[str, str, str]]:
    out = []
    for m in RULE_RE.finditer(_strip_at(css)):
        decls = [d.split(":", 1)[0].strip().lower() for d in m.group(2).split(";") if ":" in d]
        looks = [d for d in decls if d in LOOK]
        if not looks:
            continue
        for sel in m.group(1).split(","):
            sel = sel.strip()
            if not sel or sel.startswith(("@", "from", "to", "0%", "100%")):
                continue
            last = re.split(r"\s*[\s>+~]\s*", sel)[-1]
            last = re.sub(r"::?[a-z-]+(\([^)]*\))?", "", last)
            for part, pat in PARTS.items():
                where = sel if part in ("box", "menu") else last
                if re.search(pat, " " + where):
                    out += [(part, sel, p) for p in looks]
                    break
    return out


def module_css(name: str) -> str:
    mod = importlib.import_module(f"mtg_gateway.{name}")
    parts = []
    for attr in dir(mod):
        v = getattr(mod, attr)
        if attr.endswith("CSS") and isinstance(v, str):
            parts.append(v)
    return "\n".join(parts)


MARKUP = {
    "title": re.compile(r"<h1[\s>]"),
    "box": re.compile(r"role=['\"]dialog|aria-modal=|<dialog[\s>]"),
    "menu": re.compile(r"role=['\"]menu['\"]|className\s*=\s*['\"][^'\"]*\bctxmenu\b"),
}
SCRIPT_LOOK = re.compile(
    r"\.style\.(fontSize|fontWeight|borderRadius|border|background|backgroundColor|padding|boxShadow)\s*="
)


def census() -> dict[str, dict[str, int]]:
    out: dict[str, dict[str, int]] = {}
    for f in sorted(SRC.glob("*.py")):
        if f.name in SHARED or f.name.startswith("_"):
            continue
        counts: dict[str, int] = {}
        try:
            css = module_css(f.stem)
        except Exception:
            css = ""
        for part, _sel, _prop in restyles(css):
            counts[f"css:{part}"] = counts.get(f"css:{part}", 0) + 1
        text = f.read_text()
        for part, pat in MARKUP.items():
            n = len(pat.findall(text))
            if n:
                counts[f"markup:{part}"] = n
        if counts:
            out[f.name] = counts
    for f in sorted((SRC / "static").glob("*.js")) + sorted((SRC / "scan" / "static").glob("*.js")):
        if f.name in SHARED:
            continue
        text = f.read_text()
        counts = {}
        for part, pat in MARKUP.items():
            n = len(pat.findall(text))
            if n:
                counts[f"markup:{part}"] = n
        n = len(SCRIPT_LOOK.findall(text))
        if n:
            counts["script:look"] = n
        for block in re.findall(r"`([^`]*\{[^`]*\})`", text):
            for part, _sel, _prop in restyles(block):
                counts[f"css:{part}"] = counts.get(f"css:{part}", 0) + 1
        if counts:
            out[
                f"static/{f.name}"
                if f.parent.name == "static" and f.parent.parent == SRC
                else f"scan/{f.name}"
            ] = counts
    return out


def compare(now: dict[str, dict[str, int]], base: dict[str, dict[str, int]]) -> tuple[list[str], list[str]]:
    up, down = [], []
    for f in sorted(set(now) | set(base)):
        for k in sorted(set(now.get(f, {})) | set(base.get(f, {}))):
            a, b = base.get(f, {}).get(k, 0), now.get(f, {}).get(k, 0)
            if b > a:
                up.append(f"{f}: {k} {a} -> {b}")
            elif b < a:
                down.append(f"{f}: {k} {a} -> {b}")
    return up, down


def main(argv: list[str] | None = None) -> int:
    import argparse

    ap = argparse.ArgumentParser(prog="python -m tests.shared_parts")
    ap.add_argument("--lower", action="store_true", help="write lower counts into the baseline")
    ap.add_argument("--init", action="store_true", help="write the baseline from scratch")
    a = ap.parse_args(argv)
    now = census()
    if a.init:
        BASELINE.write_text(json.dumps(now, indent=1, sort_keys=True) + "\n")
        print(f"baseline written: {sum(sum(v.values()) for v in now.values())} across {len(now)} files")
        return 0
    base = json.loads(BASELINE.read_text()) if BASELINE.exists() else {}
    up, down = compare(now, base)
    totals: dict[str, int] = {}
    for counts in now.values():
        for k, n in counts.items():
            totals[k] = totals.get(k, 0) + n
    print("Own versions of shared parts, by kind:", json.dumps(totals, sort_keys=True))
    for f, counts in sorted(now.items(), key=lambda kv: -sum(kv[1].values())):
        print(f"  {sum(counts.values()):4d}  {f}  {counts}")
    for u in up:
        print("UP:", u)
    for d in down:
        print("down:", d)
    if a.lower and not up:
        merged = {f: {k: min(v, base.get(f, {}).get(k, v)) for k, v in c.items()} for f, c in now.items()}
        BASELINE.write_text(json.dumps(merged, indent=1, sort_keys=True) + "\n")
        print("baseline lowered")
    return 1 if up else 0


if __name__ == "__main__":
    raise SystemExit(main())
