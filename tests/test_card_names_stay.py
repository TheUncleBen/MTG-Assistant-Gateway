from __future__ import annotations

from pathlib import Path

import pytest

from .test_ci_workflows import _run


def test_a_card_one_file_adds_is_gone_in_the_next(tmp_path: Path) -> None:
    body = """
import pytest
from tests.fake_archidekt import CARD_DB

def test_one():
    CARD_DB["made up"] = {"id": 9803}

def test_two():
    assert "made up" in CARD_DB
"""
    other = tmp_path / "test_y.py"
    other.write_text(
        "from tests.fake_archidekt import CARD_DB\n\ndef test_y():\n    assert 'made up' not in CARD_DB\n"
    )
    out = _run(tmp_path, body, str(other))
    assert out.returncode == pytest.ExitCode.OK, out.stdout[-2000:]
    assert "3 passed" in out.stdout
