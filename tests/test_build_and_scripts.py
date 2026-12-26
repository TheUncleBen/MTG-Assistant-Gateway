from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
FRONTEND = re.compile(r"# syntax=\S+@sha256:[0-9a-f]{64}")


def _image_files() -> list[str]:
    out = subprocess.run(["git", "ls-files"], cwd=ROOT, check=True, capture_output=True, text=True).stdout
    return [
        p for p in out.split() if re.search(r"(^|/)([\w-]+\.)?Dockerfile([.-](?!dockerignore)[\w-]+)?$", p)
    ]


def test_every_image_file_starts_with_a_pinned_build_frontend() -> None:
    files = _image_files()
    assert {"Dockerfile", "docker/forge/Dockerfile", "docker/mystic-forge/Dockerfile"} <= set(files)
    first = {p: (ROOT / p).read_text(encoding="utf-8").split("\n", 1)[0] for p in files}
    assert not {p: line for p, line in first.items() if not FRONTEND.fullmatch(line)}
    assert len(set(first.values())) == 1


def test_the_live_check_prints_its_usage_and_safety_rules() -> None:
    done = subprocess.run(
        [sys.executable, "-m", "tests.live.archidekt_rw", "--help"],
        cwd=ROOT,
        env={**os.environ, "COLUMNS": "80"},
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert done.returncode == 0, done.stderr
    assert done.stdout == (ROOT / "tests/fixtures/archidekt_rw_help.txt").read_text(encoding="utf-8")


def test_the_live_check_runs_from_start_to_end_against_the_stand_in(tmp_path: Path) -> None:
    out = tmp_path / "summary.json"
    done = subprocess.run(
        [sys.executable, "-m", "tests.live.archidekt_rw", "--offline", "--write", "--out", str(out)],
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=300,
    )
    summary = json.loads(out.read_text(encoding="utf-8"))
    assert [s for s in summary["steps"] if not s["ok"]] == []
    assert summary["aborted"] is None and summary["passed"] > 45 and done.returncode == 0, done.stderr


def test_only_the_live_mode_lifts_the_offline_guard(monkeypatch: pytest.MonkeyPatch) -> None:
    from tests import conftest
    from tests.live import archidekt_rw as live

    class Stopped(Exception):
        pass

    def stop(*_a: object, **_k: object) -> None:
        raise Stopped

    monkeypatch.setattr(live, "make_settings", stop)
    monkeypatch.setattr(conftest, "ONLINE", False)
    monkeypatch.setenv("ARCHIDEKT_TEST_USERNAME", "someone")
    monkeypatch.setenv("ARCHIDEKT_TEST_PASSWORD", "x")
    for argv, online in ((["--offline"], False), ([], True)):
        monkeypatch.setattr(sys, "argv", ["archidekt_rw", *argv])
        with pytest.raises(Stopped):
            asyncio.run(live.main())
        assert conftest.ONLINE is online
    assert logging.getLogger("mtg_gateway").level == logging.NOTSET


async def test_the_live_check_waits_for_an_apply_that_goes_on(monkeypatch: pytest.MonkeyPatch) -> None:
    from tests.live import archidekt_rw as live

    states = ["applying", "applying", "applied", "never read"]

    async def tool(_name: str, _args: dict) -> dict:
        return {"state": states.pop(0)}

    monkeypatch.setattr(live, "APPLY_POLL", 0.0)
    run = object.__new__(live.Run)
    run.tool = tool
    assert (await run.finished("p1"))["state"] == "applied"
    monkeypatch.setattr(live, "APPLY_SECONDS", 0.0)
    states.insert(0, "applying")
    assert (await run.finished("p1"))["state"] == "applying"


def _make_secrets(folder: Path) -> str:
    script = ROOT / "deploy/compose/make-secrets.sh"
    return subprocess.run(
        ["sh", str(script)],
        cwd=folder,
        env={"PATH": os.environ["PATH"]},
        input="client-secret-typed-here\n",
        check=True,
        capture_output=True,
        text=True,
    ).stdout


@pytest.mark.skipif(shutil.which("openssl") is None, reason="openssl is not installed")
def test_the_secrets_helper_warns_when_it_shows_the_key_and_shows_nothing_else(tmp_path: Path) -> None:
    out = _make_secrets(tmp_path)
    values = {p.stem: p.read_text() for p in (tmp_path / "secrets").glob("*.txt")}
    assert len(values) == 5
    assert "lose it and everyone has to relink Archidekt" in out
    assert out.index("lose it") < out.index(values["mtg_fernet_key"])
    assert re.fullmatch(r"[A-Za-z0-9_-]{43}=", values["mtg_fernet_key"])
    assert re.fullmatch(r"tk_[a-z0-9]{29}", values["mtg_ntfy_token"])
    for name in ("mtg_session_secret", "mtg_oidc_client_secret", "mtg_ntfy_token"):
        assert values[name] not in out
    again = _make_secrets(tmp_path)
    assert "lose it" not in again and values["mtg_fernet_key"] not in again
