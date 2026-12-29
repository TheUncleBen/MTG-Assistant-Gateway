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

from . import pattern_reading
from .pattern_reading import (
    Found,
    long_sample,
    misfit,
    other_names,
    patterns_in,
    patterns_under,
    sample_parts,
    unread_calls,
)
from .script_patterns import Script, as_python, built_patterns, scripts_in, scripts_under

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
    ("cards.py", r"<style>.*?</style>"): OWN_TEXT,
    (
        "formatting.py",
        r"(?P<url>(?i:https?)",
    ): "one address is at most 2,000 characters; the comment marks test reads it",
    ("guide.py", r"<[^>]+>"): OWN_TEXT,
    ("guide.py", r"<a class='anchor'"): OWN_TEXT,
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


def _misfits(found: list[Found]) -> list[str]:
    out = []
    for one in found:
        if any(f == one.file and _starts(one, start) for f, start in NOT_TYPED):
            continue
        limit = _short(one)
        if misfit(one, (limit,)) if limit else misfit(one):
            out.append(f"{one.file}:{one.line} {one.pattern[:80]}")
    return out


def test_every_pattern_fits_the_text_it_reads() -> None:
    assert _misfits(patterns_under(SRC)) == []


def test_the_pattern_check_reads_every_call() -> None:
    unread = [hit for p in sorted(SRC.rglob("*.py")) for hit in unread_calls(p.read_text("utf-8"), p.name)]
    assert {(name, sum(f == name for f, _ in unread)) for name, _ in unread} == UNREAD
    for p in sorted(SRC.rglob("*.py")):
        assert other_names(p.read_text("utf-8")) == [], p.name
    found = {(one.file, one.pattern) for one in patterns_under(SRC)}
    for name, start in (*SHORT, *NOT_TYPED):
        assert any(f == name and p.startswith(start) for f, p in found), (name, start)


def test_a_pattern_call_under_another_name_is_found() -> None:
    planted = (
        "import os, re as r2\nfrom re import sub\nimport re\n_c = re.compile\n"
        "ok = re.compile('a')\nflag = re.I\n__import__('re')\nimportlib.import_module('re')\n"
    )
    assert other_names(planted) == [1, 2, 4, 7, 8]


def test_the_pattern_check_finds_a_planted_one() -> None:
    planted = (
        "import re\n"
        "GOOD = re.compile(r'^\\s*(\\d+)x? ([^\\n]+)$')\n"
        "BAD = re.compile(r'note\\s*:?\\s*$')\n"
        "def f(t):\n    return re.sub(r'\\s*\\(old\\)', '', t)\n"
    )
    misfit_ones = _misfits(list(patterns_in(planted, "planted.py")))
    assert [x.split(" ", 1)[0] for x in misfit_ones] == ["planted.py:3", "planted.py:5"], misfit_ones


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


def spent(run: Callable[[str], object], text: str) -> float:
    took = []
    for _ in range(3):
        started = time.process_time()
        run(text)
        took.append(time.process_time() - started)
    return min(took)


@pytest.mark.parametrize("squares", [False, True])
def test_a_slow_machine_is_told_from_text_that_costs_its_square(squares: bool) -> None:
    def run(text: str) -> None:
        n = len(text) // 1000
        sum(range(20_000 * (n * n if squares else n)))

    assert (spent(run, "a" * 40_000) < spent(run, "a" * 10_000) * 8) is not squares


@pytest.mark.parametrize("name", sorted(ENTRANCES))
def test_each_entrance_reads_its_text(name: str) -> None:
    run, leads, files = ENTRANCES[name]
    parts = {
        p for one in patterns_under(SRC) if one.file in files for p in sample_parts(one.pattern, one.flags)
    }
    for part in sorted(parts):
        for lead in leads:
            text = lead + long_sample(part, 40_000)
            took = spent(run, text)
            if took >= 0.5:
                quarter = spent(run, lead + long_sample(part, 10_000))
                assert took < 2 and took < quarter * 8, (name, len(text), round(took, 2), round(quarter, 2))


def test_lines_over_the_limit_are_left_out_and_the_others_kept() -> None:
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


def test_a_reason_is_kept_within_its_length(monkeypatch) -> None:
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


