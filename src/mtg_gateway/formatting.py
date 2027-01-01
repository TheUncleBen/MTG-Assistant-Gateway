from __future__ import annotations

import difflib
import html
import json
import re
from typing import Any
from urllib.parse import urlsplit

from .archidekt import _plain_insert, _quill_ops, rich_text

_TOKEN = re.compile(r"\w+|\s|[^\w\s]")


def _tokens(text: str) -> list[str]:
    return _TOKEN.findall(text)


def _starts(tokens: list[str]) -> list[int]:
    out = [0]
    for t in tokens:
        out.append(out[-1] + len(t))
    return out


def is_formatted(value: Any) -> bool:
    ops = _quill_ops(value)
    return ops is not None and not all(_plain_insert(op) for op in ops)


def embeds(value: Any) -> int:
    return sum(
        1 for op in _quill_ops(value) or [] if isinstance(op, dict) and not isinstance(op.get("insert"), str)
    )


def _length(op: dict[str, Any]) -> int:
    insert = op.get("insert")
    if isinstance(insert, str):
        return len(insert)
    if isinstance(insert, dict) and isinstance(insert.get("card-link"), str):
        return len(insert["card-link"])
    return 0


def _push(out: list[dict[str, Any]], insert: Any, attributes: Any = None) -> None:
    if isinstance(insert, str) and not insert:
        return
    op: dict[str, Any] = {"insert": insert}
    if attributes:
        op["attributes"] = attributes
    if out and isinstance(insert, str) and isinstance(out[-1].get("insert"), str):
        if (out[-1].get("attributes") or None) == (attributes or None):
            out[-1]["insert"] += insert
            return
    out.append(op)


_MAX_PAIRS = 400_000


def _pieces(value: Any) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for op in _quill_ops(value) or [{"insert": rich_text(value)}]:
        if isinstance(op, dict):
            _push(out, op.get("insert"), op.get("attributes"))
    if out and _plain_insert(out[-1]):
        _push(out, out.pop()["insert"].rstrip())
    return out


def same_description(a: Any, b: Any) -> bool:
    return _pieces(a) == _pieces(b)


def _opcodes(a: list[str], b: list[str]) -> list[tuple[str, int, int, int, int]]:
    head = 0
    while head < len(a) and head < len(b) and a[head] == b[head]:
        head += 1
    tail = 0
    while tail < len(a) - head and tail < len(b) - head and a[-1 - tail] == b[-1 - tail]:
        tail += 1
    out: list[tuple[str, int, int, int, int]] = []
    if head:
        out.append(("equal", 0, head, 0, head))
    a_mid, b_mid = a[head : len(a) - tail], b[head : len(b) - tail]
    for tag, i1, i2, j1, j2 in _middle(a_mid, b_mid):
        out.append((tag, i1 + head, i2 + head, j1 + head, j2 + head))
    if tail:
        out.append(("equal", len(a) - tail, len(a), len(b) - tail, len(b)))
    return _whole_changes(out, a)


def _whole_changes(
    ops: list[tuple[str, int, int, int, int]], a: list[str]
) -> list[tuple[str, int, int, int, int]]:
    out: list[tuple[str, int, int, int, int]] = []
    for op in ops:
        if (
            len(out) >= 2
            and op[0] != "equal"
            and out[-1][0] == "equal"
            and out[-2][0] != "equal"
            and all(not t.strip() for t in a[out[-1][1] : out[-1][2]])
        ):
            out.pop()
            first = out.pop()
            out.append(("replace", first[1], op[2], first[3], op[4]))
            continue
        if out and op[0] != "equal" and out[-1][0] != "equal":
            first = out.pop()
            out.append(("replace", first[1], op[2], first[3], op[4]))
            continue
        out.append(op)
    return out


def _lines(tokens: list[str]) -> list[tuple[int, int]]:
    spans, start = [], 0
    for i, t in enumerate(tokens):
        if t == "\n":
            spans.append((start, i + 1))
            start = i + 1
    if start < len(tokens):
        spans.append((start, len(tokens)))
    return spans


def _middle(a: list[str], b: list[str]) -> list[tuple[str, int, int, int, int]]:
    if not a and not b:
        return []
    if not a or not b:
        return [("delete" if a else "insert", 0, len(a), 0, len(b))]
    if len(a) * len(b) <= _MAX_PAIRS:
        return difflib.SequenceMatcher(None, a, b, autojunk=False).get_opcodes()
    a_lines, b_lines = _lines(a), _lines(b)
    a_keys = ["".join(a[s:e]) for s, e in a_lines]
    b_keys = ["".join(b[s:e]) for s, e in b_lines]
    out: list[tuple[str, int, int, int, int]] = []
    for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(None, a_keys, b_keys, autojunk=False).get_opcodes():
        a1 = a_lines[i1][0] if i1 < len(a_lines) else len(a)
        a2 = a_lines[i2 - 1][1] if i2 > i1 else a1
        b1 = b_lines[j1][0] if j1 < len(b_lines) else len(b)
        b2 = b_lines[j2 - 1][1] if j2 > j1 else b1
        if tag == "replace" and (a2 - a1) * (b2 - b1) <= _MAX_PAIRS:
            matcher = difflib.SequenceMatcher(None, a[a1:a2], b[b1:b2], autojunk=False)
            out.extend((t, x1 + a1, x2 + a1, y1 + b1, y2 + b1) for t, x1, x2, y1, y2 in matcher.get_opcodes())
        else:
            out.append((tag, a1, a2, b1, b2))
    return out


