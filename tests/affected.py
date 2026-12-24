from __future__ import annotations

import argparse
import ast
import re
import subprocess
import sys
from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass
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


def changes(base: str, head: str | None = None, root: Path = ROOT) -> list[Change]:
    ends = [base, head] if head else [base]
    names = set(git(root, "diff", "--no-renames", "--name-only", "-z", *ends).split("\0"))
    if not head:
        names |= set(git(root, "ls-files", "--others", "--exclude-standard", "-z").split("\0"))
    paths = sorted(names - {""})
    old = _at(root, base, paths)
    new = _at(root, head, paths) if head else {f: _here(root / f) for f in paths}
    return [Change(f, old[f], new[f]) for f in paths]


def _at(root: Path, ref: str, paths: list[str]) -> dict[str, str | None]:
    asked = "".join(f"{ref}:{f}\n" for f in paths).encode()
    raw = subprocess.run(["git", "cat-file", "--batch"], cwd=root, input=asked, capture_output=True).stdout
    out: dict[str, str | None] = {}
    at = 0
    for f in paths:
        end = raw.index(b"\n", at)
        head = raw[at:end].decode()
        at = end + 1
        if head.endswith(" missing"):
            out[f] = None
            continue
        size = int(head.rsplit(" ", 1)[1])
        out[f] = raw[at : at + size].decode("utf-8", "replace")
        at += size + 1
    return out


def _here(path: Path) -> str | None:
    return path.read_text(encoding="utf-8", errors="replace") if path.is_file() else None


@dataclass
class Unit:
    name: str
    kind: str
    words: set[str]
    code: str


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


def _read(node: ast.AST, words: set[str]) -> str:
    def show(n: object) -> str:
        if isinstance(n, list):
            return "[" + ",".join(show(x) for x in n) + "]"
        if not isinstance(n, ast.AST):
            return repr(n)
        if n is not node and isinstance(n, Function | ast.ClassDef):
            outside = [*n.decorator_list]
            if isinstance(n, Function):
                outside += [d for d in (*n.args.defaults, *n.args.kw_defaults) if d]
            return f"<{n.name} {show(outside)}>"
        if isinstance(n, ast.Name):
            words.add(n.id)
        elif isinstance(n, ast.Attribute):
            words.add(n.attr)
        elif isinstance(n, ast.ImportFrom | ast.Import):
            words.update(a.name.rsplit(".", 1)[-1] for a in n.names)
        return f"{type(n).__name__}({','.join(show(v) for _, v in ast.iter_fields(n))})"

    return show(node)


def units(source: str) -> list[Unit]:
    out: list[Unit] = []

    def add(name: str, kind: str, n: ast.AST) -> None:
        words: set[str] = set()
        code = _read(n, words)
        out.append(Unit(name, kind, words, code))

    def inside(nodes: Iterable[ast.AST], name: str) -> None:
        for n in nodes:
            if isinstance(n, Function | ast.ClassDef):
                block(n, f"{name}{n.name}")
            else:
                inside(ast.iter_child_nodes(n), name)

    def block(n: ast.AST, name: str) -> None:
        method = isinstance(n, Function)
        add(name, "function" if method else "class", n)
        inside(n.body, f"{name}.<locals>." if method else f"{name}.")

    def top(body: list[ast.stmt]) -> None:
        for n in body:
            if isinstance(n, Function | ast.ClassDef):
                block(n, n.name)
            elif isinstance(n, ast.Import | ast.ImportFrom):
                where = f"{'.' * n.level}{n.module}" if isinstance(n, ast.ImportFrom) else ""
                for a in n.names:
                    name = (a.asname or a.name).split(".")[0]
                    out.append(Unit(name, "import", set(), f"{where} {a.name}"))
            elif isinstance(n, ast.Assign | ast.AnnAssign | ast.AugAssign):
                targets = n.targets if isinstance(n, ast.Assign) else [n.target]
                plain = all(isinstance(t, ast.Name | ast.Tuple) for t in targets)
                names = [x.id for t in targets for x in ast.walk(t) if isinstance(x, ast.Name)]
                for name in names if plain else ["*"]:
                    add(name, "constant" if plain else "loose", n)
            elif isinstance(n, ast.If) and "__main__" in ast.unparse(n.test):
                add("__main__", "main", n)
            elif isinstance(n, ast.If | ast.Try):
                if isinstance(n, ast.If):
                    add("*", "loose", n.test)
                for part in ("body", "orelse", "finalbody"):
                    top(getattr(n, part, []))
                for handler in getattr(n, "handlers", []):
                    top(handler.body)
            elif not (isinstance(n, ast.Expr) and isinstance(n.value, ast.Constant)):
                add("*", "loose", n)

    try:
        top(ast.parse(source).body)
    except SyntaxError:
        return [Unit("*", "loose", set(), source)]
    return out


def touched(old: str | None, new: str | None) -> set[tuple[str, str]]:
    held: list[dict[tuple[str, str], list[str]]] = []
    for source in (old, new):
        by: dict[tuple[str, str], list[str]] = defaultdict(list)
        for u in units(source or ""):
            by[u.name, u.kind].append(u.code)
        held.append(by)
    before, after = held
    return {k for k in before.keys() | after.keys() if before.get(k) != after.get(k)}


class Tests:
    def __init__(self, seen: Reach, root: Path = ROOT, sources: dict[str, str] | None = None) -> None:
        self.root = root
        if sources is None:
            files = [*root.glob("src/mtg_gateway/**/*.py"), *root.glob("tests/*.py")]
            sources = {f.relative_to(root).as_posix(): _here(f) or "" for f in files}
        self.text = sources
        self.files = sorted(f for f in sources if re.match(r"tests/test_\w+\.py$", f))
        self.is_test = set(self.files)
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
        self.words: dict[str, set[str]] = defaultdict(set)
        self.uses: dict[str, set[tuple[str, str, str]]] = defaultdict(set)
        for f, text in sources.items():
            if f.startswith("tests/"):
                for word in set(re.findall(r"\w+", text)):
                    self.words[word].add(f)
        for f, found in self.units.items():
            for u in found:
                if u.kind != "import":
                    for word in u.words:
                        self.uses[word].add((f, u.name, u.kind))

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
        return {f for f in {path, *self.users.get(path, ())} if f in self.is_test}

    def naming(self, name: str) -> set[str]:
        return {t for f in self.words.get(name, ()) for t in self.of_helper(f)}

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
            for f, name, kind in self.uses.get(last, ()):
                if (f, name) == (where, unit) or (sort == "import" and f != where):
                    continue
                if early and ran and kind == "function" and f"{f}:{name}" not in self.at_import:
                    continue
                todo.append((f, name, kind))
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
            else:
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
            for name, kind in touched(c.old, c.new):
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
