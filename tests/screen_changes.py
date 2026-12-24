from __future__ import annotations

import ast
import re
from collections.abc import Iterator

SETS_SIZE = re.compile(r"fontSize\s*=(?!=)|setProperty\(\s*'font-size'")
CSS_SIZE = re.compile(r"font-size\s*:")
OWN_WAIT = "await tick()"
WAITS = "sized"
CHANGERS = {"evaluate", "evaluate_handle", "add_style_tag", "set_viewport_size"}


def _open(node: ast.AST) -> Iterator[ast.AST]:
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == WAITS:
        return
    yield node
    for child in ast.iter_child_nodes(node):
        yield from _open(child)


def _names(node: ast.AST) -> set[str]:
    return {n.id for n in _open(node) if isinstance(n, ast.Name)} | {
        n.attr for n in _open(node) if isinstance(n, ast.Attribute)
    }


def _says(node: ast.AST, rule: re.Pattern[str]) -> bool:
    texts = [n.value for n in _open(node) if isinstance(n, ast.Constant) and isinstance(n.value, str)]
    return any(rule.search(t) and OWN_WAIT not in t for t in texts)


def size_names(trees: list[ast.Module]) -> set[str]:
    held: set[str] = set()
    while True:
        before = len(held)
        for tree in trees:
            for node in ast.walk(tree):
                if isinstance(node, ast.Assign):
                    targets, value = node.targets, node.value
                elif isinstance(node, ast.For):
                    targets, value = [node.target], node.iter
                else:
                    continue
                if _says(value, SETS_SIZE) or _names(value) & held:
                    for target in targets:
                        held |= {n.id for n in ast.walk(target) if isinstance(n, ast.Name) and n.id.isupper()}
        if len(held) == before:
            return held


def _local(tree: ast.AST, held: set[str]) -> set[str]:
    out = set(held)
    while True:
        before = len(out)
        for node in ast.walk(tree):
            if isinstance(node, ast.Assign):
                pairs = [(t, node.value) for t in node.targets]
            elif isinstance(node, ast.For):
                pairs = [(node.target, node.iter)]
            else:
                continue
            for target, value in pairs:
                if _says(value, SETS_SIZE) or _names(value) & out:
                    out |= {n.id for n in ast.walk(target) if isinstance(n, ast.Name)}
        if len(out) == before:
            return out


def raw_changes(source: str, held: set[str]) -> Iterator[ast.Call]:
    tree = ast.parse(source)
    functions = [n for n in ast.walk(tree) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]
    inner = {id(n) for f in functions for n in ast.walk(f) if n is not f and n in functions}
    for part in [f for f in functions if id(f) not in inner]:
        names = _local(part, held)
        for node in ast.walk(part):
            if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)):
                continue
            how = node.func.attr
            if how not in CHANGERS:
                continue
            given = [*node.args[:1], *(k.value for k in node.keywords)]
            if how == "set_viewport_size":
                yield node
            elif how == "add_style_tag":
                if any(_says(a, CSS_SIZE) or _names(a) & names for a in given):
                    yield node
            elif any(_says(a, SETS_SIZE) or _names(a) & names for a in given):
                yield node