def keep_formatting(old: Any, new_text: str) -> tuple[str, int] | None:
    ops = _quill_ops(old)
    if ops is None or not new_text or all(_plain_insert(op) for op in ops):
        return None
    if not all(isinstance(op, dict) and "insert" in op and set(op) <= {"insert", "attributes"} for op in ops):
        return None
    pieces: list[tuple[int, int, dict[str, Any]]] = []
    pos = 0
    for op in ops:
        n = _length(op)
        pieces.append((pos, pos + n, op))
        pos += n
    old_full = rich_text(old) + "\n"
    if pos == len(old_full) - 1:
        pieces.append((pos, pos + 1, {"insert": "\n"}))
        pos += 1
    if pos != len(old_full):
        return None
    new_full = new_text + "\n"
    a_tok, b_tok = _tokens(old_full), _tokens(new_full)
    a_at, b_at = _starts(a_tok), _starts(b_tok)
    out: list[dict[str, Any]] = []
    gone: set[int] = set()
    for tag, i1, i2, j1, j2 in _opcodes(a_tok, b_tok):
        a, b = a_at[i1], a_at[i2]
        if tag == "equal":
            for s, e, op in pieces:
                if s == e:
                    if a <= s < b:
                        _push(out, op["insert"], op.get("attributes"))
                    continue
                if e <= a or s >= b:
                    continue
                insert = op["insert"]
                if isinstance(insert, str):
                    _push(out, insert[max(a, s) - s : min(b, e) - s], op.get("attributes"))
                elif a <= s and e <= b:
                    _push(out, insert, op.get("attributes"))
                else:
                    _push(out, insert["card-link"][max(a, s) - s : min(b, e) - s])
        else:
            for k, (s, e, op) in enumerate(pieces):
                if s == e and s == a:
                    _push(out, op["insert"], op.get("attributes"))
                elif (s == e and a < s < b) or (
                    s < e and s < b and e > a and not isinstance(op["insert"], str)
                ):
                    gone.add(k)
            _push(out, new_full[b_at[j1] : b_at[j2]])
    total = len(old_full)
    for s, e, op in pieces:
        if s == e == total:
            _push(out, op["insert"], op.get("attributes"))
    if not out or not isinstance(out[-1].get("insert"), str) or not out[-1]["insert"].endswith("\n"):
        _push(out, "\n")
    if all(_plain_insert(op) for op in out):
        return None
    doc = json.dumps({"ops": out}, ensure_ascii=False, separators=(",", ":"))
    if rich_text(doc) != new_text:
        return None
    return doc, len(gone)


def keeps_formatting(row: dict[str, Any]) -> bool:
    return any(
        isinstance(r, dict) and (r.get("after_doc") or r.get("formatting_lost"))
        for r in row.get("rows") or []
    )


def loses_formatting(row: dict[str, Any]) -> bool:
    return any(isinstance(r, dict) and r.get("formatting_lost") for r in row.get("rows") or [])


_INLINE = (("bold", "strong"), ("italic", "em"), ("underline", "u"), ("strike", "s"), ("code", "code"))


def _href(value: Any) -> str | None:
    url = str(value or "").strip()
    try:
        parts = urlsplit(url)
    except ValueError:
        return None
    return url if parts.scheme in ("http", "https") and parts.netloc else None


def _inline_html(insert: Any, attrs: dict[str, Any]) -> str:
    if isinstance(insert, dict):
        if isinstance(insert.get("card-link"), str):
            return f"<span class='qcard'>{html.escape(insert['card-link'])}</span>"
        return "<span class='qpic'>[picture]</span>"
    text = html.escape(str(insert))
    for key, tag in _INLINE:
        if attrs.get(key):
            text = f"<{tag}>{text}</{tag}>"
    link = attrs.get("link")
    if link:
        href = _href(link)
        host = urlsplit(href).netloc if href else str(link)
        if href:
            text = (
                f"<a href='{html.escape(href)}' rel='noopener noreferrer nofollow' target='_blank'>{text}</a>"
                f"<span class='qhost'> ({html.escape(host)})</span>"
            )
        else:
            text += f"<span class='qhost'> (link: {html.escape(host)})</span>"
    return text


