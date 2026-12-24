from __future__ import annotations

import ast
import json
import re
import subprocess
import sys
from dataclasses import dataclass

from tests.comment_scan import ROOT, tracked

HERE = ROOT / "tests" / "js"
CARDS = "src/mtg_gateway/static/cards/"
BRIDGE = CARDS + "_bridge.js"
OWN = ("tests/js/", "tests/js_check.py", "tests/test_js_check.py")
KINDS = (".js", ".html", ".py", ".kt")
LOOKS_LIKE_JS = re.compile(
    r"=>|\bfunction\b|\b(?:const|let|var)\s+[\w$\[{]|\b(?:document|window|self|navigator)\.|\breturn\b.*;"
)


@dataclass
class Piece:
    path: str
    first: int
    text: str
    whole: bool
    tail: str = ""


def _line(src: str, pos: int) -> int:
    return src.count("\n", 0, pos) + 1


def html_pieces(path: str, src: str) -> list[Piece]:
    out = []
    bridge = (ROOT / BRIDGE).read_text(encoding="utf-8")
    for m in re.finditer(r"<script([^>]*)>(.*?)</script>", src, re.S):
        if "src=" in m.group(1) or "json" in m.group(1) or not m.group(2).strip():
            continue
        text, tail = m.group(2), ""
        if "/*@BRIDGE@*/" in text:
            text, tail = text.replace("/*@BRIDGE@*/", ""), bridge
        out.append(Piece(path, _line(src, m.start(2)), text, True, tail))
    return out


class PyStrings:
    def __init__(self, path: str, src: str) -> None:
        self.path = path
        self.tree = ast.parse(src)
        self.known: dict[str, str] = {}
        self.joined: set[str] = set()
        self.seen: dict[int, str | None] = {}
        for n in self.tree.body:
            if isinstance(n, ast.Assign) and len(n.targets) == 1 and isinstance(n.targets[0], ast.Name):
                text = self.text(n.value)
                if text is not None:
                    self.known[n.targets[0].id] = text

    def text(self, n: ast.AST) -> str | None:
        if id(n) not in self.seen:
            self.seen[id(n)] = self.read(n)
        return self.seen[id(n)]

    def read(self, n: ast.AST) -> str | None:
        if isinstance(n, ast.Constant):
            return n.value if isinstance(n.value, str) else None
        if isinstance(n, ast.JoinedStr):
            return "".join(
                self.part(v.value) if isinstance(v, ast.FormattedValue) else v.value for v in n.values
            )
        if isinstance(n, ast.BinOp) and isinstance(n.op, ast.Add):
            if any(self.text(side) is not None or self.named(side) for side in (n.left, n.right)):
                return self.part(n.left) + self.part(n.right)
            return None
        if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr == "replace":
            base = self.text(n.func.value)
            if base is None and self.named(n.func.value):
                base = self.part(n.func.value)
            old = self.text(n.args[0]) if n.args else None
            if base is not None and old is not None and len(n.args) > 1:
                return base.replace(old, self.part(n.args[1]))
        return None

    def named(self, n: ast.AST) -> bool:
        return isinstance(n, ast.Name) and n.id in self.known

    def part(self, n: ast.AST) -> str:
        if self.named(n):
            self.joined.add(n.id)
            return self.known[n.id]
        text = self.text(n)
        return text if text is not None else "0"

    def pieces(self) -> list[Piece]:
        found: list[tuple[str, int, str]] = []

        def visit(n: ast.AST, name: str) -> None:
            text = self.text(n)
            if text is not None:
                found.append((name, n.lineno, text))
                return
            if isinstance(n, ast.Assign) and len(n.targets) == 1 and isinstance(n.targets[0], ast.Name):
                name = n.targets[0].id
            for sub in ast.iter_child_nodes(n):
                visit(sub, name)

        for top in self.tree.body:
            visit(top, "")
        out: list[Piece] = []
        for name, line, text in found:
            if "<script" in text and "</script>" in text:
                for p in html_pieces(self.path, text):
                    out.append(Piece(p.path, line + p.first - 1, p.text, p.whole, p.tail))
            elif LOOKS_LIKE_JS.search(text) and not (name in self.joined and self.known.get(name) == text):
                out.append(Piece(self.path, line, text, False))
        return out


def _no_templates(text: str) -> str:
    out, i = [], 0
    while i < len(text):
        name = re.match(r"\$[A-Za-z_]\w*", text[i:])
        if text.startswith("${", i):
            depth, j = 1, i + 2
            while depth and j < len(text):
                depth += {"{": 1, "}": -1}.get(text[j], 0)
                j += 1
            out.append("0")
            i = j
        elif name:
            out.append("0")
            i += name.end()
        else:
            out.append(text[i])
            i += 1
    return "".join(out)


