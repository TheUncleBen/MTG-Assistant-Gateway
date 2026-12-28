from __future__ import annotations

import json
import math
import re
from collections.abc import Callable
from typing import Any

_LONG_FLOAT = re.compile(r'(?<![\w.])(?<!\d:)-?\d+\.\d{5,}(?:[eE][-+]?\d+)?(?!\w|\.(?!\s|\Z)|\\*"\s*:)')
_LONG_TAIL = re.compile(r"\.\d{5}")
_GROUPED = re.compile(r"\d[, '\u2019\u00a0\u2009\u202f]\Z")


def tidy_float(value: float) -> float:
    if not math.isfinite(value) or value == 0:
        return value
    decimals = max(2, 2 - math.floor(math.log10(abs(value))))
    return round(value, decimals)


def _long(value: float) -> bool:
    text = repr(value)
    return "." in text and len(text.split(".", 1)[1].split("e", 1)[0]) >= 5


def _walk(value: Any, text: Callable[[str], str] | None) -> Any:
    if isinstance(value, bool):
        return value
    if isinstance(value, float):
        return tidy_float(value) if _long(value) else value
    if isinstance(value, str):
        return text(value) if text else value
    if isinstance(value, dict):
        return {k: _walk(v, text) for k, v in value.items()}
    if isinstance(value, list):
        return [_walk(v, text) for v in value]
    return value


def tidy_value(value: Any) -> Any:
    return _walk(value, None)


def tidy_written(value: Any) -> Any:
    return _walk(value, tidy_text)


def _shorter(found: re.Match[str]) -> str:
    text = found.group(0)
    whole = text.lstrip("-").split(".", 1)[0]
    short = repr(tidy_float(float(text)))
    if len(whole) > 1 and whole.startswith("0"):
        return text
    if "inf" in short or ("e" in short and "e" not in text.lower()):
        return text
    grouped = _GROUPED.search(found.string, max(0, found.start() - 2), found.start())
    longer = len(short.split(".", 1)[0]) > len(whole)
    return text if grouped and longer else short


def _each_name_once(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    once = dict(pairs)
    if len(once) != len(pairs):
        raise ValueError("a name comes twice")
    return once


def _tidy_json(text: str, tidy: Callable[[Any], Any]) -> str | None:
    if text.lstrip()[:1] not in ("{", "["):
        return None
    try:
        tidied = tidy(json.loads(text, object_pairs_hook=_each_name_once))
        layout = {"indent": 2} if "\n" in text else {"separators": (",", ":")}
        written = json.dumps(tidied, ensure_ascii=False, allow_nan=False, **layout)
        written.encode()
        return written
    except (ValueError, RecursionError):
        return None


def tidy_json(text: str) -> str:
    if not _LONG_TAIL.search(text):
        return text
    written = _tidy_json(text, tidy_value)
    return text if written is None else written


def tidy_text(text: str) -> str:
    if not _LONG_TAIL.search(text):
        return text
    written = _tidy_json(text, tidy_written)
    return _LONG_FLOAT.sub(_shorter, text) if written is None else written


__all__ = ["tidy_float", "tidy_json", "tidy_text", "tidy_value", "tidy_written"]
