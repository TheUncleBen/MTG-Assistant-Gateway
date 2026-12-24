from __future__ import annotations

import argparse
import ast
import re
import subprocess
import sys
from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path

from . import reach

ROOT = Path(__file__).resolve().parent.parent
EVERY = re.compile(
    r"tests/(__init__|conftest)\.py$|pyproject\.toml$|constraints\.txt$"
    r"|scripts/fetch_ocr_assets\.py$|tests/github_machine\.json$"
)
NOTHING = re.compile(r"tests/(test_times\.json|test_reach\.xz|(parts|affected|reach|github_machine)\.py)$")
CARDS = "src/mtg_gateway/static/cards/"
CARD_WORDS = re.compile(
    r"resources/read|read_resource|CARD_URI|card_html|ui://|-card\b|ui_cards|static.{1,12}cards"
)
SCAN = "src/mtg_gateway/scan/static/"
Reach = dict[str, dict[str, list[str]]]


def git(root: Path, *args: str) -> str:
    r = subprocess.run(["git", *args], cwd=root, capture_output=True, text=True)
    if r.returncode != 0:
        raise SystemExit(f"git {' '.join(args)}: {r.stderr.strip()}")
    return r.stdout


@dataclass
class Change:
    path: str
    old: str | None = None
    new: str | None = None
    old_lines: set[int] = field(default_factory=set)
    new_lines: set[int] = field(default_factory=set)


