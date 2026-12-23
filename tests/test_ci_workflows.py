"""CI runs what it says it runs: a test that skips for a reason CI doesn't expect fails the test
job, and a pull request that changes the scanner's Python gets the end-to-end suite."""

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
    assert "pytest -q -rs -n auto" in job
    assert 'MTG_ONLY_EXPECTED_SKIPS: "1"' in job
    # what the browser and scan tests need is fetched in the same job, so they never skip there
    assert "python3 scripts/fetch_ocr_assets.py" in job and "playwright install --with-deps chromium" in job


def test_only_the_listed_reasons_pass() -> None:
    assert unexpected_skips([("a", "set SCAN_LIVE=1 to query api.scryfall.com"), ("b", "no change")]) == []
    bad = [("c", "no Chromium available for Playwright"), ("d", "run scripts/fetch_ocr_assets.py first")]
    assert unexpected_skips(bad) == bad
    assert "no Chromium available for Playwright" not in EXPECTED_SKIPS


def _run(tmp_path: Path, body: str, *args: str) -> subprocess.CompletedProcess[str]:
    (tmp_path / "pytest.ini").write_text("[pytest]\n")
    (tmp_path / "test_x.py").write_text(body)
    env = {**os.environ, "MTG_ONLY_EXPECTED_SKIPS": "1"}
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
    for args in ((), ("-n", "2")):  # alone and through pytest-xdist's workers, as CI runs it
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
    """test_06_scan drives the scan tools, service and routes through the deployed gateway, so a
    pull request that changes them gets the suite; only the scan page's scripts and styles, which
    the suite never loads, are left to the test job's browser tests."""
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


def test_the_ui_page_check_runs_in_a_job_of_its_own() -> None:
    """The UI page check (tests/test_ui_matrix_browser.py, eight screens at both text sizes) took
    the unit tests' job to its 90-minute limit (0.7.48 round 2): it runs in the page-check job
    beside it, every other test still runs in test, and a release waits for both."""
    import yaml

    jobs = yaml.safe_load(CI)["jobs"]
    runs = lambda job: " ".join(st.get("run", "") for st in jobs[job]["steps"])  # noqa: E731
    assert "--ignore=tests/test_ui_matrix_browser.py" in runs("test")
    assert "pytest -q -rs -n auto tests/test_ui_matrix_browser.py" in runs("page-check")
    assert jobs["page-check"]["timeout-minutes"] <= 90
    assert "page-check" in jobs["claim"]["needs"] and "test" in jobs["claim"]["needs"]


def test_the_unit_tests_run_in_four_parts_that_together_run_each_test_once() -> None:
    """The owner's choice (2026-12-23): CI's test job runs in four parts side by side. Every part
    keeps the expected-skips check, the parts' numbers match MTG_TEST_PARTS, lint runs once, and a
    release still waits for the job (every part of it); tests/conftest.py part_of gives each test
    to exactly one part."""
    import yaml

    from tests.conftest import part_of

    job = yaml.safe_load(CI)["jobs"]["test"]
    parts = job["strategy"]["matrix"]["part"]
    assert job["strategy"]["fail-fast"] is False
    step = next(st for st in job["steps"] if "pytest" in st.get("run", ""))
    assert step["env"]["MTG_ONLY_EXPECTED_SKIPS"] == "1"
    assert step["env"]["MTG_TEST_PARTS"] == str(len(parts)) and parts == list(range(len(parts)))
    assert step["env"]["MTG_TEST_PART"] == "${{ matrix.part }}"
    lint = [st for st in job["steps"] if st.get("run", "").startswith("ruff")]
    assert len(lint) == 2 and all(st["if"] == "matrix.part == 0" for st in lint)
    assert "test" in yaml.safe_load(CI)["jobs"]["claim"]["needs"]
    items = list(range(6943))
    got = [part_of(items, p, len(parts)) for p in parts]
    kept = sorted(i for k, _left in got for i in k)
    assert kept == items  # none missing, none twice
    assert all(sorted(k + left) == items for k, left in got)
    assert max(len(k) for k, _ in got) - min(len(k) for k, _ in got) <= 1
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
