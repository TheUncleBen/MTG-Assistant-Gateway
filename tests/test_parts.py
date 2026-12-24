from __future__ import annotations

import random

from . import parts


def _suite(n: int = 7123) -> tuple[list[str], dict[str, float]]:
    rnd = random.Random(7)
    ids = [f"tests/test_{i % 460}.py::test_{i}" for i in range(n)]
    slow = {i: round(rnd.expovariate(1 / 8) + 3, 1) for i in rnd.sample(ids, 1500)}
    return ids, {"": 0.4, "tests/test_gone.py::test_gone": 90.0, **slow}


def test_the_parts_together_hold_each_test_once() -> None:
    ids, times = _suite()
    for known in (times, {}):
        got = parts.split(ids, 8, known)
        assert len(got) == 8
        assert sorted(i for p in got for i in p) == sorted(ids)


def test_the_parts_take_the_same_time() -> None:
    ids, times = _suite()
    cost = parts.seconds(ids, times)
    spent = [sum(cost[i] for i in p) for p in parts.split(ids, 8, times)]
    assert max(spent) - min(spent) <= max(cost.values())
    assert max(spent) < 1.01 * sum(spent) / 8


def test_the_split_is_the_same_on_every_machine() -> None:
    ids, times = _suite()
    assert parts.split(ids, 8, times) == parts.split(list(ids), 8, dict(reversed(times.items())))
    assert parts.digest(ids) == parts.digest(reversed(ids)) != parts.digest(ids[1:])


def test_the_slowest_tests_start_first() -> None:
    ids, times = _suite()
    one = parts.slowest_first(ids, times)
    assert sorted(one) == sorted(ids)
    slow = [times[i] for i in one if i in times]
    assert slow == sorted(slow, reverse=True) and all(i in times for i in one[: len(slow)])
    four = parts.slowest_first(ids, times, 4)
    assert sorted(four) == sorted(ids)
    assert four[0:8:2] == one[:4] and not any(i in times for i in four[1:8:2])


def test_the_times_come_from_the_logs() -> None:
    log = """2026-12-24T05:54:44Z 5.00s call     tests/test_a.py::test_x[a b]
2026-12-24T05:54:44Z 1.50s setup    tests/test_a.py::test_x[a b]
2026-12-24T05:54:44Z 0.30s call     tests/test_a.py::test_y
2026-12-24T05:54:44Z 1 failed in 863.81s"""
    assert parts.learn([log]) == {"": 0.3, "tests/test_a.py::test_x[a b]": 6.5}


def test_the_kept_times_name_tests_of_this_suite() -> None:
    from pathlib import Path

    times = parts.load()
    root = Path(__file__).resolve().parent.parent
    known = [i for i in times if i]
    assert times[""] > 0 and len(known) > 500
    here = [i for i in known if (root / i.split("::")[0]).exists()]
    assert len(here) > 0.8 * len(known)
