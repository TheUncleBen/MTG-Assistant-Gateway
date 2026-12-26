from __future__ import annotations

import ast
import re
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

from .comment_scan import REGEX_BEFORE, REGEX_WORDS
from .pattern_reading import Found

SCRIPT = re.compile(r"<script([^>]*)>(.*?)</script>", re.S | re.I)
NOT_A_SCRIPT = re.compile(r"\ssrc=|type=['\"]?[\w/+-]*json", re.I)
HEADS = {"if", "while", "for", "with"}
VENDOR = "vendor"


@dataclass(frozen=True)
class Script:
    file: str
    line: int
    source: str
    flags: str


def _template(js: str, start: int) -> tuple[int, list[tuple[int, int]]]:
    i, holes = start + 1, []
    while i < len(js) and js[i] != "`":
        if js[i] == "\\":
            i += 2
        elif js.startswith("${", i):
            first, depth, i = i + 2, 1, i + 2
            while i < len(js) and depth:
                if js[i] == "`":
                    i = _template(js, i)[0]
                    continue
                if js[i] in "'\"":
                    i = _string(js, i)
                    continue
                depth += {"{": 1, "}": -1}.get(js[i], 0)
                i += 1
            holes.append((first, i - 1))
        else:
            i += 1
    return i + 1, holes


def _string(js: str, start: int) -> int:
    i = start + 1
    while i < len(js) and js[i] != js[start] and js[i] != "\n":
        i += 2 if js[i] == "\\" else 1
    return i + 1


def literals(js: str) -> Iterator[tuple[int, str, str]]:
    i, n = 0, len(js)
    prev, word = "", ""
    opened: list[str] = []
    while i < n:
        c = js[i]
        if c == "`":
            end, holes = _template(js, i)
            for first, last in holes:
                line = js.count("\n", 0, first)
                yield from ((line + at, source, flags) for at, source, flags in literals(js[first:last]))
            i, prev, word = end, c, ""
        elif c in "'\"":
            i, prev, word = _string(js, i), c, ""
        elif js.startswith("//", i):
            i = js.find("\n", i) % (n + 1)
        elif js.startswith("/*", i):
            i = js.find("*/", i + 2) % (n + 1) + 2
        elif c == "/" and (prev in REGEX_BEFORE or word in REGEX_WORDS):
            j, inside = i + 1, False
            while j < n and js[j] != "\n" and (inside or js[j] != "/"):
                inside = js[j] == "[" or (inside and js[j] != "]")
                j += 2 if js[j] == "\\" else 1
            flags = re.match(r"[a-z]*", js[j + 1 :])
            assert flags is not None
            yield js.count("\n", 0, i) + 1, js[i + 1 : j], flags.group(0)
            i, prev, word = j + 1 + len(flags.group(0)), "x", ""
        elif found := re.compile(r"[A-Za-z0-9_$]+").match(js, i):
            prev, word = "x", found.group(0)
            i = found.end()
        else:
            if c == "(":
                opened.append(word)
            head = opened.pop() if c == ")" and opened else ""
            if not c.isspace():
                prev, word = ("" if head in HEADS else c), ""
            i += 1


def _blocks(html: str) -> Iterator[tuple[int, str]]:
    for m in SCRIPT.finditer(html):
        if not NOT_A_SCRIPT.search(m.group(1)):
            yield html.count("\n", 0, m.start(2)), m.group(2)


def _python_scripts(source: str) -> Iterator[tuple[int, str]]:
    tree = ast.parse(source)
    inner = {id(v) for n in ast.walk(tree) if isinstance(n, ast.JoinedStr) for v in n.values}
    for node in ast.walk(tree):
        if isinstance(node, ast.JoinedStr):
            text = "".join(str(v.value) if isinstance(v, ast.Constant) else "x" for v in node.values)
        elif isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in inner:
            text = node.value
        else:
            continue
        if "<script" in text.lower():
            for _, js in _blocks(text):
                yield node.lineno - 1, js
        elif re.search(r"\bfunction\b|=>|addEventListener\(", text):
            yield node.lineno - 1, text


def scripts_in(path: str, text: str) -> list[Script]:
    if path.endswith(".js"):
        parts: Iterator[tuple[int, str]] = iter([(0, text)])
    elif path.endswith(".html"):
        parts = _blocks(text)
    else:
        parts = _python_scripts(text)
    return [Script(path, base + line, rx, flags) for base, js in parts for line, rx, flags in literals(js)]


def files_under(root: Path) -> list[Path]:
    return sorted(p for p in root.rglob("*") if p.suffix in (".js", ".html", ".py") and VENDOR not in p.parts)


def scripts_under(root: Path) -> list[Script]:
    return [
        one
        for path in files_under(root)
        for one in scripts_in(path.relative_to(root).as_posix(), path.read_text("utf-8"))
    ]


def built_patterns(root: Path) -> list[tuple[str, int]]:
    return [
        (path.relative_to(root).as_posix(), len(built))
        for path in files_under(root)
        if (built := re.findall(r"\bRegExp\(", path.read_text("utf-8")))
    ]


def as_python(one: Script) -> Found:
    source = re.sub(r"\(\?<(?=[A-Za-z])", "(?P<", one.source)
    source = re.sub(r"\\p\{\w+\}", "a", source).replace("[^]", r"[\s\S]")
    flags = (re.I if "i" in one.flags else 0) | (re.M if "m" in one.flags else 0)
    return Found(one.file, one.line, "search", source, int(flags))
