from __future__ import annotations

import importlib
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "src" / "mtg_gateway"
EXCEPTIONS = Path(__file__).resolve().parent / "shared_parts_exceptions.json"
BASELINE = Path(__file__).resolve().parent / "shared_parts_baseline.json"

SHARED = {
    "theme.py",
    "box_css.py",
    "menus.py",
    "ui.py",
    "box.js",
    "cardmenu.js",
    "menus.js",
    "layers.js",
    "topbar.js",
}

TICKS = (
    r"\.(chk|check|ck|tick|tagck|ui-checks|radios|fmts|mode-opt|tree)(?![\w-])|\[type=['\"]?(checkbox|radio)"
)
FIELD = r"(^|[\s>+~,(])(input|select|textarea)(?![\w-])|\.msel-btn(?![\w-])"
PARTS = {
    "title": r"(^|[\s>+~,(])h1(?![\w-])",
    "heading": r"(^|[\s>+~,(])h[23]\b",
    "button": r"(^|[\s>+~,(])button(?![\w-])|\.btn(?![\w-])|\.ui-cap(?![\w-])|\.kebab(?![\w-])",
    "chip": r"\.ui-chip(?![\w-])|\.chip(?![\w-])|\.pill(?![\w-])|\.ui-tag(?![\w-])|\.ui-lbl(?![\w-])",
    "panel": r"\.panel(?![\w-])|\.ui-card(?![\w-])",
    "tick": TICKS,
    "field": FIELD,
    "switch": r"\.(switch|track|ui-seg|sizeseg|segc|seg|hubseg|budget|coltabs|tabs)(?![\w-])"
    r"|\[role=['\"]?tab",
    "row": r"\.(yrow|ui-row|tr|row)(?![\w-])|(^|[\s>+~,(])li(?![\w-])",
    "box": r"\.ui-box(?![\w-])|\.mtgbox(?![\w-])|\[role=dialog\]|(^|[\s>+~,])dialog(?![\w-])",
    "menu": r"\.ctxmenu(?![\w-])|\.mtgmenu(?![\w-])|\.menu(?![\w-])|\[role=menu\]",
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

STACKED = ".stk.stk.stk > .tr:not(.group,.wgrp,.daygroup)"
RULE_RE = re.compile(r"([^{}]+)\{([^{}]*)\}")
STYLE_RE = re.compile(r"<style[^>]*>(.*?)</style>", re.S)


def _strip_at(css: str) -> str:
    return re.sub(r"@[^{;]+[{;]", "", re.sub(r"/\*.*?\*/", "", css, flags=re.S))


def _split(text: str, at: str) -> list[str]:
    out, depth, now = [], 0, ""
    for ch in text:
        depth += (ch in "([") - (ch in ")]")
        if depth == 0 and ch in at:
            out.append(now)
            now = ""
        else:
            now += ch
    return [x.strip() for x in [*out, now] if x.strip()]


def _bare(compound: str) -> str:
    before = None
    while before != compound:
        before = compound
        compound = re.sub(r":(?!is\b|where\b)[a-z-]+(\([^()]*\))?", "", compound.replace("::", ":"))
        compound = re.sub(r":(is|where)\(([^()]*)\)", r" (\2", compound)
    return compound


def _part(sel: str) -> str:
    whole = " " + _bare(sel)
    last = " " + _bare(_split(sel, " >+~\n\t")[-1])
    for part, pat in PARTS.items():
        where = whole if part in ("box", "menu") else last
        if re.search(pat, where):
            return "tick" if part == "field" and re.search(TICKS, whole) else part
    return ""


STACKED = ".stk.stk.stk"


def restyles(css: str) -> list[tuple[str, str, str]]:
    out = []
    for m in RULE_RE.finditer(_strip_at(css)):
        decls = [d.split(":", 1)[0].strip().lower() for d in m.group(2).split(";") if ":" in d]
        looks = [d for d in decls if d in LOOK]
        if not looks:
            continue
        for sel in _split(m.group(1), ","):
            if sel.startswith(("@", "from", "to", "0%", "100%")) or STACKED in sel:
                continue
            part = _part(sel)
            out += [(part, sel, p) for p in looks if part]
    return out


def _texts() -> dict[str, str]:
    return {f.name: " ".join(f.read_text().split()) for f in sorted(SRC.glob("*.py"))}


def module_css(name: str, texts: dict[str, str] | None = None) -> str:
    importlib.import_module("mtg_gateway.app")
    mod = importlib.import_module(f"mtg_gateway.{name}")
    texts = texts or _texts()
    own = texts[f"{name}.py"]
    rules = {}
    for attr in dir(mod):
        v = getattr(mod, attr)
        if isinstance(v, str) and attr.endswith(("CSS", "STYLE")):
            for m in RULE_RE.finditer(_strip_at(v)):
                sel = " ".join(m.group(1).split())
                if STACKED in sel and sel not in own:
                    continue
                if sel in own or not any(sel in t for n, t in texts.items() if n != f"{name}.py"):
                    rules[m.group(0)] = None
    return "\n".join(rules)


MARKUP = {
    "title": re.compile(r"<h1[\s>]"),
    "box": re.compile(r"(?<!\[)role=['\"]dialog|(?<!\[)aria-modal=|<dialog[\s>]"),
    "menu": re.compile(r"(?<!class='menu' )role=['\"]menu['\"]|className\s*=\s*['\"][^'\"]*\bctxmenu\b"),
}
SCRIPT_LOOK = re.compile(
    r"\.style\.(fontSize|fontWeight|borderRadius|border|background|backgroundColor|padding|boxShadow)\s*="
)


def exceptions() -> list[dict[str, str]]:
    return json.loads(EXCEPTIONS.read_text())


def _excepted(file: str, sel: str, rules: list[dict[str, str]]) -> bool:
    return any(r["file"] == file and "selector" in r and re.search(r["selector"], sel) for r in rules)


def sheets() -> dict[str, str]:
    texts = _texts()
    out = {}
    for f in sorted(SRC.glob("*.py")):
        if f.name not in SHARED and not f.name.startswith("_"):
            out[f.name] = module_css(f.stem, texts)
    for f in sorted((SRC / "static").glob("*.js")) + sorted((SRC / "scan" / "static").glob("*.js")):
        if f.name not in SHARED:
            out[_name(f)] = "\n".join(re.findall(r"`([^`]*\{[^`]*\})`", f.read_text()))
    for f in sorted(SRC.rglob("*.css")):
        out[_name(f)] = f.read_text()
    for f in sorted(SRC.rglob("*.html")):
        out[_name(f)] = "\n".join(STYLE_RE.findall(f.read_text()))
    return out


def _name(f: Path) -> str:
    return str(f.relative_to(SRC))


def found() -> list[tuple[str, str, str, str]]:
    rules = exceptions()
    return [
        (file, part, sel, prop)
        for file, css in sheets().items()
        for part, sel, prop in restyles(css)
        if not _excepted(file, sel, rules)
    ]


def census() -> dict[str, dict[str, int]]:
    out: dict[str, dict[str, int]] = {}
    for file, part, _sel, _prop in found():
        counts = out.setdefault(file, {})
        counts[f"css:{part}"] = counts.get(f"css:{part}", 0) + 1
    for f in [*sorted(SRC.glob("*.py")), *sorted(SRC.rglob("*.js"))]:
        if f.name in SHARED or f.name.startswith("_") or "vendor" in f.parts:
            continue
        text = f.read_text()
        more = {f"markup:{part}": len(pat.findall(text)) for part, pat in MARKUP.items()}
        if f.suffix == ".js":
            more["script:look"] = len(SCRIPT_LOOK.findall(text))
        fine = {r["part"] for r in exceptions() if r["file"] == _name(f) and "part" in r}
        more = {k: n for k, n in more.items() if n and k not in fine}
        if more:
            out.setdefault(_name(f), {}).update(more)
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
    ap.add_argument(
        "--list", default="", help="print every own rule of these files or kinds, comma-separated"
    )
    ap.add_argument("--init", action="store_true", help="write the baseline from scratch")
    a = ap.parse_args(argv)
    if a.list:
        for file, part, sel, prop in found():
            if {file, part} & set(a.list.split(",")):
                print(f"{file}  {part}  {sel}  {prop}")
        return 0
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
