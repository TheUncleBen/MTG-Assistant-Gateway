from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _run(*games: tuple[int, list[str]]) -> tuple[int, str]:
    text = "\n".join(json.dumps({"turns": turns, "opening": opening}) for turns, opening in games)
    done = subprocess.run(
        [sys.executable, str(ROOT / "scripts/forge_openings.py"), "4", "3"],
        input=text,
        capture_output=True,
        text=True,
    )
    assert not done.stderr
    return done.returncode, done.stdout


A = (3, ["kept 7", "1 Forest", "2 cast Llanowar Elves"])
B = (3, ["kept 7", "1 Island", "2 Forest"])
C = (3, ["kept 6", "1 Forest", "3 cast Sol Ring"])
D = (3, ["kept 7", "2 Island"])


def test_four_different_openings_pass() -> None:
    code, out = _run(A, B, C, D)
    assert code == 0 and "all different" in out


def test_a_repeated_shuffle_is_called_the_same_game() -> None:
    code, out = _run(A, B, C, A)
    assert code == 5 and "SAME GAME: games [(1, 4)]" in out and "TOO SLOW" not in out


def test_two_games_cut_short_are_too_slow_and_not_the_same_game() -> None:
    code, out = _run(A, (0, ["kept 7"]), (1, ["kept 7", "1 Forest"]), (1, ["kept 7", "1 Forest"]))
    assert code == 3 and "TOO SLOW: games [2, 3, 4]" in out and "SAME GAME" not in out


def test_a_repeated_shuffle_is_not_hidden_by_a_slow_game() -> None:
    assert _run(A, A, B, (0, []))[0] == 5


def test_games_that_reached_the_turn_without_a_play_are_neither() -> None:
    code, out = _run(A, B, (3, ["kept 7"]), (3, ["kept 7"]))
    assert code == 4 and "NOTHING PLAYED: games [3, 4]" in out


def test_a_missing_game_fails() -> None:
    assert _run(A, B, C)[0] == 2


def test_the_smoke_test_plays_slow_games_again_with_more_time_before_failing() -> None:
    script = (ROOT / "scripts/ci_smoke_forge.sh").read_text(encoding="utf-8")
    assert "python3 scripts/forge_openings.py 4 3 || verdict=$?" in script
    tail = script.split("\nsolo_openings 15\n")[1]
    assert tail.index("solo_openings 120") < tail.index('[ "$verdict" = 0 ] || exit "$verdict"')
