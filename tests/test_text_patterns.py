from __future__ import annotations

import contextlib
import re
import time
from collections.abc import Callable
from pathlib import Path

import pytest

import mtg_gateway
from mtg_gateway import app, deck_stats, decklist, formatting, mana, mf_proxy
from mtg_gateway.scan import service

from .pattern_timing import (
    Found,
    long_sample,
    patterns_in,
    patterns_under,
    sample_parts,
    slow_text,
    unread_calls,
)

MAX_REASON = 2_000
MAX_PATH = 500

SRC = Path(mtg_gateway.__file__).parent
OWN_TEXT = "the gateway's own pages and settings"
SERVICE_TEXT = "answers of the research service, not what a member typed"
LINE = "a deck line of at most 300 characters"

SHORT: dict[tuple[str, str], tuple[int, str]] = {
    ("app.py", r"^(?P<msg>.*?)(?<!\s)\s*\[type="): (MAX_REASON, "one argument's reason, cut before"),
    ("app.py", r"\.(?:[a-z-]+\[[^\]]*\]|[A-Z]\w*)(?=\.|$)"): (
        MAX_PATH,
        "one argument's path, cut before",
    ),
    ("browse.py", r"^(?P<name>.*?)\s*\((?P<code>"): (300, "the name of a precon product"),
    ("decklist.py", r"\s+\*CMDR\*(?=\s|$)"): (decklist.MAX_LINE_CHARS, LINE),
    ("decklist.py", r"\{(.*?)\}"): (decklist.MAX_LINE_CHARS, LINE),
    ("decklist.py", r"^(\d+x?\s+)(.+?)((?:"): (decklist.MAX_LINE_CHARS, LINE),
    ("decklist.py", r"\s*\(\d+(?:\s+cards?)?\)$"): (decklist.MAX_LINE_CHARS, LINE),
    ("decklist.py", r"^\s*(?:(?P<sb>SB:)"): (decklist.MAX_LINE_CHARS, LINE),
    ("history_view.py", r"app: .+ \((.+)\)"): (200, "an app's name, cut when it connects"),
    ("history_view.py", r" \(.+\)$"): (200, "an app's name, cut when it connects"),
    ("pages.py", r"app: (.+) \((.+)\)"): (200, "an app's name, cut when it connects"),
    ("scan/scryfall.py", r"\s*//\s*"): (service.MAX_LINE, LINE),
    ("scan/service.py", r"^\s*(//|#|$)|^\s*(deck|"): (service.MAX_LINE, LINE),
    ("scan/service.py", r"\s*(\*(?:F|E|CMDR)\*|\^[^^]*\^)"): (service.MAX_LINE, LINE),
    ("scan/service.py", r"\s*\[([^\]]*)\]\s*$"): (service.MAX_LINE, LINE),
    ("scan/service.py", r"^\s*total\s*:?\s*\d+"): (service.MAX_LINE, LINE),
    ("scan/service.py", r"\s*\*[FE]\*$"): (service.MAX_LINE, LINE),
}
NOT_TYPED: dict[tuple[str, str], str] = {
    ("app_page.py", r"[A-Za-z][A-Za-z0-9_]*(\.[A-Za-z]"): OWN_TEXT,
    ("archidekt.py", r'<script id="__NEXT_DATA__"'): "one page of Archidekt's own site",
    ("cards.py", r"/\*.*?\*/"): OWN_TEXT,
    (
        "formatting.py",
        r"\*\*(?P<bold>",
    ): "one address is at most 2,000 characters; the comment marks test times it",
    ("guide.py", r"<[^>]+>"): OWN_TEXT,
    ("guide.py", r"<table><thead>"): OWN_TEXT,
    ("guide.py", r"<tr>(.*?)</tr>"): OWN_TEXT,
    ("guide.py", r"<th>(.*?)</th>"): OWN_TEXT,
    ("packages.py", r"\s*,\s*"): "runs of spaces are made one space before",
    ("report_view.py", ""): SERVICE_TEXT,
    ("reports.py", r"(.+?)( \(drawn \d+%\))(?:, |$)"): SERVICE_TEXT,
    ("setup_hub.py", r"\*\*(.+?)\*\*|`([^`]+)`|\[("): OWN_TEXT,
}
UNREAD = {("report_view.py", 3), ("reports.py", 1)}


def _short(found: Found) -> int | None:
    return next(
        (n for (f, start), (n, _) in SHORT.items() if f == found.file and _starts(found, start)), None
    )


def _starts(found: Found, start: str) -> bool:
    return found.pattern.startswith(start)


def _late(found: list[Found]) -> list[str]:
    out = []
    for one in found:
        if any(f == one.file and _starts(one, start) for f, start in NOT_TYPED):
            continue
        limit = _short(one)
        if slow_text(one, (limit,)) if limit else slow_text(one):
            out.append(f"{one.file}:{one.line} {one.pattern[:80]}")
    return out


def test_every_pattern_keeps_up_with_the_longest_text_it_is_given() -> None:
    assert _late(patterns_under(SRC)) == []


def test_the_pattern_check_reads_every_call() -> None:
    unread = [hit for p in sorted(SRC.rglob("*.py")) for hit in unread_calls(p.read_text("utf-8"), p.name)]
    assert {(name, sum(f == name for f, _ in unread)) for name, _ in unread} == UNREAD
    for p in sorted(SRC.rglob("*.py")):
        text = p.read_text("utf-8")
        assert "from re import" not in text and "import re as" not in text, p.name
    found = {(one.file, one.pattern) for one in patterns_under(SRC)}
    for name, start in (*SHORT, *NOT_TYPED):
        assert any(f == name and p.startswith(start) for f, p in found), (name, start)


