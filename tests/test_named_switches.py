from __future__ import annotations

import re

from mtg_gateway import settings_page

NAMES = re.compile(r"\bthe “?([A-Z][A-Za-z ]+?)”? switch\b")


def test_a_note_names_a_switch_by_its_label() -> None:
    labels = {label for label, _ in settings_page.TEXT.values()}
    named = [name for _, note in settings_page.TEXT.values() for name in NAMES.findall(note)]
    assert named and set(named) <= labels
