"""IR-50 (0.7.48 loop pass 3, F1): every browser check measures the finished page.

Playwright's "networkidle" (and a bare ``goto``/``reload``, which waits for "load") can return on a
page that is not the finished one: on a starved runner the document was still loading, and a page
still being read from Archidekt comes first as its "being read" frame, which loads the finished
page again. The UI matrix then measured a title before site.css applied (32 px for 28) and CI
needed a re-run. So the tests open, reload and step back to pages only through tests/waits.py
(``open_page``, ``reload_page``, ``back_page``, ``page_ready``). A load that is early on purpose
says so with ``wait_until="commit"`` or ``"domcontentloaded"`` (a test of the first frame, a
held request). about:blank and data: pages have nothing to finish.

tests/e2e drives a deployed stack through Playwright's async API (its own waits on the stack's
answers) and is not covered here.
"""

from __future__ import annotations

import re
from pathlib import Path

TESTS = Path(__file__).resolve().parent
IDLE = re.compile(r"""(?:wait_until\s*=\s*|wait_for_load_state\(\s*)["']networkidle["']""")
LOAD = re.compile(r"\b(?!d\.)([A-Za-z_][\w.]*(?:\[[^\]]*\])?)\.(goto|reload|go_back)\(")
EARLY = re.compile(r"""wait_until\s*=\s*["'](?:commit|domcontentloaded)["']""")


def _call(text: str, start: int) -> str:
    """The call's text from its "(" to the matching ")" (strings do not hold parentheses here)."""
    depth = 0
    for j in range(start, len(text)):
        depth += {"(": 1, ")": -1}.get(text[j], 0)
        if depth == 0:
            return text[start : j + 1]
    return text[start:]


def offenders(root: Path = TESTS) -> list[str]:
    found = []
    for path in sorted(root.rglob("*.py")):
        if path.name == "waits.py" or path.resolve() == Path(__file__).resolve() or "e2e" in path.parts:
            continue
        text = path.read_text(encoding="utf-8")
        lines = text.splitlines()

        def where(i: int, text: str = text, lines: list[str] = lines, path: Path = path) -> str:
            n = text.count("\n", 0, i)
            return f"{path.relative_to(root.parent)}:{n + 1}: {lines[n].strip()}"

        for m in IDLE.finditer(text):
            if not lines[text.count("\n", 0, m.start())].lstrip().startswith("#"):
                found.append(where(m.start()))
        for m in LOAD.finditer(text):
            line = lines[text.count("\n", 0, m.start())]
            head = line[: line.find(m.group(0))] if m.group(0) in line else ""
            if line.lstrip().startswith("#") or "def " in head or "await " in head:
                continue
            call = _call(text, m.end() - 1)
            if EARLY.search(call) or "about:blank" in call or re.match(r"""\(\s*f?["']data:""", call):
                continue
            if m.group(2) == "go_back" and "wait_until" not in call:
                continue  # a history step the test waits on itself (tests/waits.py history_step)
            found.append(where(m.start()))
    return found


def test_every_page_load_in_the_tests_waits_for_the_finished_page() -> None:
    found = offenders()
    assert not found, (
        "open, reload or step back through tests/waits.py (open_page, reload_page, back_page, "
        "page_ready), or say the load is early on purpose (wait_until commit or "
        "domcontentloaded):\n" + "\n".join(found)
    )


def test_the_rule_sees_each_kind_of_wait(tmp_path: Path) -> None:
    (tmp_path / "test_x.py").write_text(
        'page.goto(url, wait_until="networkidle")\n'
        "page.goto(url)\n"
        'page.reload(wait_until="load")\n'
        'page.wait_for_load_state("networkidle")\n'
        'with page.expect_navigation(wait_until="networkidle"):\n'
        "    pass\n"
        'page.go_back(wait_until="networkidle")\n'
        'page.goto(url, wait_until="commit")\n'
        'page.goto("about:blank")\n'
        "open_page(page, url)\n"
        "d.goto('/decks')\n",
        encoding="utf-8",
    )
    got = [line.split(": ", 1)[1] for line in offenders(tmp_path)]
    assert got == [
        'page.goto(url, wait_until="networkidle")',
        'page.wait_for_load_state("networkidle")',
        'with page.expect_navigation(wait_until="networkidle"):',
        'page.go_back(wait_until="networkidle")',
        'page.goto(url, wait_until="networkidle")',
        "page.goto(url)",
        'page.reload(wait_until="load")',
        'page.go_back(wait_until="networkidle")',
    ], got
