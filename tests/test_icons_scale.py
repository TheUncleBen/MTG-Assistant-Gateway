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
    ".tabbar > a svg",
    ".tabbar details.more summary svg",
    "static/cards/",
    ".shutter svg",
)


def test_every_icon_size_grows_with_the_text() -> None:
    found = []
    for path in sorted([*SRC.rglob("*.py"), *SRC.rglob("*.css")]):
        rel = str(path.relative_to(SRC))
        for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            if FIXED.search(line) and not any(k in line or k in rel for k in KEPT):
                found.append(f"{rel}:{n}: {line.strip()[:100]}")
    assert not found, "icons at a fixed size:\n" + "\n".join(found)
