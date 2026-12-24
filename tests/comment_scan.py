import ast
import io
import re
import subprocess
import tokenize
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

CODES = r"[A-Z]+[0-9]+(, [A-Z]+[0-9]+)*"
PY_DIRECTIVES = re.compile(rf"#\s*(noqa: {CODES}|ruff: noqa: {CODES}|fmt: (skip|off|on))\s*")
PY_HEADER = re.compile(r"#!|#.*coding[:=]")
C_KEEP = re.compile(r"^/[/*]\s*@license|^/\*!|^/\*@[A-Z_]+@\*/$")
HASH_KEEP = re.compile(r"^#\s*(syntax=|escape=|check=)")
PIN_NOTE = re.compile(r"^\s*(-\s+)?uses:\s+[\w.-]+/[\w./-]+@[0-9a-f]{40}\s+# v\d[\w.-]*$")
DOCSTRING_BASES = {"BaseModel", "TypedDict", "RootModel"}
DOCSTRING_MODULES = {
    "scripts/measure_recognition.py",
    "scripts/measure_scanner.py",
    "scripts/record_mystic_forge_tools.py",
}
SETTINGS_FILES = re.compile(
    r"^deploy/.*\.(yml|yaml|conf|example)$|^deploy/proxy/caddy/Caddyfile$|\.env\.example$"
)
NOT_CODE = re.compile(
    r"\.(md|txt|json|png|jpg|jpeg|svg|webp|ico|woff2?|gz|xz|zip|jar|patch|properties|pro|csv)$"
)
SKIP = re.compile(
    r"^(LICENSE|VERSION|android/gradlew(\.bat)?|android/gradle/wrapper/.*|.*\.gitignore|\.dockerignore)$"
)
JS_WORDS = re.compile(r"\b(const|let|var|function|return|document|window|querySelector)\b|=>")
CSS_WORDS = re.compile(r"[.#]?[\w-]+\s*\{[^{}]*:[^{}]*\}")
REGEX_BEFORE = set("(,=:[!&|?{};+-*%<>~^") | {""}
REGEX_WORDS = {
    "return",
    "typeof",
    "instanceof",
    "in",
    "of",
    "new",
    "delete",
    "void",
    "throw",
    "case",
    "do",
    "else",
}


def tracked() -> list[str]:
    out = subprocess.run(["git", "ls-files"], cwd=ROOT, capture_output=True, text=True, check=True).stdout
    return [f for f in out.splitlines() if (ROOT / f).is_file()]


def c_comments(
    src: str, *, js: bool = False, nested: bool = False, triple: bool = False
) -> list[tuple[int, str]]:
    found: list[tuple[int, str]] = []
    i, n = 0, len(src)
    prev, word = "", ""
    while i < n:
        c = src[i]
        if triple and src.startswith('"""', i):
            j = src.find('"""', i + 3)
            i = n if j < 0 else j + 3
            prev, word = '"', ""
            continue
        if c in "'\"`" and (js or c != "`"):
            j = i + 1
            while j < n and src[j] != c:
                if src[j] == "\\":
                    j += 1
                elif src[j] == "\n" and c != "`":
                    break
                j += 1
            i = j + 1
            prev, word = c, ""
            continue
        if src.startswith("//", i):
            j = src.find("\n", i)
            j = n if j < 0 else j
            found.append((src.count("\n", 0, i) + 1, src[i:j]))
            i = j
            continue
        if src.startswith("/*", i):
            depth, j = 1, i + 2
            while j < n and depth:
                if nested and src.startswith("/*", j):
                    depth, j = depth + 1, j + 2
                elif src.startswith("*/", j):
                    depth, j = depth - 1, j + 2
                else:
                    j += 1
            found.append((src.count("\n", 0, i) + 1, src[i:j]))
            i = j
            continue
        if js and c == "/" and (prev in REGEX_BEFORE or word in REGEX_WORDS):
            j, cls = i + 1, False
            while j < n and src[j] != "\n":
                if src[j] == "\\":
                    j += 2
                    continue
                if src[j] == "[":
                    cls = True
                elif src[j] == "]":
                    cls = False
                elif src[j] == "/" and not cls:
                    break
                j += 1
            i = j + 1
            prev, word = "x", ""
            continue
        m = re.match(r"[A-Za-z0-9_$]+", src[i:])
        if m:
            prev, word = "x", m.group(0)
            i += len(word)
            continue
        if not c.isspace():
            prev, word = c, ""
        i += 1
    return [(ln, t) for ln, t in found if not C_KEEP.match(t)]


def css_comments(src: str) -> list[tuple[int, str]]:
    found = []
    for m in re.finditer(r"\"(?:\\.|[^\"\\])*\"|'(?:\\.|[^'\\])*'|/\*.*?\*/", src, re.S):
        t = m.group(0)
        if t.startswith("/*") and not C_KEEP.match(t):
            found.append((src.count("\n", 0, m.start()) + 1, t))
    return found