def doc_html(value: Any) -> str:
    ops = _quill_ops(value)
    if ops is None:
        return "".join(f"<p>{html.escape(line) or '<br>'}</p>" for line in str(value or "").split("\n"))
    blocks: list[tuple[str, dict[str, Any]]] = []
    line = ""
    for op in ops:
        if not isinstance(op, dict):
            continue
        insert, attrs = op.get("insert"), op.get("attributes") or {}
        if not isinstance(attrs, dict):
            attrs = {}
        if isinstance(insert, str):
            parts = insert.split("\n")
            for i, part in enumerate(parts):
                if part:
                    line += _inline_html(part, attrs)
                if i < len(parts) - 1:
                    blocks.append((line, attrs))
                    line = ""
        elif insert is not None:
            line += _inline_html(insert, attrs)
    if line:
        blocks.append((line, {}))
    out: list[str] = []
    open_list = ""
    for content, attrs in blocks:
        kind = attrs.get("list")
        tag = "ol" if kind == "ordered" else "ul" if kind in ("bullet", "checked", "unchecked") else ""
        if tag != open_list:
            if open_list:
                out.append(f"</{open_list}>")
            if tag:
                out.append(f"<{tag}>")
            open_list = tag
        body = content or "<br>"
        if tag:
            out.append(f"<li>{body}</li>")
        elif attrs.get("header") in (1, 2, 3, 4, 5, 6):
            level = min(6, int(attrs["header"]) + 2)
            out.append(f"<h{level} class='qh'>{body}</h{level}>")
        elif attrs.get("blockquote"):
            out.append(f"<blockquote>{body}</blockquote>")
        elif attrs.get("code-block"):
            out.append(f"<pre>{body}</pre>")
        else:
            out.append(f"<p>{body}</p>")
    if open_list:
        out.append(f"</{open_list}>")
    return "".join(out)


DOC_CSS = """
.qdoc{border:1px solid var(--border);border-radius:var(--radius-panel);padding:.5rem .75rem;margin:.4rem 0;
  background:var(--surface);overflow-wrap:break-word;max-height:28rem;overflow:auto}
.qdoc p{margin:.2rem 0}
.qdoc ul,.qdoc ol{margin:.2rem 0;padding-left:1.4rem}
.qdoc blockquote{margin:.3rem 0;padding-left:.6rem;border-left:3px solid var(--border)}
.qdoc pre{white-space:pre-wrap;margin:.3rem 0}
.qdoc .qh{margin:.4rem 0 .2rem;font-size:1rem}
.qdoc .qhost{color:var(--text-muted);font-size:.85em}
.qdoc .qcard{text-decoration:underline dotted}
.qdoc .qpic{color:var(--text-muted);font-style:italic}
"""


_MARK = re.compile(
    r"(?P<url>(?i:https?)://[^\s*\[\]<>]+)"
    r"|\*\*(?P<bold>[^*\n]+?)\*\*"
    r"|(?<!\w)_(?P<italic>(?:[^_\n]|(?<=[^\W_])_(?=[^\W_]))+?)_(?!\w)"
    r"|\[(?P<ltext>[^\[\]\n]+?)\]\((?P<href>[^)\s]{1,2000}?)\)"
)


def _marked(text: str, attrs: dict[str, Any]) -> list[tuple[str, dict[str, Any]]]:
    out: list[tuple[str, dict[str, Any]]] = []
    pos = 0
    for m in _MARK.finditer(text):
        if m["url"]:
            continue
        if m["bold"]:
            words, more = m["bold"], {"bold": True}
        elif m["italic"]:
            words, more = m["italic"], {"italic": True}
        else:
            href = _href(m["href"])
            if not href:
                continue
            words, more = m["ltext"], {"link": href}
        out.append((text[pos : m.start()], attrs))
        out.extend(_marked(words, {**attrs, **more}))
        pos = m.end()
    out.append((text[pos:], attrs))
    return out


def marks_text(text: str) -> str:
    return "".join(words for words, _attrs in _marked(str(text or ""), {}))


def has_marks(text: str) -> bool:
    return any(attrs for _words, attrs in _marked(str(text or ""), {}))


def marks_doc(text: str) -> str | None:
    text = str(text or "")
    if not has_marks(text):
        return None
    out: list[dict[str, Any]] = []
    for words, attrs in _marked(text, {}):
        _push(out, words, attrs)
    if not out or not isinstance(out[-1].get("insert"), str) or not out[-1]["insert"].endswith("\n"):
        _push(out, "\n")
    doc = json.dumps({"ops": out}, ensure_ascii=False, separators=(",", ":"))
    return doc if rich_text(doc) == marks_text(text) else None
