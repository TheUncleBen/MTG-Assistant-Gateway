from __future__ import annotations

import json
import sys
from typing import Any

TOO_SLOW, NOTHING_PLAYED, SAME, WRONG_COUNT = 3, 4, 5, 6


def judge(games: list[dict[str, Any]], expected: int, turns: int) -> tuple[int, list[str]]:
    lines = [f"GAME {n} OPENING (reached turn {g['turns']}): {g['opening']}" for n, g in enumerate(games, 1)]
    if len(games) != expected:
        return WRONG_COUNT, [*lines, f"WRONG COUNT: {len(games)} games came back, {expected} were asked for"]
    slow = [n for n, g in enumerate(games, 1) if g["turns"] < turns]
    whole = [(n, g["opening"]) for n, g in enumerate(games, 1) if g["turns"] >= turns]
    idle = [n for n, opening in whole if len(opening) < 2]
    played = [(n, opening) for n, opening in whole if len(opening) >= 2]
    same = [(a, b) for i, (a, x) in enumerate(played) for b, y in played[i + 1 :] if x == y]
    if same:
        lines.append(f"SAME GAME: games {same} opened with the same plays, so their shuffles repeat")
        return SAME, lines
    if slow:
        lines.append(
            f"TOO SLOW: games {slow} ran out of time before turn {turns}; that says nothing about shuffles"
        )
        return TOO_SLOW, lines
    if idle:
        lines.append(f"NOTHING PLAYED: games {idle} reached turn {turns} without a play to compare")
        return NOTHING_PLAYED, lines
    return 0, [*lines, "OPENINGS: all different"]


def main() -> int:
    games = [json.loads(line) for line in sys.stdin if line.strip()]
    code, lines = judge(games, int(sys.argv[1]), int(sys.argv[2]))
    print("\n".join(lines))
    return code


if __name__ == "__main__":
    sys.exit(main())
