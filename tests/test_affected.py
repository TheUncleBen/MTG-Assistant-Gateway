from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from . import affected, reach

APP = "src/mtg_gateway/app.py"
THEME = "src/mtg_gateway/theme.py"
SOURCES = {
    THEME: """import re
COLOR = "red"
CSS = "a{color:" + COLOR + "}"


def style():
    return CSS


def badge(n):
    return str(n)


class Box:
    pad = 2

    def draw(self):
        return self.pad


register(badge)
""",
    APP: """from .theme import style


def create_app():
    def home():
        return style()

    def late():
        return 1

    return home, late
""",
    "tests/conftest.py": "from mtg_gateway.app import create_app\n",
    "tests/helper.py": "from pathlib import Path\n",
    "tests/test_home.py": "from .helper import x\n",
    "tests/test_badge.py": "x = 1\n",
    "tests/test_box.py": "x = 1\n",
    "tests/test_docs.py": "x = 1\n",
    "tests/test_bash.py": "x = 1\n",
}
SEEN = {
    "tests/test_home.py": {
        "ran": [f"{APP}:create_app", f"{APP}:create_app.<locals>.home", f"{THEME}:style"],
        "read": ["src/mtg_gateway/static/topbar.js"],
    },
    "tests/test_badge.py": {"ran": [f"{APP}:create_app", f"{THEME}:badge"]},
    "tests/test_box.py": {"ran": [f"{THEME}:Box.draw"]},
    "tests/test_docs.py": {"read": ["docs/USING.md"], "listed": ["docs"]},
    "tests/test_bash.py": {"started": ["bash"]},
    "import tests/helper.py": {"read": ["tests/fixtures/deck.csv"]},
}


@pytest.fixture
def tests() -> affected.Tests:
    return affected.Tests(SEEN, sources=dict(SOURCES))


def _hit(tests: affected.Tests, path: str, line: str = "", old: str | None = "") -> set[str]:
    c = affected.Change(path, old=old, new="")
    if path in SOURCES:
        c.old = c.new = SOURCES[path]
        c.new_lines = {n for n, t in enumerate(SOURCES[path].splitlines(), 1) if t.strip() == line}
        assert c.new_lines
    why, _ = affected.affected([c], tests)
    assert "tests/test_bash.py" in why, "a test that starts another program is always in"
    return {Path(t).stem.removeprefix("test_") for t in why} - {"bash"}


def test_a_function_brings_the_tests_that_ran_it(tests: affected.Tests) -> None:
    assert _hit(tests, THEME, "return str(n)") == {"badge"}
    assert _hit(tests, THEME, "return self.pad") == {"box"}
    assert _hit(tests, APP, "return style()") == {"home"}


def test_a_name_brings_the_tests_of_everything_that_uses_it(tests: affected.Tests) -> None:
    assert _hit(tests, THEME, 'COLOR = "red"') == {"home"}
    assert _hit(tests, THEME, "pad = 2") == {"box"}


def test_a_function_no_test_ran_brings_the_tests_around_it(tests: affected.Tests) -> None:
    assert _hit(tests, APP, "return 1") == {"home", "badge"}


def test_a_file_brings_the_tests_that_read_it(tests: affected.Tests) -> None:
    assert _hit(tests, "src/mtg_gateway/static/topbar.js") == {"home"}
    assert _hit(tests, "docs/USING.md") == {"docs"}
    assert _hit(tests, "tests/fixtures/deck.csv") == {"home"}
    assert _hit(tests, "tests/helper.py", "from pathlib import Path") == {"home"}
    assert _hit(tests, "tests/test_box.py", "x = 1") == {"box"}


def test_a_new_file_brings_the_tests_that_list_its_folder(tests: affected.Tests) -> None:
    assert _hit(tests, "docs/NEW.md", old=None) == {"docs"}
    assert _hit(tests, "docs/OTHER.md") == set()


def test_what_it_cannot_tell_brings_every_test(tests: affected.Tests) -> None:
    every = {"home", "badge", "box", "docs"}
    assert _hit(tests, THEME, "register(badge)") == every
    assert _hit(tests, "tests/conftest.py", "from mtg_gateway.app import create_app") == every
    assert _hit(tests, "constraints.txt") == every


def test_a_test_without_a_record_is_always_in() -> None:
    seen = {k: v for k, v in SEEN.items() if k != "tests/test_box.py"}
    fresh = affected.Tests(seen, sources=dict(SOURCES))
    assert _hit(fresh, "docs/USING.md") == {"docs", "box"}


def test_the_changes_come_from_git(tmp_path: Path) -> None:
    def git(*args: str) -> None:
        subprocess.run(
            ["git", "-c", "user.name=t", "-c", "user.email=t@example.com", *args],
            cwd=tmp_path,
            check=True,
            capture_output=True,
        )

    git("init", "-q")
    (tmp_path / "a.py").write_text("x = 1\n\n\ndef f():\n    return 1\n")
    (tmp_path / "gone.md").write_text("a\n")
    git("add", ".")
    git("commit", "-qm", "one")
    (tmp_path / "a.py").write_text("x = 1\n\n\ndef f():\n    return 2\n")
    (tmp_path / "gone.md").unlink()
    (tmp_path / "new b.py").write_text("y = 1\n")
    got = {c.path: c for c in affected.changes("HEAD", root=tmp_path)}
    assert set(got) == {"a.py", "gone.md", "new b.py"}
    assert affected.touched(got["a.py"].new, got["a.py"].new_lines) == {("f", "function")}
    assert got["gone.md"].new is None and got["gone.md"].old == ""
    assert got["new b.py"].old is None and got["new b.py"].new_lines == {1}


def test_the_record_survives_the_log() -> None:
    raw, key = reach.pack_with_key([SEEN])
    log = "\n".join(f"2026-12-24T05:54:44Z {line}" for line in reach.lines(raw, key))
    want = {who: {k: sorted(v) for k, v in kinds.items()} for who, kinds in SEEN.items()}
    assert reach.from_logs([log, "no record here"]) == want


def test_a_cut_record_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(reach, "WIDTH", 40)
    raw, key = reach.pack_with_key([SEEN])
    lines = list(reach.lines(raw, key))
    assert len(lines) > 2
    with pytest.raises(SystemExit, match="cut"):
        reach.from_logs(["\n".join(lines[:-1])])
