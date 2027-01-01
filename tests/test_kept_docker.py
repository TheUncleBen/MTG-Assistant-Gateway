from __future__ import annotations

import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
DOCKERFILES = ["Dockerfile", "docker/forge/Dockerfile", "docker/mystic-forge/Dockerfile"]
Stage = list[tuple[str, str]]


def _stages(name: str) -> list[Stage]:
    text = (ROOT / name).read_text(encoding="utf-8")
    text = re.sub(r"(?m)^\s*#.*\n", "", text).replace("\\\n", " ")
    stages: list[Stage] = []
    for line in text.splitlines():
        word, _, rest = line.strip().partition(" ")
        if word == "FROM":
            stages.append([])
        if word and stages:
            stages[-1].append((word, " ".join(rest.split())))
    return stages


def _commands(stage: Stage) -> list[str]:
    return [c.strip() for word, rest in stage if word == "RUN" for c in re.split(r"&&|;", rest)]


@pytest.mark.parametrize("name", DOCKERFILES)
def test_every_base_image_is_pinned_to_a_digest_on_the_mirror(name: str) -> None:
    bases = [stage[0][1].split()[0] for stage in _stages(name)]
    assert bases
    for base in bases:
        assert re.fullmatch(r"mirror\.gcr\.io/\S+@sha256:[0-9a-f]{64}", base), base


def test_a_code_only_release_reuses_the_downloaded_ocr_files_and_dependency_wheels() -> None:
    build = next(s for s in _stages("Dockerfile") if s[0][1].endswith(" AS build"))
    wheels = next(i for i, (w, rest) in enumerate(build) if w == "RUN" and "-r requirements.txt" in rest)
    fetch = next(i for i, (w, rest) in enumerate(build) if w == "RUN" and "fetch_ocr_assets.py" in rest)
    copied = [
        source
        for word, rest in build[:wheels]
        if word == "COPY" and not rest.startswith("--from=")
        for source in rest.split()[:-1]
    ]
    assert fetch < wheels
    assert sorted(copied) == ["constraints.txt", "scripts/fetch_ocr_assets.py"]


def test_the_tools_that_build_the_wheels_are_pinned() -> None:
    named: list[str] = []
    for command in (c for stage in _stages("Dockerfile") for c in _commands(stage)):
        words = command.split()
        if words[:2] == ["pip", "install"] and "/wheels/*.whl" not in words:
            named += [w for w in words[2:] if not w.startswith("-")]
    assert {n.split("==")[0] for n in named} >= {"pip", "wheel"}
    assert [n for n in named if not re.fullmatch(r"[\w.-]+==[\d.]+", n)] == []


def test_the_image_installs_the_package_that_brings_setpriv_for_the_entrypoint() -> None:
    assert "exec setpriv " in (ROOT / "docker/entrypoint.sh").read_text(encoding="utf-8")
    installed = [
        w for c in _commands(_stages("Dockerfile")[-1]) if c.startswith("apt-get install") for w in c.split()
    ]
    assert "util-linux" in installed


def test_the_image_installs_only_the_built_wheels_and_asks_no_package_index() -> None:
    installs = [c for c in _commands(_stages("Dockerfile")[-1]) if "pip install" in c]
    assert installs
    for command in installs:
        assert "--no-index" in command.split(), command
