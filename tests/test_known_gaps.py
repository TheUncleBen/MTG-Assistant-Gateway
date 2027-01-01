from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DOC = (ROOT / "docs/KNOWN-GAPS.md").read_text(encoding="utf-8")
PLACE = re.compile(r"`([\w./-]+\.(?:py|kt|sh|yml))`:((?:\s*`[^`]+`,?)+)")


def _missing(text: str) -> list[str]:
    out = []
    for path, names in PLACE.findall(text):
        file = ROOT / path
        if not file.is_file():
            out.append(path)
            continue
        code = file.read_text(encoding="utf-8")
        out += [
            f"{path}: {n}"
            for n in re.findall(r"`([^`]+)`", names)
            if not re.search(rf"\b{re.escape(n)}\b", code)
        ]
    return out


def test_every_place_the_list_names_is_in_the_code() -> None:
    assert len(PLACE.findall(DOC)) > 40
    assert not _missing(DOC)
    fake = DOC.split("| In `tests/fake_archidekt.py` | Assumed |")[1].split("\n\n")[0]
    code = (ROOT / "tests/fake_archidekt.py").read_text(encoding="utf-8")
    names = [n for row in fake.split("\n")[2:] for n in re.findall(r"`(\w+)`", row.split("|")[1])]
    assert len(names) > 12 and not [n for n in names if not re.search(rf"\b{n}\b", code)]


def test_a_renamed_function_is_noticed() -> None:
    assert _missing("`src/mtg_gateway/decks.py`: `propose_clone`, `gone_now`") == [
        "src/mtg_gateway/decks.py: gone_now"
    ]
    assert _missing("`src/mtg_gateway/gone.py`: `x`") == ["src/mtg_gateway/gone.py"]


def test_the_list_is_linked_from_where_people_look() -> None:
    for name in ("README.md", "CONTRIBUTING.md", "docs/OPERATIONS.md", "tests/e2e/README.md"):
        assert "KNOWN-GAPS.md" in (ROOT / name).read_text(encoding="utf-8"), name


def test_the_list_reads_as_public_documentation() -> None:
    ours = (
        r"\b(?:[TRP]-?\d{1,3}|GS-\d+|agents?|sessions?|checklist|coordinator|reviewer|cmsg_\w+)\b"
        r"|/mnt/|SharePoint"
    )
    assert not re.findall(ours, DOC, re.I)
