from __future__ import annotations

import math
import re
from typing import Any

_LONG_FLOAT = re.compile(r'(?<![\w.])-?\d+\.\d{5,}(?:[eE][-+]?\d+)?(?![\w.]|\\*"\s*:)')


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


def tidy_text(text: str) -> str:
    if "." not in text:
        return text
    return _LONG_FLOAT.sub(lambda m: repr(tidy_float(float(m.group(0)))), text)


__all__ = ["tidy_float", "tidy_text", "tidy_value"]