def html_comments(src: str) -> list[tuple[int, str]]:
    found: list[tuple[int, str]] = []
    blocks = list(re.finditer(r"<(script|style)([^>]*)>(.*?)</\1>", src, re.S))
    rest = src
    for b in reversed(blocks):
        rest = rest[: b.start(3)] + " " * len(b.group(3)) + rest[b.end(3) :]
    for m in re.finditer(r"<!--.*?-->", rest, re.S):
        found.append((src.count("\n", 0, m.start()) + 1, m.group(0)))
    for b in blocks:
        if b.group(1) == "script" and ("src=" in b.group(2) or "json" in b.group(2)):
            continue
        base = src.count("\n", 0, b.start(3))
        inner = c_comments(b.group(3), js=True) if b.group(1) == "script" else css_comments(b.group(3))
        found.extend((base + ln, t) for ln, t in inner)
    return found


def _trailing(line: str) -> int:
    quote = None
    i = 0
    while i < len(line):
        c = line[i]
        if quote:
            if c == "\\" and quote == '"':
                i += 2
                continue
            if c == quote:
                quote = None
        elif c == "\\":
            i += 2
            continue
        elif c in "'\"":
            quote = c
        elif c == "#" and i > 0 and line[i - 1] in " \t":
            return i
        i += 1
    return -1


def hash_comments(src: str, *, yaml: bool = False) -> list[tuple[int, str]]:
    found = []
    lines = src.split("\n")
    term = None
    block_indent = None
    shell_block = False
    for no, line in enumerate(lines, 1):
        if term is not None:
            if line.strip() == term:
                term = None
            continue
        stripped = line.lstrip()
        indent = len(line) - len(stripped)
        if yaml and block_indent is not None:
            if stripped and indent < block_indent:
                block_indent = None
                shell_block = False
            elif stripped:
                if shell_block and stripped.startswith("#") and not HASH_KEEP.match(stripped):
                    found.append((no, stripped))
                elif shell_block and not stripped.startswith("#") and _trailing(line) >= 0:
                    found.append((no, line[_trailing(line) :]))
                continue
            else:
                continue
        if no == 1 and line.startswith("#!"):
            continue
        if stripped.startswith("#") and not HASH_KEEP.match(stripped):
            found.append((no, stripped))
            continue
        if not stripped.startswith("#") and _trailing(line) >= 0 and not PIN_NOTE.match(line):
            found.append((no, line[_trailing(line) :]))
        if yaml:
            m = re.match(r"^(\s*)(-\s+)?([\w.-]+):\s*[|>][-+0-9]*\s*$", line)
            if m:
                block_indent = len(m.group(1)) + (len(m.group(2)) if m.group(2) else 0) + 1
                shell_block = m.group(3) == "run"
            continue
        h = re.search(r"<<-?\s*(['\"]?)([A-Za-z_][A-Za-z0-9_]*)\1", line)
        if h:
            term = h.group(2)
    return found


def _docstring_ok(path: str, node: ast.AST) -> bool:
    if isinstance(node, ast.Module):
        return path in DOCSTRING_MODULES
    if isinstance(node, ast.ClassDef):
        names = {b.id if isinstance(b, ast.Name) else getattr(b, "attr", "") for b in node.bases}
        return bool(names & DOCSTRING_BASES)
    return False


def py_comments(path: str, src: str) -> list[tuple[int, str]]:
    found = []
    for tok in tokenize.generate_tokens(io.StringIO(src).readline):
        if tok.type != tokenize.COMMENT:
            continue
        if tok.start[0] <= 2 and PY_HEADER.match(tok.string):
            continue
        if PY_DIRECTIVES.fullmatch(tok.string):
            continue
        found.append((tok.start[0], tok.string))
    tree = ast.parse(src)
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            body = node.body
            if (
                body
                and isinstance(body[0], ast.Expr)
                and isinstance(getattr(body[0], "value", None), ast.Constant)
            ):
                if isinstance(body[0].value.value, str) and not _docstring_ok(path, node):
                    found.append((body[0].lineno, "docstring: " + body[0].value.value[:60]))
        if isinstance(node, ast.Constant) and isinstance(node.value, str) and path.startswith("src/"):
            s = node.value
            if "/*" in s and (CSS_WORDS.search(s) or JS_WORDS.search(s)):
                found.extend((node.lineno, t) for _, t in css_comments(s))
            if "//" in s and JS_WORDS.search(s):
                found.extend((node.lineno, t) for _, t in c_comments(s, js=True) if t.startswith("//"))
            if "<!--" in s:
                found.extend((node.lineno, m.group(0)) for m in re.finditer(r"<!--.*?-->", s, re.S))
    return found


def comments_in(path: str) -> list[tuple[int, str]]:
    if NOT_CODE.search(path) or SKIP.match(path) or SETTINGS_FILES.search(path):
        return []
    src = (ROOT / path).read_text(encoding="utf-8")
    name = path.rsplit("/", 1)[-1]
    if path.endswith(".py"):
        return py_comments(path, src)
    if path.endswith((".js", ".mjs")):
        return c_comments(src, js=True)
    if path.endswith((".kt", ".kts")):
        return c_comments(src, nested=True, triple=True)
    if path.endswith(".css"):
        return css_comments(src)
    if path.endswith(".html"):
        return html_comments(src)
    if path.endswith(".xml"):
        return [
            (src.count("\n", 0, m.start()) + 1, m.group(0)) for m in re.finditer(r"<!--.*?-->", src, re.S)
        ]
    if path.endswith((".yml", ".yaml")):
        return hash_comments(src, yaml=True)
    if path.endswith((".sh", ".toml", ".conf", ".cfg", ".ini")) or name == "Dockerfile":
        return hash_comments(src)
    return []
