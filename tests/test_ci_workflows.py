from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

from .conftest import EXPECTED_SKIPS, unexpected_skips

ROOT = Path(__file__).resolve().parent.parent
CI = (ROOT / ".github/workflows/ci.yml").read_text(encoding="utf-8")
E2E = (ROOT / ".github/workflows/e2e.yml").read_text(encoding="utf-8")


def test_the_test_job_lists_skips_and_fails_on_an_unexpected_one() -> None:
    job = CI.split("\n  test:\n")[1].split("\n  py311:\n")[0]
    assert "pytest -q -rfEs -n auto" in job
    assert 'MTG_ONLY_EXPECTED_SKIPS: "1"' in job
    assert "python3 scripts/fetch_ocr_assets.py" in job and "playwright install --with-deps chromium" in job


def test_only_the_listed_reasons_pass() -> None:
    assert unexpected_skips([("a", "set SCAN_LIVE=1 to query api.scryfall.com"), ("b", "no change")]) == []
    bad = [("c", "no Chromium available for Playwright"), ("d", "run scripts/fetch_ocr_assets.py first")]
    assert unexpected_skips(bad) == bad
    assert "no Chromium available for Playwright" not in EXPECTED_SKIPS


def _run(tmp_path: Path, body: str, *args: str) -> subprocess.CompletedProcess[str]:
    (tmp_path / "pytest.ini").write_text("[pytest]\n")
    (tmp_path / "test_x.py").write_text(body)
    held = ("MTG_TEST_PART", "MTG_TEST_PARTS", "MTG_RECORD_REACH")
    env = {k: v for k, v in os.environ.items() if k not in held} | {"MTG_ONLY_EXPECTED_SKIPS": "1"}
    return subprocess.run(
        [
            sys.executable,
            "-m",
            "pytest",
            "-q",
            "-p",
            "tests.conftest",
            "-c",
            str(tmp_path / "pytest.ini"),
            "--rootdir",
            str(tmp_path),
            str(tmp_path / "test_x.py"),
            *args,
        ],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        timeout=300,
    )


BODY = """
import pytest

def test_runs():
    pass

def test_by_design():
    pytest.skip("no change")

def test_needs_a_browser():
    pytest.skip("no Chromium available for Playwright")
"""


def test_an_unexpected_skip_fails_the_run_with_its_reason(tmp_path: Path) -> None:
    for args in ((), ("-n", "2")):
        out = _run(tmp_path, BODY, *args)
        assert out.returncode == 1, (args, out.stdout[-2000:], out.stderr[-2000:])
        assert "skipped for a reason CI does not allow" in out.stdout
        assert "test_needs_a_browser: no Chromium available for Playwright" in out.stdout
        assert "test_by_design" not in out.stdout.split("does not allow")[1]


def test_a_module_skipped_whole_counts_too(tmp_path: Path) -> None:
    body = 'import pytest\npytest.skip("run scripts/fetch_ocr_assets.py first", allow_module_level=True)\n'
    out = _run(tmp_path, body)
    assert out.returncode == 1, out.stdout[-2000:]
    assert "run scripts/fetch_ocr_assets.py first" in out.stdout.split("does not allow")[1]


def test_expected_skips_alone_pass(tmp_path: Path) -> None:
    body = BODY.replace('pytest.skip("no Chromium available for Playwright")', "pass")
    out = _run(tmp_path, body, "-n", "2")
    assert out.returncode == 0, out.stdout[-2000:]


def test_the_end_to_end_suite_runs_for_a_scanner_change() -> None:
    assert "grep -vE '^src/mtg_gateway/scan/static/'" in E2E
    assert "grep -vE '^src/mtg_gateway/scan/' " not in E2E
    script = E2E.split("hits=$(")[1].split("\n")[0]

    def relevant(files: list[str]) -> bool:
        out = subprocess.run(
            ["bash", "-c", f'files=$(printf "%s\\n" "$@"); hits=$({script}\n[ -n "$hits" ]', "x", *files],
            capture_output=True,
            text=True,
        )
        return out.returncode == 0

    assert relevant(["src/mtg_gateway/scan/tools.py"])
    assert relevant(["src/mtg_gateway/scan/service.py", "docs/SCANNING.md"])
    assert not relevant(["src/mtg_gateway/scan/static/scan.js"])
    assert not relevant(["docs/SCANNING.md"])
    assert relevant(["src/mtg_gateway/decks.py"])


def _jobs(text: str = CI) -> dict:
    import yaml

    return yaml.safe_load(text)["jobs"]


def _runs(job: dict) -> str:
    return " ".join(st.get("run", "") for st in job["steps"])


def test_the_ui_page_check_runs_in_jobs_of_its_own() -> None:
    jobs = _jobs()
    assert "--ignore=tests/test_ui_matrix_browser.py" in _runs(jobs["test"])
    assert _runs(jobs["page-check"]).endswith(" tests/test_ui_matrix_browser.py")
    assert jobs["page-check"]["timeout-minutes"] <= 90
    assert {"page-check", "test", "lint"} <= set(jobs["claim"]["needs"])


@pytest.mark.parametrize("name", ["test", "page-check"])
def test_the_tests_run_in_eight_parts_that_each_report(name: str) -> None:
    job = _jobs()[name]
    parts = job["strategy"]["matrix"]["part"]
    assert parts == list(range(8))
    assert job["strategy"]["fail-fast"] is False
    step = next(st for st in job["steps"] if "pytest" in st.get("run", ""))
    assert step["env"]["MTG_ONLY_EXPECTED_SKIPS"] == "1"
    assert step["env"]["MTG_TEST_PARTS"] == "8" and step["env"]["MTG_TEST_PART"] == "${{ matrix.part }}"


