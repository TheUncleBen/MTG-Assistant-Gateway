from __future__ import annotations

import ast
import re
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

from .comment_scan import REGEX_BEFORE, REGEX_WORDS
from .pattern_reading import Found

SCRIPT = re.compile(r"<script([^>]*)>(.*?)</script>", re.S)
VENDOR = "vendor"


@dataclass(frozen=True)
class Script:
    file: str
    line: int
    source: str
    flags: str


def literals(js: str) -> Iterator[tuple[int, str, str]]:
    i, n = 0, len(js)
    prev, word = "", ""
    while i < n:
        c = js[i]
        if c in "'\"`":
            j = i + 1
            while j < n and js[j] != c and (c == "`" or js[j] != "\n"):
                j += 2 if js[j] == "\\" else 1
            i, prev, word = j + 1, c, ""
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
            if not c.isspace():
                prev, word = c, ""
            i += 1


def _blocks(html: str) -> Iterator[tuple[int, str]]:
    for m in SCRIPT.finditer(html):
        if "src=" not in m.group(1) and "json" not in m.group(1):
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
        if "<script" in text:
            for _, js in _blocks(text):
                yield node.lineno - 1, js
        elif re.search(r"\bfunction\b|=>|addEventListener\(", text) and "\n" in text:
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
        (path.relative_to(root).as_posix(), text.count("new RegExp("))
        for path in files_under(root)
        if "new RegExp(" in (text := path.read_text("utf-8"))
    ]


def as_python(one: Script) -> Found:
    source = re.sub(r"\(\?<(?=[A-Za-z])", "(?P<", one.source)
    source = re.sub(r"\\p\{\w+\}", "a", source).replace("[^]", r"[\s\S]")
    flags = (re.I if "i" in one.flags else 0) | (re.M if "m" in one.flags else 0)
    return Found(one.file, one.line, "search", source, int(flags))
