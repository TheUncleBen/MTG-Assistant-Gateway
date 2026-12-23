from __future__ import annotations

import re
from pathlib import Path

from mtg_gateway import ui

SRC = Path(__file__).resolve().parents[1] / "src" / "mtg_gateway"
CHART = re.compile(r"\.(chart|legend|curve|bars|foil)\b|APP_COLOURS|series|^ *--blue|gradient\(110deg")
BLUE_USE = re.compile(r"var\(--blue(-text|-tint|-bg)?\)")
BLUE_LABEL = re.compile(
    r"""ui-lbl blue|label\([^)]*["']blue["']|Label\([^)]*["']blue["']|\(\s*["'][^"']+["'],\s*["']blue["']"""
)


def _files() -> list[Path]:
    out = []
    for ext in ("*.py", "*.js", "*.css", "*.html"):
        out += [p for p in SRC.rglob(ext) if "vendor" not in p.parts and "__pycache__" not in p.parts]
    return sorted(out)


def test_nothing_but_a_chart_is_painted_blue() -> None:
    found = []
    for p in _files():
        for i, line in enumerate(p.read_text(errors="replace").splitlines(), 1):
            if BLUE_USE.search(line) and not CHART.search(line):
                found.append(f"{p.relative_to(SRC)}:{i}: {line.strip()[:100]}")
    assert found == [], "blue on something that is not a chart:\n" + "\n".join(found)


def test_no_status_label_is_blue() -> None:
    assert "blue" not in ui.COLOURS
    assert all(lb.colour != "blue" for lb in ui.LABELS.values())
    found = []
    for p in _files():
        if p.suffix != ".py":
            continue
        for i, line in enumerate(p.read_text().splitlines(), 1):
            if BLUE_LABEL.search(line):
                found.append(f"{p.relative_to(SRC)}:{i}: {line.strip()[:100]}")
    assert found == [], "a blue label:\n" + "\n".join(found)
