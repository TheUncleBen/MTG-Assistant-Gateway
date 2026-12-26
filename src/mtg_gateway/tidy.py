from __future__ import annotations

import json
import math
import re
from typing import Any

_LONG_FLOAT = re.compile(r'(?<![\w.])-?\d+\.\d{5,}(?:[eE][-+]?\d+)?(?![\w.]|\\*"\s*:)')
_LONG_TAIL = re.compile(r"\.\d{5}")
_GROUPED = re.compile(r"\d,\Z")


def tidy_float(value: float) -> float:
    if not math.isfinite(value) or value == 0:
        return value
    decimals = max(2, 2 - math.floor(math.log10(abs(value))))
    return round(value, decimals)


def _long(value: float) -> bool:
    text = repr(value)
    return "." in text and len(text.split(".", 1)[1].split("e", 1)[0]) >= 5


def tidy_value(value: Any) -> Any:
    if isinstance(value, bool):
        return value
    if isinstance(value, float):
        return tidy_float(value) if _long(value) else value
    if isinstance(value, str):
        return tidy_text(value)
    if isinstance(value, dict):
        return {k: tidy_value(v) for k, v in value.items()}
    if isinstance(value, list):
        return [tidy_value(v) for v in value]
    return value


def _shorter(found: re.Match[str]) -> str:
    text = found.group(0)
    whole = text.lstrip("-").split(".", 1)[0]
    short = repr(tidy_float(float(text)))
    if len(whole) > 1 and whole.startswith("0"):
        return text
    if "inf" in short or ("e" in short and "e" not in text.lower()):
        return text
    grouped = len(whole) == 3 and _GROUPED.search(found.string, max(0, found.start() - 2), found.start())
    return text if grouped and short.startswith("1000.") else short


def _each_name_once(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    once = dict(pairs)
    if len(once) != len(pairs):
        raise ValueError("a name comes twice")
    return once


def tidy_text(text: str) -> str:
    if not _LONG_TAIL.search(text):
        return text
    if text.lstrip()[:1] in ("{", "["):
        try:
            tidied = tidy_value(json.loads(text, object_pairs_hook=_each_name_once))
            layout = {"indent": 2} if "\n" in text else {"separators": (",", ":")}
            written = json.dumps(tidied, ensure_ascii=False, allow_nan=False, **layout)
            written.encode()
            return written
        except (ValueError, RecursionError):
            pass
    return _LONG_FLOAT.sub(_shorter, text)


__all__ = ["tidy_float", "tidy_text", "tidy_value"]
