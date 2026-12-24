from __future__ import annotations

import re
from pathlib import Path
from xml.etree import ElementTree

ROOT = Path(__file__).resolve().parents[1]
APP = ROOT / "android" / "app" / "src" / "main"
CODE = APP / "kotlin" / "local" / "mtgassistantgateway" / "app"
A = "{http://schemas.android.com/apk/res/android}"


def flat(text: str) -> str:
    return re.sub(r"\s+", " ", text)


def source(name: str) -> str:
    return (CODE / name).read_text()


def _close(text: str, at: int, pair: str) -> int:
    depth = 0
    for i in range(at, len(text)):
        depth += (text[i] == pair[0]) - (text[i] == pair[1])
        if depth == 0:
            return i
    raise AssertionError("no closing " + pair[1])


def function(name: str, which: str) -> str:
    text = source(name)
    m = re.search(rf"\bfun (?:[\w.<>]+\.)?{re.escape(which)}\(", text)
    assert m, f"{name} has no function {which}"
    end = _close(text, m.end() - 1, "()")
    brace = re.compile(r"[^={]*\{").match(text, end + 1)
    if brace:
        stop = _close(text, brace.end() - 1, "{}") + 1
    else:
        nxt = re.compile(r"\n\s*\n|\n    \}|\n\}").search(text, end)
        stop = nxt.start() if nxt else len(text)
    return flat(text[m.start() : stop])


def in_order(text: str, *parts: str) -> bool:
    at = 0
    for part in parts:
        m = re.compile(part).search(text, at)
        if not m:
            return False
        at = m.end()
    return True


def manifest() -> ElementTree.Element:
    return ElementTree.parse(APP / "AndroidManifest.xml").getroot()


def resource(path: str) -> ElementTree.Element:
    return ElementTree.parse(APP / "res" / path).getroot()
