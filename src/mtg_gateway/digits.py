from __future__ import annotations

MAX_DIGITS = 4000


def is_digits(text: object, *, most: int = MAX_DIGITS) -> bool:
    return isinstance(text, (str, bytes)) and 0 < len(text) <= most and text.isascii() and text.isdigit()