def test_the_pattern_check_finds_a_planted_one() -> None:
    planted = (
        "import re\n"
        "GOOD = re.compile(r'^\\s*(\\d+)x? ([^\\n]+)$')\n"
        "SLOW = re.compile(r'note\\s*:?\\s*$')\n"
        "def f(t):\n    return re.sub(r'\\s*\\(old\\)', '', t)\n"
    )
    late = _late(list(patterns_in(planted, "planted.py")))
    assert [x.split(" ", 1)[0] for x in late] == ["planted.py:3", "planted.py:5"], late


def _validation(text: str) -> None:
    app._schema_problems(f"Error executing tool x: 1 validation error for y\n{text}\n  {text} [type=a]\n")
    app._schema_problems(f"Error executing tool x: 1 validation error for y\na\n  {text}]\n")
    app._schema_problems("Error executing tool x: 9 validation errors for y\n" + "a\n  b [type=c]\n" * 5_000)


def _scan(text: str) -> None:
    with contextlib.suppress(service.ScanError):
        service.parse_text(text)


def _names(text: str) -> None:
    from mcp import types

    said = types.CallToolResult(content=[types.TextContent(type="text", text=text)])
    mf_proxy._full_face_names(said, {"decklist": text})


ENTRANCES: dict[str, tuple[Callable[[str], object], tuple[str, ...], tuple[str, ...]]] = {
    "scan lines": (_scan, ("",), ("scan/service.py",)),
    "deck lines": (decklist.front_faces, ("", "1 a // "), ("decklist.py",)),
    "full names": (_names, ("", "1 a // "), ("decklist.py", "mf_proxy.py")),
    "comment marks": (formatting.has_marks, ("",), ("formatting.py",)),
    "comment as Archidekt keeps it": (formatting.marks_doc, ("",), ("formatting.py",)),
    "argument problems": (_validation, ("",), ("app.py",)),
}


@pytest.mark.parametrize("name", sorted(ENTRANCES))
def test_a_long_text_is_answered_at_once(name: str) -> None:
    run, leads, files = ENTRANCES[name]
    parts = {
        p for one in patterns_under(SRC) if one.file in files for p in sample_parts(one.pattern, one.flags)
    }
    for part in sorted(parts):
        for lead in leads:
            text = lead + long_sample(part, 40_000)
            took = []
            for _ in range(2):
                started = time.process_time()
                run(text)
                took.append(time.process_time() - started)
            assert min(took) < 0.5, (name, len(text), round(min(took), 2))


def test_long_lines_are_left_out_and_the_others_kept() -> None:
    long = "Deck" + "x" * service.MAX_LINE
    got = service.parse_text(f"2 Sol Ring\n{long}\nDeck:\n1 Opt")
    assert [i.name for i in got] == ["Sol Ring", "Opt"]


def test_shorter_patterns_read_the_same_words() -> None:
    assert decklist.front_faces("1 A // B (mid) 18 *F* [Creatures // x,Commander]") == (
        "1 A (mid) 18 *F* [Creatures // x,Commander]"
    )
    assert decklist.front_faces("1 A // B [x] \n2 C") == "1 A [x] \n2 C"
    assert mana._SYMBOL.findall("{2}{W/U}{X}") == ["2", "W/U", "X"]
    said = deck_stats._PARTNER_WITH_RE.search("Partner with Pir, Imaginative Rascal (When this)")
    assert said is not None and said.group(1).strip() == "Pir, Imaginative Rascal"
    assert formatting.has_marks("see [the deck](https://archidekt.com/decks/1)")
    assert not formatting.has_marks("see [the deck] (1)")


def test_a_reason_past_its_length_is_kept_short_and_not_taken_apart(monkeypatch) -> None:
    class Seen:
        def __init__(self) -> None:
            self.lengths: list[int] = []

        def match(self, text: str):
            self.lengths.append(len(text))
            return real.match(text)

    real, seen = app._REASON, Seen()
    monkeypatch.setattr(app, "_REASON", seen)
    for size in (50, MAX_REASON - 100, MAX_REASON + 100, 40_000):
        said = app._schema_problems(
            f"Error executing tool x: 1 validation error for y\na\n  {'b' * size} [type=missing]\n"
        )
        assert said and len(said) <= 1_500
    assert len(seen.lengths) == 2 and max(seen.lengths) <= MAX_REASON


def test_the_page_scripts_use_the_same_patterns() -> None:
    social = (SRC / "static" / "social.js").read_text("utf-8")
    pips = (SRC / "static" / "mana.js").read_text("utf-8")
    assert re.sub(r"\?P?<\w+>", "", formatting._MARK.pattern) in re.sub(r"\?<\w+>", "", social)
    assert pips.count(mana._SYMBOL.pattern) == pips.count("{([^") == 2


def test_a_long_note_line_is_not_listed_as_unread() -> None:
    unread: list[str] = []
    service.parse_text("// " + "n" * 400 + "\n# " + "n" * 400 + "\nx" + "n" * 400, unread)
    assert [u[:2] for u in unread] == ["xn"]
