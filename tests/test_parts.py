from __future__ import annotations

import random

import pytest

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


LONG = {
    "tests/test_long.py::test_a": 1337.0,
    **{f"tests/test_long.py::test_{n}": 1000.0 - 60 * n for n in range(11)},
    "tests/test_long.py::test_z": 1.0,
}


def test_few_long_tests_end_together() -> None:
    for names in (list(LONG), list(LONG)[:7], list(LONG)[:8]):
        cost = {i: LONG[i] for i in names}
        order = parts.slowest_first(names, {"": 1.0, **cost}, 4)
        assert sorted(order) == sorted(names)
        took = parts.ends(order, cost, 4)[0]
        assert took < 1.12 * max(max(cost.values()), sum(cost.values()) / 4), (len(names), took)


def test_many_long_tests_are_ordered_at_once(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = []
    real = parts.ends
    monkeypatch.setattr(parts, "ends", lambda *a: calls.append(1) or real(*a))
    ids = [f"tests/test_long.py::test_{n}" for n in range(300)]
    got = parts.slowest_first(ids, {i: 4.0 + n % 37 for n, i in enumerate(ids)}, 4)
    assert sorted(got) == sorted(ids)
    assert len(calls) < 10_000


def test_the_two_longest_page_checks_do_not_share_a_worker() -> None:
    page = {i: s for i, s in parts.load().items() if "test_ui_matrix_browser" in i}
    assert page
    for ids in parts.split(sorted(page), 8, page):
        order = parts.slowest_first(ids, page, 4)
        fair = max(max(page[i] for i in ids), sum(page[i] for i in ids) / 4)
        assert parts.ends(order, page, 4)[0] < 1.3 * fair


class _Node:
    shutting_down = False

    def __init__(self, name: str) -> None:
        self.gateway = self
        self.id = name
        self.held: list[int] = []

    def send_runtest_some(self, indices: list[int]) -> None:
        self.held += indices

    def shutdown(self) -> None:
        self.shutting_down = True


def test_the_end_is_the_one_the_runner_reaches() -> None:
    from xdist.scheduler.load import LoadScheduling

    class Options:
        maxschedchunk = 1

        def getvalue(self, name: str) -> object:
            return [f"4*{name}"] if name == "tx" else 1

        def getoption(self, name: str) -> object:
            return self.getvalue(name)

    names = list(LONG)
    for ids in (names, names[:7], names[:8]):
        sched = LoadScheduling(Options(), None)
        sched.numnodes = 4
        nodes = [_Node(f"gw{n}") for n in range(4)]
        for node in nodes:
            sched.add_node(node)
            sched.add_node_collection(node, ids)
        sched.schedule()
        now = {node: 0.0 for node in nodes}
        while any(node.held for node in nodes):
            node = min((n for n in nodes if n.held), key=lambda n: now[n] + LONG[ids[n.held[0]]])
            i = node.held.pop(0)
            now[node] += LONG[ids[i]]
            sched.mark_test_complete(node, i, LONG[ids[i]])
        assert sorted(now.values(), reverse=True) == pytest.approx(parts.ends(ids, LONG, 4))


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
