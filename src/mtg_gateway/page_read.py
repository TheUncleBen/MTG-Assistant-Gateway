from __future__ import annotations

import json
from collections.abc import Mapping
from typing import Any

from .decks import DeckError
from .theme import esc

FIELD = "seen"
SHOWN_NOW = "The page shows what is saved now: change it again if you still want to."
KEEP_TYPED = "What you typed is still here: save again to put it in place of that."


def field(values: Mapping[str, Any] | None) -> str:
    text = json.dumps(values) if values else ""
    return f"<input type='hidden' name='{FIELD}' value='{esc(text)}'>"


def read(data: Mapping[str, str]) -> dict[str, Any] | None:
    try:
        got = json.loads(data.get(FIELD) or "null")
    except ValueError:
        return None
    return got if isinstance(got, dict) else None


def same(a: Any, b: Any) -> bool:
    def plain(v: Any) -> str:
        return "" if v is None else str(v).replace("\r\n", "\n").strip()

    return plain(a) == plain(b)


def _now(value: Any) -> str:
    if isinstance(value, bool):
        return "on" if value else "off"
    text = " ".join(str(value if value is not None else "").split())
    return f"“{text[:80]}{'…' if text[80:] else ''}”" if text else "empty"


def merged(
    typed: Mapping[str, Any],
    seen: Mapping[str, Any] | None,
    now: Mapping[str, Any],
    words: Mapping[str, str],
    *,
    then: str = KEEP_TYPED,
) -> dict[str, Any]:
    out, clashes = dict(typed), []
    for key, word in words.items() if seen else ():
        if key not in typed or key not in seen or key not in now:
            continue
        if same(typed[key], seen[key]):
            out[key] = now[key]
        elif not same(now[key], seen[key]) and not same(now[key], typed[key]):
            clashes.append(f"{word} is now {_now(now[key])}")
    if clashes:
        raise DeckError(
            "invalid",
            f"Changed in another place after this page was opened: {', '.join(clashes)}. "
            f"Nothing was saved. {then}",
            now=dict(now),
        )
    return out
