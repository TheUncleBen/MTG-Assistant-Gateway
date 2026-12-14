"""Issue rule IR-25 (C13 of the 0.7.48 round-2 review): icons grow with the text. At 200% text the
list chevrons, the Binder's magnifier and the bell stayed at their 100% size beside doubled words
(Apple's Dynamic Type scales symbols with the text; Material keeps icons in proportion). Every icon
size in a page's stylesheet is ``max(Npx, N/14 em)``: the pixel size at 100%, growing with the words
past it. Kept fixed, on purpose: the brand mark, the phone tab bar's icons (a navigation bar keeps
its icon size on both platforms), the in-chat cards (the host sizes their text) and the scanner's
shutter (a fixed round control)."""

from __future__ import annotations

import re
from pathlib import Path

SRC = Path(__file__).resolve().parents[1] / "src" / "mtg_gateway"
FIXED = re.compile(r"svg(\.i)?[^{}]*\{[^}]*width:[0-9.]+px;height:[0-9.]+px")
KEPT = (
    ".brand .mark svg",
    "static/cards/",
    ".shutter svg",
)
# the phone tab bar's icons only: the rail of a tablet, an open Fold and a computer at large text is
# a side navigation, whose icons grow with its labels (loop pass 1, P4.1: the exemption covered the
# rail's rule too)
TABBAR = (".tabbar > a svg", ".tabbar details.more summary svg")


def _phone_tabbar_lines() -> set[int]:
    lines = (SRC / "theme.py").read_text(encoding="utf-8").splitlines()
    start = next(i for i, x in enumerate(lines, 1) if x.startswith("_MOBILE_RULES = "))
    end = next(i for i, x in enumerate(lines, 1) if i > start and x.startswith('"""'))
    return set(range(start, end + 1))


def test_every_icon_size_grows_with_the_text() -> None:
    found = []
    phone = _phone_tabbar_lines()
    for path in sorted([*SRC.rglob("*.py"), *SRC.rglob("*.css")]):
        rel = str(path.relative_to(SRC))
        for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            if not FIXED.search(line) or any(k in line or k in rel for k in KEPT):
                continue
            if rel == "theme.py" and n in phone and any(k in line for k in TABBAR):
                continue
            found.append(f"{rel}:{n}: {line.strip()[:100]}")
    assert not found, "icons at a fixed size:\n" + "\n".join(found)
