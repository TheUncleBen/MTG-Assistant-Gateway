from __future__ import annotations

from collections.abc import Collection, Mapping
from typing import Any, NamedTuple

MISSING: Any = object()


class Merged(NamedTuple):
    values: dict[str, Any]
    clashes: list[str]
    changed: list[str]


def merge(
    known: Mapping[str, Any],
    wanted: Mapping[str, Any],
    stored: Mapping[str, Any],
    *,
    counts: Collection[str] = (),
) -> Merged:
    values = dict(stored)
    clashes: list[str] = []
    changed: list[str] = []
    for field in dict.fromkeys((*known, *wanted)):
        before = known.get(field, MISSING)
        want = wanted.get(field, MISSING)
        now = stored.get(field, MISSING)
        if want == before:
            continue
        if field in counts:
            numbers = [0 if n is MISSING or n is None else n for n in (now, want, before)]
            total = max(0, numbers[0] + numbers[1] - numbers[2])
            if total != numbers[0]:
                values[field] = total
                changed.append(field)
            continue
        if want == now:
            continue
        if now != before:
            clashes.append(field)
            continue
        if want is MISSING:
            values.pop(field, None)
        else:
            values[field] = want
        changed.append(field)
    return Merged(values, clashes, changed)


def put_back(
    was: Mapping[str, Any],
    made: Mapping[str, Any],
    stored: Mapping[str, Any],
    *,
    counts: Collection[str] = (),
) -> Merged:
    return merge(made, was, stored, counts=counts)