def test_lint_reports_every_check_on_its_own() -> None:
    steps = [st for st in _jobs()["lint"]["steps"] if "run" in st and "pip install" not in st["run"]]
    assert ["ruff check", "ruff format", "npm ci --"] == [
        st["run"][: len(w)] for st, w in zip(steps, ("ruff check", "ruff format", "npm ci --"), strict=True)
    ]
    assert steps[2]["run"].endswith("python -m tests.js_check") and "--ignore-scripts" in steps[2]["run"]
    assert all(st["if"] == "${{ !cancelled() }}" for st in steps[1:])


def test_the_click_test_runs_after_the_tests_even_when_one_fails() -> None:
    job = _jobs()["click-test"]
    assert job["needs"] == ["test", "page-check"] and "!cancelled()" in job["if"]
    assert job["uses"] == "./.github/workflows/full-sweep.yml"
    assert "workflow_call:" in (ROOT / ".github/workflows/full-sweep.yml").read_text(encoding="utf-8")


def test_every_workflow_uses_free_machines_and_fixed_add_ons() -> None:
    import re

    for f in sorted((ROOT / ".github/workflows").glob("*.yml")):
        text = f.read_text(encoding="utf-8")
        for name, job in _jobs(text).items():
            on = str(job.get("runs-on", "ubuntu-latest"))
            free = {"ubuntu-latest", "ubuntu-24.04-arm"}
            choices = {on} if "${{" not in on else set(re.findall(r"ubuntu[\w.-]*", str(job["strategy"])))
            assert choices and choices <= free, (f.name, name, on)
        for use in re.findall(r"uses: (\S+)", text):
            assert use.startswith("./") or re.search(r"@[0-9a-f]{40}$", use), (f.name, use)


def _job(name: str) -> str:
    return (
        CI.split(f"\n  {name}:\n")[1].split("\n  release:\n")[0]
        if name != "release"
        else CI.split("\n  release:\n")[1]
    )


def _run_block(step_text: str) -> str:
    lines = step_text.split("run: |\n", 1)[1].split("\n")
    body = []
    for line in lines:
        if line.strip() and not line.startswith(" " * 10):
            break
        body.append(line[10:])
    return "\n".join(body)


def _bash(script: str, tmp_path: Path, env: dict[str, str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["bash", "-c", script],
        capture_output=True,
        text=True,
        env={**os.environ, "PATH": f"{tmp_path}:{os.environ['PATH']}", **env},
    )


@pytest.mark.parametrize(
    ("version", "refs", "moved"),
    [
        ("2026.12.24", ["v0.7.46", "v0.7.47", "v2026.12.24"], True),
        ("2026.12.24.1", ["v0.7.47", "v2026.12.24", "v2026.12.24.1"], True),
        ("2026.12.24", ["v0.7.47", "v2026.12.24", "v2026.12.24.1"], False),
        ("2026.12.24", ["v2026.12.24", "v2027.01.05"], False),
        ("2027.01.05", ["v2026.12.31", "v2027.01.05"], True),
    ],
)
def test_latest_moves_only_to_the_highest_claimed_version(
    tmp_path: Path, version: str, refs: list[str], moved: bool
) -> None:
    step = _job("image").split("- name: Move latest", 1)[1]
    calls = tmp_path / "docker-calls"
    (tmp_path / "gh").write_text('#!/bin/sh\nfor r in $FAKE_REFS; do echo "refs/tags/$r"; done\n')
    (tmp_path / "docker").write_text(f'#!/bin/sh\necho "$@" >> {calls}\n')
    for f in ("gh", "docker"):
        (tmp_path / f).chmod(0o755)
    out = _bash(
        _run_block(step),
        tmp_path,
        {"FAKE_REFS": " ".join(refs), "VERSION": version, "IMAGE_NAME": "img", "GITHUB_REPOSITORY": "o/r"},
    )
    assert out.returncode == 0, out.stderr
    assert calls.exists() is moved
    if moved:
        assert calls.read_text().split() == [
            "buildx",
            "imagetools",
            "create",
            "-t",
            "img:latest",
            f"img:{version}",
        ]


def test_the_release_job_runs_no_repository_code_and_checks_the_version_again(tmp_path: Path) -> None:
    job = _job("release")
    assert "actions/checkout" not in job
    check = next(line.strip() for line in job.splitlines() if "bad version: $VERSION" in line)
    for version, ok in [
        ("2026.12.24", True),
        ("2026.12.24.1", True),
        ("2026.12.24; rm -rf /", False),
        ("0.7.48", False),
        ("2026.1.5", False),
    ]:
        out = _bash(check, tmp_path, {"VERSION": version})
        assert (out.returncode == 0) is ok, version


def test_without_the_signing_key_the_app_is_left_out_and_the_release_goes_on(tmp_path: Path) -> None:
    job = CI.split("\n  android:\n")[1].split("\n  smoke:\n")[0]
    script = _run_block(job.split("- name: Build, sign and test", 1)[1])
    output = tmp_path / "out"
    out = _bash(
        script, tmp_path, {"KEYSTORE_B64": "", "GITHUB_OUTPUT": str(output), "RUNNER_TEMP": str(tmp_path)}
    )
    assert out.returncode == 0, out.stderr
    assert output.read_text() == "built=false\n"
    assert "needs.android.result == 'success'" in _job("image")
    assert "if: needs.android.outputs.built == 'true'" in _job("image")
