from __future__ import annotations

from typing import Any


def without_rows(changes: list[dict[str, Any]]) -> list[dict[str, Any]]:
    out = []
    for change in changes:
        left = dict(change)
        if left["action"] != "add":
            row = left.pop("relation_id", None)
            assert type(row) is int, f"no row named: {change}"
        if left["action"] in ("remove", "set_quantity"):
            seen = left.pop("seen", None)
            assert type(seen) is int, f"no count seen: {change}"
        out.append(left)
    return out