APP_NAME = "an app's name, cut when it connects"
SCRIPT_SHORT: dict[tuple[str, str], tuple[int, str]] = {
    ("static/cards/proposal-card.html", r"^app: (.+) \((.+)\)$"): (200, APP_NAME),
    ("static/cards/waiting-card.html", r"^app: (.+) \((.+)\)$"): (200, APP_NAME),
}
SCRIPT_BOUNDED = {
    ("static/social.js", r"(https?:\/\/[^\s*\[\]<>]+)|"): "one address is at most 2,000 characters"
}
KNOWN_SCRIPT_PATTERNS: set[tuple[str, str]] = set()
BUILT = [("scan/static/scan.js", 1), ("static/cards/_bridge.js", 1), ("static/topbar.js", 2)]
PLANTED_JS = r"""
var a = 6 / 2 / 1, s = '/\s+$/', t = `/\s+$/`;
NOTE s.replace(/\s+$/, '') END
var ok = /^\s*([^\/]+)$/.test(s);
var late = s.replace(/note\s*:?\s*$/i, '');
function last() { return /(\w+)-$/.exec(s); }
""".replace("NOTE", "/" + "*").replace("END", "*" + "/")


def _misfit_scripts(found: list[Script]) -> list[str]:
    out = []
    for one in found:
        if any(f == one.file and one.source.startswith(start) for f, start in SCRIPT_BOUNDED):
            continue
        if (one.file, one.source) in KNOWN_SCRIPT_PATTERNS:
            continue
        limit = SCRIPT_SHORT.get((one.file, one.source))
        if misfit(as_python(one), (limit[0],)) if limit else misfit(as_python(one)):
            out.append(f"{one.file}:{one.line} {one.source}")
    return out


def test_every_pattern_in_a_page_script_fits_the_text_it_reads() -> None:
    found = scripts_under(SRC)
    assert len(found) > 200
    assert _misfit_scripts(found) == []
    for name, start in (*SCRIPT_SHORT, *SCRIPT_BOUNDED):
        assert any(one.file == name and one.source.startswith(start) for one in found), (name, start)


def test_every_pattern_a_page_script_builds_is_known() -> None:
    assert [hit for hit in built_patterns(SRC) if hit not in BUILT] == []


def test_the_script_check_finds_a_planted_pattern_in_each_kind_of_file() -> None:
    page = f"<p>x</p>\n<script>{PLANTED_JS}</script>"
    for name, text in (
        ("a.js", PLANTED_JS),
        ("a.html", page),
        ("a.py", f"SCRIPT = {PLANTED_JS!r}\n"),
        ("b.py", f"def f(x):\n    return {page!r} + x\n"),
    ):
        found = scripts_in(name, text)
        assert [one.source for one in found] == [r"^\s*([^\/]+)$", r"note\s*:?\s*$", r"(\w+)-$"], name
        assert [x.split(" ", 1)[1] for x in _misfit_scripts(found)] == [r"note\s*:?\s*$", r"(\w+)-$"], name


@pytest.mark.parametrize(
    "js",
    [
        "if (s) /q-$/.test(s);",
        "`a ${b ? '}' : s.replace(/q-$/, `${1}`)} c`",
        "/" + "/ it's `\ns.replace(/q-$/, '')",
        "x = y / 2; z = (a) / 3; s.split(/q-$/)",
        "[1].map(function (s) { return /q-$/.test(s); })",
    ],
)
def test_a_pattern_is_read_wherever_it_stands(js: str) -> None:
    for name, text in (
        ("a.js", js),
        ("a.html", f"<SCRIPT data-src='x'>{js}</SCRIPT>"),
        ("a.py", f"A = {'<script>' + js + '</script>'!r}\n"),
    ):
        assert [one.source for one in scripts_in(name, text)] == ["q-$"], name


def test_a_pattern_without_an_end_is_named_too(monkeypatch) -> None:
    monkeypatch.setattr(pattern_reading, "MOST", 0.5)
    assert misfit(Found("a.py", 1, "search", r"(\w+)+$", 0)) is not None


def test_the_page_scripts_read_marks_and_symbols_as_the_gateway_does() -> None:
    social = (SRC / "static" / "social.js").read_text("utf-8")
    pips = (SRC / "static" / "mana.js").read_text("utf-8")
    same = {
        r"(?i:https?)://": r"https?:\/\/",
        r"(?<!\w)": r"(?<![\p{L}\p{N}_])",
        r"(?!\w)": r"(?![\p{L}\p{N}_])",
        r"[^\W_]": r"[\p{L}\p{N}]",
    }
    marks = re.sub(r"\?P<\w+>", "", formatting._MARK.pattern)
    for ours, theirs in same.items():
        assert ours in marks
        marks = marks.replace(ours, theirs)
    assert f"/{marks}/giu" in social
    assert pips.count(mana._SYMBOL.pattern) == pips.count("{([^") == 2


def test_a_long_note_line_is_not_listed_as_unread() -> None:
    unread: list[str] = []
    service.parse_text("// " + "n" * 400 + "\n# " + "n" * 400 + "\nx" + "n" * 400, unread)
    assert [u[:2] for u in unread] == ["xn"]
