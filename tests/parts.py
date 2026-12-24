from __future__ import annotations

import hashlib
import heapq
import json
import re
import sys
from collections import defaultdict
from collections.abc import Iterable
from pathlib import Path

TIMES = Path(__file__).with_name("test_times.json")
SLOW = 1.0
LINE = re.compile(r"(?:^|\s)(\d+\.\d+)s (setup|call|teardown)\s+(tests/\S+\.py::.+?)\s*$")


def load(path: Path = TIMES) -> dict[str, float]:
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}


def seconds(ids: Iterable[str], times: dict[str, float]) -> dict[str, float]:
    rest = times.get("", 0.1)
    return {i: times.get(i, rest) for i in ids}


def split(ids: list[str], parts: int, times: dict[str, float]) -> list[list[str]]:
    cost = seconds(ids, times)
    at = {i: n for n, i in enumerate(ids)}
    bins = [(0.0, p) for p in range(parts)]
    out: list[list[str]] = [[] for _ in range(parts)]
    for i in sorted(ids, key=lambda i: (-cost[i], at[i])):
        total, p = heapq.heappop(bins)
        out[p].append(i)
        heapq.heappush(bins, (total + cost[i], p))
    return [sorted(b, key=at.__getitem__) for b in out]


def slowest_first(ids: list[str], times: dict[str, float], workers: int = 1) -> list[str]:
    cost = seconds(ids, times)
    slow = sorted((i for i in ids if cost[i] >= SLOW), key=lambda i: -cost[i])
    held = set(slow)
    rest = [i for i in ids if i not in held]
    if workers < 2 or len(rest) < workers or len(slow) < workers:
        return slow + rest
    head = [i for pair in zip(slow[:workers], rest[:workers], strict=True) for i in pair]
    return head + slow[workers:] + rest[workers:]


def digest(ids: Iterable[str]) -> str:
    return hashlib.sha256("\n".join(sorted(ids)).encode()).hexdigest()[:12]


def learn(logs: Iterable[str]) -> dict[str, float]:
    spent: dict[str, float] = defaultdict(float)
    for text in logs:
        for line in text.splitlines():
            m = LINE.search(line)
            if m:
                spent[m.group(3)] += float(m.group(1))
    known = {i: round(s, 1) for i, s in sorted(spent.items()) if s >= SLOW}
    small = [s for s in spent.values() if s < SLOW]
    return {"": round(sum(small) / len(small), 2) if small else 0.1, **known}


def main(argv: list[str] | None = None) -> int:
    logs = [Path(a).read_text(encoding="utf-8", errors="replace") for a in (argv or sys.argv[1:])]
    if not logs:
        raise SystemExit("python -m tests.parts LOG...: the logs of the test parts of one GitHub run")
    times = learn(logs)
    if len(times) < 2:
        raise SystemExit("no test times in these logs")
    TIMES.write_text(json.dumps(times, indent=0, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"{len(times) - 1} tests of {SLOW:.0f} s or more, {sum(times.values()):.0f} s -> {TIMES}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