def changes(base: str, head: str | None = None, root: Path = ROOT) -> list[Change]:
    ends = [base, head] if head else [base]
    out: dict[str, Change] = {}
    for line in git(root, "diff", "--no-renames", "--name-only", "-z", *ends).split("\0"):
        if line:
            out[line] = Change(line)
    if not head:
        for line in git(root, "ls-files", "--others", "--exclude-standard", "-z").split("\0"):
            if line:
                out[line] = Change(line)
    for c in out.values():
        if c.path.endswith(".py"):
            c.old = _at(root, base, c.path)
            c.new = _at(root, head, c.path) if head else _here(root / c.path)
            diff = git(root, "diff", "--no-renames", "-U0", *ends, "--", c.path)
            if not diff and c.new is not None:
                c.new_lines = set(range(1, len(c.new.splitlines()) + 1))
            for m in re.finditer(r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@", diff, re.M):
                a, n, b, k = int(m[1]), int(m[2] or 1), int(m[3]), int(m[4] or 1)
                c.old_lines |= set(range(a, a + n))
                c.new_lines |= set(range(b, b + k))
        elif not (root / c.path).exists() if not head else _at(root, head, c.path) is None:
            c.new = None
        else:
            c.new = ""
        if not c.path.endswith(".py"):
            c.old = "" if _exists(root, base, c.path) else None
    return list(out.values())


def _exists(root: Path, ref: str, path: str) -> bool:
    return (
        subprocess.run(["git", "cat-file", "-e", f"{ref}:{path}"], cwd=root, capture_output=True).returncode
        == 0
    )


def _at(root: Path, ref: str, path: str) -> str | None:
    r = subprocess.run(["git", "show", f"{ref}:{path}"], cwd=root, capture_output=True)
    return r.stdout.decode("utf-8", "replace") if r.returncode == 0 else None


def _here(path: Path) -> str | None:
    return path.read_text(encoding="utf-8", errors="replace") if path.is_file() else None


@dataclass
class Unit:
    name: str
    first: int
    last: int
    kind: str
    words: set[str]


Function = ast.FunctionDef | ast.AsyncFunctionDef


def _words(nodes: Iterable[ast.AST]) -> set[str]:
    out = set()
    for top in nodes:
        for n in ast.walk(top):
            if isinstance(n, ast.Name):
                out.add(n.id)
            elif isinstance(n, ast.Attribute):
                out.add(n.attr)
            elif isinstance(n, ast.ImportFrom | ast.Import):
                out |= {a.name.rsplit(".", 1)[-1] for a in n.names}
    return out


def units(source: str) -> list[Unit]:
    out: list[Unit] = []

    def start(n: ast.AST) -> int:
        return min([n.lineno, *(d.lineno for d in getattr(n, "decorator_list", []))])

    def function(n: Function, name: str) -> None:
        out.append(Unit(name, start(n), n.end_lineno or n.lineno, "function", _words([n])))
        inner: list[ast.AST] = list(ast.iter_child_nodes(n))
        while inner:
            c = inner.pop()
            if isinstance(c, Function):
                function(c, f"{name}.<locals>.{c.name}")
            elif isinstance(c, ast.ClassDef):
                klass(c, f"{name}.<locals>.{c.name}")
            else:
                inner.extend(ast.iter_child_nodes(c))

    def klass(n: ast.ClassDef, name: str) -> None:
        body = [b for b in n.body if not isinstance(b, Function)]
        words = _words([*body, *n.bases, *n.decorator_list, *n.keywords])
        out.append(Unit(name, start(n), n.end_lineno or n.lineno, "class", words))
        for b in n.body:
            if isinstance(b, Function):
                function(b, f"{name}.{b.name}")
            elif isinstance(b, ast.ClassDef):
                klass(b, f"{name}.{b.name}")

    def top(body: list[ast.stmt]) -> None:
        for n in body:
            last = n.end_lineno or n.lineno
            if isinstance(n, Function):
                function(n, n.name)
            elif isinstance(n, ast.ClassDef):
                klass(n, n.name)
            elif isinstance(n, ast.Import | ast.ImportFrom):
                for a in n.names:
                    out.append(Unit((a.asname or a.name).split(".")[0], n.lineno, last, "import", set()))
            elif isinstance(n, ast.Assign | ast.AnnAssign | ast.AugAssign):
                targets = n.targets if isinstance(n, ast.Assign) else [n.target]
                names = [x.id for t in targets for x in ast.walk(t) if isinstance(x, ast.Name)]
                plain = all(isinstance(t, ast.Name | ast.Tuple) for t in targets)
                for name in names if plain else ["*"]:
                    out.append(Unit(name, n.lineno, last, "constant", _words([n])))
            elif isinstance(n, ast.If | ast.Try) and not (
                isinstance(n, ast.If) and "__main__" in ast.unparse(n.test)
            ):
                for part in ("body", "handlers", "orelse", "finalbody"):
                    for sub in getattr(n, part, []):
                        top(sub.body if isinstance(sub, ast.ExceptHandler) else [sub])
            elif isinstance(n, ast.If):
                out.append(Unit("__main__", n.lineno, last, "main", set()))
            elif not (isinstance(n, ast.Expr) and isinstance(n.value, ast.Constant)):
                out.append(Unit("*", n.lineno, last, "loose", _words([n])))

    try:
        top(ast.parse(source).body)
    except SyntaxError:
        return [Unit("*", 1, len(source.splitlines()) + 1, "loose", set())]
    return out


def touched(source: str | None, lines: set[int]) -> set[tuple[str, str]]:
    if source is None:
        return set()
    found = units(source)
    text = source.splitlines()
    out = set()
    for line in lines:
        hit = [u for u in found if u.first <= line <= u.last]
        if hit:
            inner = min(u.last - u.first for u in hit)
            out |= {(u.name, u.kind) for u in hit if u.last - u.first == inner}
        elif text[line - 1 : line] and text[line - 1].strip():
            out.add(("*", "loose"))
    return out


class Tests:
    def __init__(self, seen: Reach, root: Path = ROOT, sources: dict[str, str] | None = None) -> None:
        self.root = root
        if sources is None:
            files = [*root.glob("src/mtg_gateway/**/*.py"), *root.glob("tests/*.py")]
            sources = {f.relative_to(root).as_posix(): _here(f) or "" for f in files}
        self.text = sources
        self.files = sorted(f for f in sources if re.match(r"tests/test_\w+\.py$", f))
        self.seen = seen
        self.known = {w for w in seen if not w.startswith("import ")}
        self.by: dict[str, dict[str, set[str]]] = {
            k: defaultdict(set) for k in ("ran", "read", "startup", "listed")
        }
        self.at_import: dict[str, set[str]] = defaultdict(set)
        self.read_at_import: dict[str, set[str]] = defaultdict(set)
        self.listed_at_import: dict[str, set[str]] = defaultdict(set)
        for who, kinds in seen.items():
            if who.startswith("import "):
                for u in kinds.get("ran", ()):
                    self.at_import[u].add(who[7:])
                for f in kinds.get("read", ()):
                    self.read_at_import[f].add(who[7:])
                for f in kinds.get("listed", ()):
                    self.listed_at_import[f].add(who[7:])
                continue
            for kind, index in self.by.items():
                for name in kinds.get(kind, ()):
                    index[name].add(who)
        self.users = self._users()
        self.units = {f: units(t) for f, t in sources.items() if f.startswith("src/")}

    def _users(self) -> dict[str, set[str]]:
        direct: dict[str, set[str]] = defaultdict(set)
        names = {Path(f).stem: f for f in self.text if f.startswith("tests/")}
        for f, text in self.text.items():
            if not f.startswith("tests/"):
                continue
            for m in re.finditer(
                r"^\s*(?:from\s+(\S+)\s+import\s+\(?([^)]*?)\)?$|import\s+(.+)$)", text, re.M | re.S
            ):
                for word in re.findall(r"\w+", " ".join(g for g in m.groups() if g)):
                    if word in names and names[word] != f:
                        direct[names[word]].add(f)
        out: dict[str, set[str]] = {}
        for f in names.values():
            seen, todo = set(), [f]
            while todo:
                for user in direct[todo.pop()] - seen:
                    seen.add(user)
                    todo.append(user)
            out[f] = seen
        return out

    def of_helper(self, path: str) -> set[str]:
        return {f for f in {path, *self.users.get(path, ())} if f in self.files}

    def naming(self, name: str) -> set[str]:
        rx = re.compile(rf"\b{re.escape(name)}\b")
        out = set()
        for f, text in self.text.items():
            if f.startswith("tests/") and rx.search(text):
                out |= self.of_helper(f)
        return out

    def of_unit(self, path: str, name: str, kind: str) -> tuple[set[str], bool]:
        out: set[str] = set()
        seen: set[tuple[str, str, str]] = set()
        todo = [(path, name, kind)]
        while todo:
            at = todo.pop()
            if at in seen:
                continue
            seen.add(at)
            where, unit, sort = at
            if unit == "*" or sort == "loose":
                return out, True
            if sort == "main":
                continue
            key = f"{where}:{unit}"
            ran = set(self.by["ran"].get(key, ()))
            out |= ran
            early = key in self.at_import
            if sort == "function":
                if "<locals>" in unit and not ran and not early:
                    outer = unit.rsplit(".<locals>.", 1)[0]
                    kinds = {u.name: u.kind for u in self.units.get(where, ())}
                    todo.append((where, outer, kinds.get(outer, "function")))
                    continue
                if ran and not early:
                    continue
            if sort == "class":
                for full, who in self.by["ran"].items():
                    if full.startswith(f"{key}."):
                        out |= who
            last = unit.rsplit(".", 1)[-1]
            if last.startswith("__") and "." in unit:
                todo.append((where, unit.rsplit(".", 1)[0], "class"))
                continue
            if sort != "import" and not (early and ran):
                out |= self.naming(last)
            for f, found in self.units.items():
                if sort == "import" and f != where:
                    continue
                for u in found:
                    if last in u.words and u.kind != "import" and (f, u.name) != (where, unit):
                        if early and ran and u.kind == "function" and f"{f}:{u.name}" not in self.at_import:
                            continue
                        todo.append((f, u.name, u.kind))
        return out, False

    def of_file(self, path: str, new: bool) -> set[str]:
        out = set(self.by["read"].get(path, ()))
        for helper in self.read_at_import.get(path, ()):
            out |= self.importing(helper)
        if path in self.by["startup"]:
            if path.startswith(CARDS):
                for f, text in self.text.items():
                    if f.startswith("tests/") and f != "tests/conftest.py" and CARD_WORDS.search(text):
                        out |= self.of_helper(f)
            elif not path.startswith(SCAN):
                out |= self.by["startup"][path]
        if new:
            folder = Path(path).parent.as_posix()
            out |= self.by["listed"].get(folder, set())
            for helper in self.listed_at_import.get(folder, ()):
                out |= self.importing(helper)
        return out

    def importing(self, module: str) -> set[str]:
        return self.of_helper(module) if module.startswith("tests/") else set(self.files)


def affected(found: Iterable[Change], tests: Tests) -> tuple[dict[str, set[str]], list[str]]:
    why: dict[str, set[str]] = defaultdict(set)
    whole: list[str] = []
    for c in found:
        if NOTHING.match(c.path):
            hit = tests.of_file(c.path, False) if c.path in tests.by["read"] else set()
        elif EVERY.match(c.path):
            whole.append(f"{c.path}: every test uses it")
            continue
        else:
            hit = tests.of_file(c.path, c.old is None or c.new is None)
        if c.path.startswith("tests/") and c.path.endswith(".py"):
            hit |= tests.of_helper(c.path)
        if c.path.startswith("src/") and c.path.endswith(".py"):
            for name, kind in touched(c.old, c.old_lines) | touched(c.new, c.new_lines):
                got, every = tests.of_unit(c.path, name, kind)
                if every:
                    whole.append(f"{c.path}: a line outside any function or name ({name})")
                hit |= got
        for t in hit:
            why[t].add(c.path)
    for t in tests.files:
        if t not in tests.known:
            why[t].add("no record of what it uses")
        elif tests.seen[t].get("started"):
            why[t].add("starts another program")
    if whole:
        for t in tests.files:
            why[t].update(whole)
    return {t: w for t, w in why.items() if t in tests.files}, whole


def learn(logs: list[str]) -> int:
    seen = reach.from_logs(logs)
    if not seen:
        raise SystemExit("no record in these logs: start CI by hand on the branch, which records it")
    raw = reach.pack(seen)
    reach.REACH.write_bytes(raw)
    print(f"{sum(not w.startswith('import ') for w in seen)} test files, {len(raw)} bytes -> {reach.REACH}")
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m tests.affected")
    ap.add_argument("base", nargs="?", help="the commit whose tests passed")
    ap.add_argument("--why", action="store_true", help="name the changed file behind each test file")
    ap.add_argument("--run", action="store_true", help="run them too")
    ap.add_argument("--learn", nargs="+", metavar="LOG", help="read the record from a GitHub run's logs")
    a = ap.parse_args(argv)
    if a.learn:
        return learn([Path(f).read_text(encoding="utf-8", errors="replace") for f in a.learn])
    if not a.base:
        ap.error("name the commit whose tests passed")
    if not reach.REACH.exists():
        raise SystemExit("no record yet: python -m tests.affected --learn LOG...")
    tests = Tests(reach.unpack(reach.REACH.read_bytes()))
    why, whole = affected(changes(a.base), tests)
    for reason in whole:
        print(f"all tests: {reason}", file=sys.stderr)
    for t in sorted(why):
        print(f"{t}  <- {', '.join(sorted(why[t])[:4])}" if a.why else t)
    print(f"{len(why)} of {len(tests.files)} test files", file=sys.stderr)
    if a.run and why:
        cmd = [sys.executable, "-m", "pytest", "-q", "-n", "auto", "--maxschedchunk=1", *sorted(why)]
        return subprocess.run(cmd, cwd=ROOT).returncode
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
