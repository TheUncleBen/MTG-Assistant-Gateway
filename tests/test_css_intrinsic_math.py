from __future__ import annotations

import pathlib
import re

ROOT = pathlib.Path(__file__).resolve().parent.parent / "src" / "mtg_gateway"
MATH = re.compile(r"(?<![\w-])(min|max|clamp|calc)\(")
INTRINSIC = re.compile(r"\b(min|max|fit)-content\b")


def _calls(text: str):
    for m in MATH.finditer(text):
        depth, i = 1, m.end()
        while i < len(text) and depth:
            depth += {"(": 1, ")": -1}.get(text[i], 0)
            i += 1
        yield text[m.start() : i]


def test_no_intrinsic_size_inside_a_css_math_function() -> None:
    bad = []
    for path in sorted(ROOT.rglob("*")):
        if path.suffix not in {".py", ".css", ".js", ".html"} or not path.is_file():
            continue
        for call in _calls(path.read_text(encoding="utf-8")):
            if INTRINSIC.search(call):
                bad.append(f"{path.relative_to(ROOT)}: {call}")
    assert bad == []
