from __future__ import annotations

import re
from pathlib import Path

TESTS = Path(__file__).resolve().parent
WAIT = re.compile(r"\b(?:wait_for_timeout|time\.sleep)\(")


def unexplained_waits(root: Path = TESTS, allowed: list[tuple[str, str, str]] | None = None) -> list[str]:
    from tests.fixed_waits import FIXED_WAITS

    pool: dict[tuple[str, str], list[str]] = {}
    for path, code, reason in FIXED_WAITS if allowed is None else allowed:
        pool.setdefault((path, code), []).append(reason)
    found = []
    for path in sorted(root.rglob("*.py")):
        if path.resolve() == Path(__file__).resolve() or path.name == "fixed_waits.py":
            continue
        name = str(path.relative_to(root.parent))
        for i, line in enumerate(path.read_text(encoding="utf-8").splitlines()):
            if not WAIT.search(line):
                continue
            reasons = pool.get((name, line.strip()))
            if reasons:
                reasons.pop(0)
                continue
            found.append(f"{name}:{i + 1}: {line.strip()}")
    found.extend(
        f"{path}: {code}: no such wait any more" for (path, code), left in pool.items() for _ in left
    )
    return found


def test_no_fixed_wait_without_a_reason() -> None:
    found = unexplained_waits()
    assert not found, (
        "fixed waits not in tests/fixed_waits.py with the reason the time itself is the point; "
        "wait on the real condition instead:\n" + "\n".join(found)
    )


def test_every_listed_wait_gives_a_reason() -> None:
    from tests.fixed_waits import FIXED_WAITS

    assert all(len(reason.split()) >= 3 for _path, _code, reason in FIXED_WAITS)


def test_the_scan_sees_a_wait_and_its_entry(tmp_path: Path) -> None:
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "test_x.py").write_text(
        "page.wait_for_timeout(300)\npage.wait_for_timeout(300)\ntime.sleep(1)\n", encoding="utf-8"
    )
    allowed = [
        ("tests/test_x.py", "page.wait_for_timeout(300)", "proves no request goes out within the debounce"),
        ("tests/test_x.py", "time.sleep(2)", "a wait the file no longer has"),
    ]
    found = unexplained_waits(tmp_path / "tests", allowed)
    assert [f.split(": ", 1)[1] for f in found] == [
        "page.wait_for_timeout(300)",
        "time.sleep(1)",
        "time.sleep(2): no such wait any more",
    ]


BARE_SIDEWAYS = re.compile(
    r'^\s*(?:\w+ = |.*page\.evaluate\(\s*)"(?:\(\) => )?document\.documentElement\.scrollWidth - '
    r'document\.documentElement\.clientWidth"'
)


def test_sideways_scroll_is_measured_once_the_page_has_settled() -> None:
    found = []
    for path in sorted(TESTS.glob("test_*.py")):
        for i, line in enumerate(path.read_text(encoding="utf-8").splitlines()):
            if BARE_SIDEWAYS.search(line):
                found.append(f"{path.name}:{i + 1}: {line.strip()}")
    assert not found, "measure sideways scrolling with waits.sideways(page):\n" + "\n".join(found)
