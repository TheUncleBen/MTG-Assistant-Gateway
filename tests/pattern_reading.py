from __future__ import annotations

import ast
import contextlib
import re
import re._constants as sc
import re._parser as sre
import signal
import time
import warnings
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

CALLS = {"compile", "match", "search", "fullmatch", "sub", "subn", "split", "findall", "finditer"}
SIZES = (1_000, 4_000, 16_000)
LIMIT = 0.02
PROBE = 4_000
MOST = 20.0
QUICK_PROBE = 0.0004
END = "\x00"
CATEGORIES = {
    sc.CATEGORY_SPACE: " ",
    sc.CATEGORY_DIGIT: "1",
    sc.CATEGORY_WORD: "a",
    sc.CATEGORY_NOT_SPACE: "a",
    sc.CATEGORY_NOT_DIGIT: "a",
    sc.CATEGORY_NOT_WORD: "-",
}
REPEATS = (sc.MAX_REPEAT, sc.MIN_REPEAT, sc.POSSESSIVE_REPEAT)


@dataclass(frozen=True)
class Found:
    file: str
    line: int
    call: str
    pattern: str
    flags: int

    @property
    def key(self) -> tuple[str, str]:
        return self.file, self.pattern


def _flags(node: ast.AST | None) -> int:
    if isinstance(node, ast.BinOp):
        return _flags(node.left) | _flags(node.right)
    if isinstance(node, ast.Attribute):
        got = getattr(re, node.attr, 0)
        return int(got) if isinstance(got, re.RegexFlag) else 0
    return 0


def _text(node: ast.AST) -> str | None:
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        left, right = _text(node.left), _text(node.right)
        return left + right if left is not None and right is not None else None
    return None


def patterns_in(source: str, file: str) -> Iterator[Found]:
    for node in ast.walk(ast.parse(source)):
        if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.args):
            continue
        owner = node.func.value
        if not (isinstance(owner, ast.Name) and owner.id == "re" and node.func.attr in CALLS):
            continue
        text = _text(node.args[0])
        if text is None:
            continue
        flags = 0
        for arg in [*node.args[1:], *(k.value for k in node.keywords if k.arg == "flags")]:
            flags |= _flags(arg)
        yield Found(file, node.lineno, node.func.attr, text, flags)


def patterns_under(root: Path) -> list[Found]:
    return [
        found
        for path in sorted(root.rglob("*.py"))
        for found in patterns_in(path.read_text(encoding="utf-8"), path.relative_to(root).as_posix())
    ]


def _letter(op: Any, value: Any, order: str) -> str | None:
    if op is sc.LITERAL:
        return chr(value)
    if op is sc.NOT_LITERAL:
        return "b" if value == ord("a") else "a"
    if op is sc.ANY:
        return "a"
    if op is not sc.IN:
        return None
    if value[0][0] is not sc.NEGATE:
        kind, first = value[0]
        if kind is sc.LITERAL:
            return chr(first)
        return chr(first[0]) if kind is sc.RANGE else CATEGORIES.get(first, "a")
    outside = re.compile(
        "[^"
        + "".join(
            re.escape(chr(v))
            if k is sc.LITERAL
            else f"{re.escape(chr(v[0]))}-{re.escape(chr(v[1]))}"
            if k is sc.RANGE
            else {sc.CATEGORY_SPACE: r"\s", sc.CATEGORY_DIGIT: r"\d", sc.CATEGORY_WORD: r"\w"}.get(v, "")
            for k, v in value[1:]
        )
        + "]"
    )
    return next((c for c in order if outside.match(c)), "~")


def sample_parts(pattern: str, flags: int = 0) -> set[tuple[str, str]]:
    return _parts(pattern, flags, " a1-[(<!~") | _parts(pattern, flags, "a1-[(<!~ ")


def _parts(pattern: str, flags: int, order: str) -> set[tuple[str, str]]:
    parts: set[tuple[str, str]] = {("", u) for u in (" ", "a", "1", "\n", "[", "(", "<", "*", "_")}

    def walk(tokens: Any, before: str) -> str:
        for op, value in tokens:
            letter = _letter(op, value, order)
            if letter is not None:
                before += letter
            elif op in REPEATS:
                low, high, inner = value
                unit = walk(inner, "")
                if high > 50 and unit:
                    parts.add((before, unit))
                    parts.add(("", before + unit))
                walk(inner, before)
                before += unit * low
            elif op is sc.SUBPATTERN:
                before = walk(value[3], before)
            elif op is sc.BRANCH:
                before = [walk(branch, before) for branch in value[1]][0]
            elif op in (sc.ASSERT, sc.ASSERT_NOT):
                walk(value[1], before)
            elif op is sc.ATOMIC_GROUP:
                before = walk(value, before)
        return before

    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        parts.add(("", walk(sre.parse(pattern, flags), "") or "a"))
    return parts


def long_sample(part: tuple[str, str], size: int) -> str:
    before, unit = part
    return before + unit * max(1, (size - len(before)) // len(unit)) + END


def _seconds(rx: re.Pattern[str], whole: bool, text: str) -> float:
    started = time.process_time()
    if whole:
        rx.match(text)
    else:
        for _ in rx.finditer(text):
            pass
    return time.process_time() - started


class _TimeUp(Exception):
    pass


@contextlib.contextmanager
def _at_most(seconds: float) -> Iterator[None]:
    def up(*_: object) -> None:
        raise _TimeUp

    before = signal.signal(signal.SIGALRM, up)
    signal.setitimer(signal.ITIMER_REAL, seconds)
    try:
        yield
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)
        signal.signal(signal.SIGALRM, before)


def misfit(found: Found, sizes: tuple[int, ...] = SIZES) -> tuple[str, str] | None:
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        rx = re.compile(found.pattern, found.flags)
    anchored = found.call in ("match", "fullmatch")
    parts = sorted(sample_parts(found.pattern, found.flags))
    part = ("", "")
    try:
        with _at_most(MOST):
            for size in sizes:
                if size > PROBE:
                    parts = [p for p in parts if _seconds(rx, anchored, long_sample(p, PROBE)) > QUICK_PROBE]
                for part in parts:
                    text = long_sample(part, size)
                    if _seconds(rx, anchored, text) > LIMIT and _seconds(rx, anchored, text) > LIMIT:
                        return part
    except _TimeUp:
        return part
    return None


def unread_calls(source: str, file: str) -> list[tuple[str, int]]:
    return [
        (file, node.lineno)
        for node in ast.walk(ast.parse(source))
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and isinstance(node.func.value, ast.Name)
        and node.func.value.id == "re"
        and node.func.attr in CALLS
        and node.args
        and _text(node.args[0]) is None
    ]


def other_names(source: str) -> list[int]:
    tree = ast.parse(source)
    called = {id(n.func) for n in ast.walk(tree) if isinstance(n, ast.Call)}
    out = []
    for node in ast.walk(tree):
        renamed = isinstance(node, ast.Import) and any(a.name == "re" and a.asname for a in node.names)
        taken = isinstance(node, ast.ImportFrom) and node.module == "re"
        held = (
            isinstance(node, ast.Attribute)
            and isinstance(node.value, ast.Name)
            and node.value.id == "re"
            and node.attr in CALLS
            and id(node) not in called
        )
        loaded = (
            isinstance(node, ast.Call)
            and bool(node.args)
            and isinstance(node.args[0], ast.Constant)
            and node.args[0].value == "re"
            and ast.unparse(node.func).endswith(("import_module", "__import__"))
        )
        if renamed or taken or held or loaded:
            out.append(node.lineno)
    return sorted(out)
