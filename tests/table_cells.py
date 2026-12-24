from __future__ import annotations

import re

_CELL = re.compile(
    r"<span class='([^']*)\bcel(?: bare)?'[^>]*><span class='cl'>([^<]*)</span><span class='cv'>"
)
_SPAN = re.compile(r"</?span\b")


def cells(html: str, cls: str = "", label: str = "") -> list[str]:
    out = []
    for m in _CELL.finditer(html):
        if (cls and cls not in m[1].split()) or (label and label != m[2]):
            continue
        depth = 1
        for tag in _SPAN.finditer(html, m.end()):
            depth += -1 if tag[0].startswith("</") else 1
            if not depth:
                out.append(html[m.end() : tag.start()])
                break
    return out
