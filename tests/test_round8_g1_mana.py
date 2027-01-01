from __future__ import annotations

import re
from pathlib import Path

import pytest

from mtg_gateway import mana

JS = Path(mana.__file__).parent / "static" / "mana.js"


@pytest.mark.parametrize(("sym", "signs"), [("G/U", "GU"), ("W/B", "WB"), ("C/W", "CW")])
def test_a_symbol_of_two_colors_shows_both_signs(sym: str, signs: str) -> None:
    assert re.findall(r"#ms-(\w)", mana.pip_html(sym)) == list(signs)


def test_a_symbol_of_a_number_or_a_color_shows_both() -> None:
    drawn = mana.pip_html("2/W")
    assert "<b>2</b>" in drawn
    assert re.findall(r"#ms-(\w)", drawn) == ["W"]


@pytest.mark.parametrize("sym", ["G/P", "G/U/P"])
def test_a_phyrexian_symbol_keeps_its_own_sign(sym: str) -> None:
    assert re.findall(r"#ms-(\w)", mana.pip_html(sym)) == ["P"]


@pytest.mark.parametrize("sym", ["G", "U", "C"])
def test_a_symbol_of_one_color_keeps_one_sign(sym: str) -> None:
    assert re.findall(r"#ms-(\w)", mana.pip_html(sym)) == [sym]
