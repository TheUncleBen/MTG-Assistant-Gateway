from __future__ import annotations

import re
from pathlib import Path

SRC = Path(__file__).resolve().parents[1] / "src" / "mtg_gateway"
SUFFIXES = {".py", ".css", ".js", ".html"}

KEEP_PX = {
    ("report_view.py", "min-width:calc(24rem - 84px);max-width:none;font-size:11px"),
    ("theme.py", "html{font-size:14px"),
    ("report_view.py", "html{font-size:14px"),
    ("theme.py", "font-size:min(.72rem, 12px)"),
    ("deckpage.py", "font-size:26px"),
    ("scan.css", "font-size:min(1rem,20px)"),
    ("scan.css", "font-size:min(.9rem,18px)"),
}


def _sources() -> list[Path]:
    return sorted(p for p in SRC.rglob("*") if p.suffix in SUFFIXES and "node_modules" not in p.parts)


def _rules(text: str) -> str:
    text = re.sub(r"/\*.*?\*/", "", text, flags=re.S)
    return "\n".join(ln for ln in text.splitlines() if not ln.lstrip().startswith(("#", "//")))


def test_no_stylesheet_hyphenates() -> None:
    bad = []
    for p in _sources():
        for line in _rules(p.read_text(encoding="utf-8")).splitlines():
            if re.search(r"hyphens\s*:\s*auto", line):
                bad.append(f"{p.name}: {line.strip()[:100]}")
    assert bad == [], "\n".join(bad)


BREAK_ALL_OK = (
    ("forum_page.py", ".post-preview a{"),
    ("scan.css", ".scan .ocr{"),
    ("theme.py", ".addrline code{"),
)


def test_no_stylesheet_breaks_every_word() -> None:
    bad = []
    for p in _sources():
        for line in _rules(p.read_text(encoding="utf-8")).splitlines():
            if re.search(r"word-break\s*:\s*break-all", line) and not any(
                p.name == name and sel in line for name, sel in BREAK_ALL_OK
            ):
                bad.append(f"{p.name}: {line.strip()[:100]}")
    assert bad == [], "\n".join(bad)


def test_every_font_size_grows_with_the_text() -> None:
    found = []
    for p in _sources():
        for i, line in enumerate(p.read_text(encoding="utf-8").splitlines(), 1):
            for m in re.finditer(r"font-size\s*:\s*([^;}\"']*\d(?:\.\d+)?px[^;}\"']*)", line):
                start = max(0, m.start() - 90)
                context = line[start : m.end()]
                if any(p.name == name and text in context for name, text in KEEP_PX):
                    continue
                found.append(f"{p.name}:{i}: font-size:{m.group(1)}")
    assert found == [], "\n".join(found)