def kt_pieces(path: str, src: str) -> list[Piece]:
    out = []
    for m in re.finditer(r'"""(.*?)"""|"((?:[^"\\\n]|\\.)*)"', src, re.S):
        text = _no_templates(m.group(1) if m.group(1) is not None else m.group(2))
        if re.search(r"\bfunction\s*\(|\bwindow\.", text):
            out.append(Piece(path, _line(src, m.start()), text, False))
    return out


def pieces() -> list[Piece]:
    out = []
    for path in tracked():
        if path == BRIDGE or path.startswith(OWN) or not path.endswith(KINDS):
            continue
        src = (ROOT / path).read_text(encoding="utf-8")
        out += pieces_of(path, src)
    return out


@dataclass
class Result:
    hits: list[str]
    unread: list[str]
    settled: list[str]
    stale: list[str]


def check(found: list[Piece]) -> Result:
    sent = [
        {"path": f"p{i}/{p.path}", "text": p.text + ("\n" + p.tail if p.tail else ""), "whole": p.whole}
        for i, p in enumerate(found)
    ]
    run = subprocess.run(
        ["node", "check.mjs"], cwd=HERE, input=json.dumps(sent), capture_output=True, text=True
    )
    if run.returncode:
        raise SystemExit(f"{run.stderr}\nis it installed? npm ci --ignore-scripts --prefix tests/js")
    out = json.loads(run.stdout)
    known = {
        (path, *entry.split(" ", 1))
        for group in ("judged", "toFix")
        for path, entries in out[group].items()
        for entry in entries
    }

    def piece(name: str) -> Piece:
        return found[int(name.partition("/")[0][1:])]

    hits, settled, used = set(), set(), set()
    for h in out["hits"]:
        p = piece(h["path"])
        own = p.text.count("\n") + 1
        path, line = (p.path, p.first + h["line"] - 1) if h["line"] <= own else (BRIDGE, h["line"] - own)
        named = re.search(r"[\'`]([^\'`]+)[\'`]", h["text"])
        key = (path, h["rule"], named.group(1) if named else "-")
        used.add(key)
        (settled if key in known else hits).add((path, line, h["rule"], h["text"]))

    def lines(rows: set[tuple]) -> list[str]:
        return [f"{p}:{n}: {r}: {t}" for p, n, r, t in sorted(rows)]

    unread = sorted({(piece(u).path, piece(u).first) for u in out["unread"]})
    stale = [" ".join(k) for k in sorted(known - used)]
    return Result(lines(hits), [f"{p}:{n}" for p, n in unread], lines(settled), stale)


PLANTED = {
    "a.js": "(function () { var n = 1; missing(n); })();",
    "a.html": "<main></main><script>\nconst a = 1; a = 2;\n</script>",
    "a.py": """
NAME = "const label = (el) => el.id;"
READ = "() => {" + NAME + " return label(document.body, document.bdy) || lable(document.body); }"
""",
    "a.kt": 'val JS = """(function () { if (window.x === $LIMIT) { return missing; } })()"""',
}


def pieces_of(path: str, src: str) -> list[Piece]:
    if path.endswith(".js"):
        return [Piece(path, 1, src, True)]
    if path.endswith(".html"):
        return html_pieces(path, src)
    if path.endswith(".kt"):
        return kt_pieces(path, src)
    return PyStrings(path, src).pieces()


def main() -> int:
    planted = check([p for path, src in PLANTED.items() for p in pieces_of(path, src)])
    missed = [path for path in PLANTED if not any(h.startswith(f"{path}:") for h in planted.hits)]
    if missed:
        raise SystemExit(f"the checker missed the planted fault in: {', '.join(missed)}")
    found = pieces()
    res = check(found)
    print("\n".join(res.hits))
    if "--all" in sys.argv:
        print("Judged before:", *res.settled, "Not a script on its own:", *res.unread, sep="\n")
    for entry in res.stale:
        print(f"no longer found, take it out of tests/js/eslint.config.mjs: {entry}")
    print(
        f"{len(found)} scripts, {len(res.hits)} new hits, {len(res.settled)} judged before, "
        f"{len(res.unread)} strings that are not a script on their own"
    )
    return 1 if res.hits or res.stale else 0


if __name__ == "__main__":
    raise SystemExit(main())
