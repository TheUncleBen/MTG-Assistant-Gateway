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
NOT_CODE = re.compile(r"\.(md|txt|json|png|jpg|jpeg|svg|webp|ico|woff2?|gz|xz|zip|jar|patch|csv)$")
SKIP = re.compile(
    r"^(LICENSE|VERSION|android/gradlew(\.bat)?|android/gradle/wrapper/.*|.*\.gitignore|\.dockerignore)$"
)
CHECK_INPUTS = {
    "tests/comment_scan.py",
    "tests/test_comment_check_plants.py",
    "tests/test_no_code_comments.py",
}
CSS_NOTE = re.compile(r"(?:(?<![\w*])/\*|/\*(?![,;.]|[\"'](?!\w)))(?!\*?/).*?\*/", re.S)
HTML_KEEP = re.compile(
    r"<!--(\.\*\??| nav:(start|end) | uploaded-picture-mapping:\.\*\?| /uploaded-picture-mapping )-->"
)
IMAGE_FILE = re.compile(r"([\w-]+\.)?Dockerfile([.-](?!dockerignore)[\w-]+)?")
SCRIPT_LINE = re.compile(r"\s*(?:-\s+)?script:\s+([^|>\s].*)")
JS_LINE = re.compile(r"[;{}),]\s*(\n|$)|=>")
JS_BEFORE_NOTE = re.compile(r"[;{}),]\s*$")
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


def kotlin_comments(src: str) -> list[tuple[int, str]]:
    found = c_comments(src, nested=True, triple=True)
    for m in re.finditer(r'"""(.*?)"""|"((?:\\.|[^"\\\n])*)"', src, re.S):
        line = src.count("\n", 0, m.start()) + 1
        found.extend((line, t) for t in string_comments((m.group(1) or m.group(2) or "").replace('\\"', '"')))
    return found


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
    script_from = 0
    script: list[str] = []

    def close_script() -> None:
        if script_from:
            found.extend((script_from + ln - 1, t) for ln, t in c_comments("\n".join(script), js=True))

    for no, line in enumerate(lines, 1):
        if term is not None:
            if line.strip() == term:
                term = None
            continue
        stripped = line.lstrip()
        indent = len(line) - len(stripped)
        if yaml and block_indent is not None:
            if stripped and indent < block_indent:
                close_script()
                block_indent, shell_block, script_from, script = None, False, 0, []
            elif script_from:
                script.append(line)
                continue
            elif stripped:
                if shell_block and stripped.startswith("#") and not HASH_KEEP.match(stripped):
                    found.append((no, stripped))
                elif shell_block and not stripped.startswith("#") and _trailing(line) >= 0:
                    found.append((no, line[_trailing(line) :]))
                continue
            else:
                continue
        one_line = SCRIPT_LINE.fullmatch(line) if yaml else None
        if one_line:
            found.extend((no, t) for t in string_comments(one_line.group(1).strip("\"'")))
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
                script_from = no + 1 if m.group(3) == "script" else 0
            continue
        h = re.search(r"<<-?\s*(['\"]?)([A-Za-z_][A-Za-z0-9_]*)\1", line)
        if h:
            term = h.group(2)
    close_script()
    return found


def property_comments(src: str, *, shrinker: bool = False) -> list[tuple[int, str]]:
    note = re.compile(r"\s*[#!].*|.*\s#.*" if shrinker else r"\s*[#!].*")
    return [(no, ln.strip()) for no, ln in enumerate(src.split("\n"), 1) if note.fullmatch(ln)]


def _docstring_ok(path: str, node: ast.AST) -> bool:
    if isinstance(node, ast.Module):
        return path in DOCSTRING_MODULES
    if isinstance(node, ast.ClassDef):
        names = {b.id if isinstance(b, ast.Name) else getattr(b, "attr", "") for b in node.bases}
        return bool(names & DOCSTRING_BASES)
    return False


def _strings(tree: ast.AST) -> list[tuple[int, str]]:
    found = []
    inside: set[int] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.JoinedStr):
            inside.update(id(v) for v in node.values if isinstance(v, ast.Constant))
            parts = [v.value if isinstance(v, ast.Constant) else "0" for v in node.values]
            found.append((node.lineno, "".join(parts)))
        elif (
            isinstance(node, ast.Constant) and isinstance(node.value, (str, bytes)) and id(node) not in inside
        ):
            value = node.value
            found.append((node.lineno, value if isinstance(value, str) else value.decode("latin-1")))
    return found


def string_comments(text: str) -> list[str]:
    found = []
    found.extend(m.group(0) for m in CSS_NOTE.finditer(text) if not C_KEEP.match(m.group(0)))
    if "//" in text:
        lines = text.split("\n")
        script = bool(JS_WORDS.search(text))
        for no, t in c_comments(text, js=True):
            if not t.startswith("//"):
                continue
            before = lines[no - 1][: lines[no - 1].rindex(t)]
            if re.search(r"\w:$", before):
                continue
            if script or JS_BEFORE_NOTE.search(before) or (not before.strip() and JS_LINE.search(text)):
                found.append(t)
    if "<!--" in text:
        found.extend(t for t in re.findall(r"<!--.*?-->", text, re.S) if not HTML_KEEP.fullmatch(t))
    return found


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
    if path not in CHECK_INPUTS:
        for line, text in _strings(tree):
            found.extend((line, t) for t in string_comments(text))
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
        return kotlin_comments(src)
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
    if path.endswith((".properties", ".pro")):
        return property_comments(src, shrinker=path.endswith(".pro"))
    if path.endswith((".sh", ".toml", ".conf", ".cfg", ".ini")) or IMAGE_FILE.fullmatch(name):
        return hash_comments(src)
    return []
