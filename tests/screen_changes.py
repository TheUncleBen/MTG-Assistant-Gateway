from __future__ import annotations

import ast
import re
from collections.abc import Iterator

SETS_SIZE = re.compile(
    r"(?:fontSize|(?:documentElement|body)\.style\.font|style\.zoom)\s*=(?!=)|setProperty\(\s*['\"](?:font-size|font|zoom)['\"]"
    r"|style\[['\"](?:font-?size|font|zoom)['\"]\]\s*=(?!=)|(?:documentElement|body)\.(?:style\.cssText\s*\+?=|setAttribute\(\s*['\"]style)"
    r"|setDeviceMetricsOverride",
    re.I,
)
CSS_SIZE = re.compile(r"\bfont(?:-size|-family)?\s*:")
OWN_WAIT = "await tick()"
WAITS = "sized"
RUNS = {"evaluate", "evaluate_handle", "evaluate_all", "eval_on_selector", "eval_on_selector_all"}
CHANGERS = RUNS | {"wait_for_function", "send", "add_style_tag", "set_viewport_size"}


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


def _local(tree: ast.AST, held: set[str], rule: re.Pattern[str]) -> set[str]:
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
                direct = not isinstance(value, ast.Call)
                if direct and (_says(value, rule) or _names(value) & out):
                    out |= {n.id for n in ast.walk(target) if isinstance(n, ast.Name)}
        if len(out) == before:
            return out


def raw_changes(source: str, held: set[str]) -> Iterator[ast.Call]:
    tree = ast.parse(source)
    functions = [n for n in tree.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))]
    rest = ast.Module([n for n in tree.body if n not in functions], [])
    top = [n for n in rest.body if isinstance(n, ast.Assign)]
    for part in [*functions, rest]:
        scope = ast.Module([*top, part], [])
        sizes, css = _local(scope, held, SETS_SIZE), _local(scope, set(), CSS_SIZE)
        for node in ast.walk(part):
            if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)):
                continue
            how = node.func.attr
            if how not in CHANGERS:
                continue
            given = [*node.args, *(k.value for k in node.keywords)]
            if how == "set_viewport_size":
                yield node
            elif how == "add_style_tag":
                if any(_says(a, CSS_SIZE) or _names(a) & css for a in given):
                    yield node
            elif any(_says(a, SETS_SIZE) or _names(a) & sizes for a in given):
                yield node
