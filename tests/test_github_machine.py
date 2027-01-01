from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

from . import github_machine as G
from .pins import pins

KNOWN = json.loads(G.KNOWN.read_text(encoding="utf-8"))


def test_a_difference_from_githubs_machine_is_named() -> None:
    assert G.differences(KNOWN, KNOWN) == []
    other = json.loads(json.dumps(KNOWN))
    other["chromium"] = "159.0.1.2"
    other["packages"]["pytest"] = "8.0"
    other["text"]["Arial 16px 400"][0][0] += 1
    assert [d.split(":")[0] for d in G.differences(KNOWN, other)] == ["chromium", "pytest", "Arial 16px 400"]


def test_the_known_packages_are_the_pinned_ones() -> None:
    wanted = pins(
        (G.ROOT / "constraints.txt").read_text(encoding="utf-8"), {"python_version": KNOWN["python"]}
    )
    assert KNOWN["packages"] == wanted, "take the new values from the page check's log (CONTRIBUTING.md)"


def test_every_font_package_is_fixed_by_its_checksum() -> None:
    assert len(KNOWN["fonts"]) >= 10
    assert all(path.endswith(".deb") and len(sha) == 64 for path, sha in KNOWN["fonts"].items())


def test_new_values_come_from_a_log(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(G, "KNOWN", tmp_path / "known.json")
    G.KNOWN.write_text('{"fonts": {"a.deb": "x"}, "chromium": "1"}')
    G.save('2026-12-24T05:39:50Z {"chromium": "2", "text": {}}\n')
    assert json.loads(G.KNOWN.read_text()) == {"fonts": {"a.deb": "x"}, "chromium": "2", "text": {}}
    with pytest.raises(SystemExit):
        G.save("nothing here")


def test_a_font_rule_is_found_as_a_link_or_as_a_file_that_holds_its_target(tmp_path: Path) -> None:
    folder = tmp_path / "etc/fonts/conf.d"
    folder.mkdir(parents=True)
    avail = tmp_path / "usr/share/fontconfig/conf.avail"
    os.symlink("/usr/share/fontconfig/conf.avail/10-a.conf", folder / "10-a.conf")
    (folder / "20-b.conf").write_text("../conf.avail/20-b.conf")
    (folder / "30-c.conf").write_text("<fontconfig/>")
    assert G.rule_file(tmp_path, folder / "10-a.conf") == avail / "10-a.conf"
    assert G.rule_file(tmp_path, folder / "20-b.conf") == tmp_path / "etc/fonts/conf.avail/20-b.conf"
    assert G.rule_file(tmp_path, folder / "30-c.conf") == folder / "30-c.conf"


def test_a_pin_for_another_python_is_left_out() -> None:
    text = (
        '# held\nnumpy==2.4.6; python_version < "3.12"\nnumpy==2.5.5; python_version >= "3.12"\nidna==3.22\n'
    )
    assert pins(text, {"python_version": "3.12"}) == {"numpy": "2.5.5", "idna": "3.22"}
    assert pins(text, {"python_version": "3.11"}) == {"numpy": "2.4.6", "idna": "3.22"}
    with pytest.raises(ValueError):
        pins("idna==3.22\nidna==3.20\n")
