"""VERSION is the one source of the version; everything that repeats it must agree (docs/VERSIONS.md)."""

from __future__ import annotations

import json
import re
import subprocess
import sys
import tomllib
from datetime import date
from pathlib import Path

import pytest

import mtg_gateway

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import release_version as rv  # noqa: E402

DAY = date(2026, 12, 24)


def test_everything_carries_the_version_file() -> None:
    version = rv.read_version(ROOT)
    assert tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]["version"] == version
    assert mtg_gateway.__version__ == version
    market = json.loads((ROOT / ".claude-plugin" / "marketplace.json").read_text())
    assert market["metadata"]["version"] == version
    assert {p["version"] for p in market["plugins"]} == {version}
    for manifest in ROOT.glob("plugin/*/plugin.json"):
        assert json.loads(manifest.read_text())["version"] == version, manifest
    for manifest in ROOT.glob("plugin/*/.claude-plugin/plugin.json"):
        assert json.loads(manifest.read_text())["version"] == version, manifest
    # The Android app reads VERSION at build time; there is no second copy to drift.
    gradle = (ROOT / "android" / "app" / "build.gradle.kts").read_text()
    assert re.search(r'rootProject\.file\("\.\./VERSION"\)', gradle)
    assert not list(ROOT.glob("android/**/BuildInfo.kt"))


def test_the_version_has_a_changelog_section() -> None:
    assert rv.changelog_section(rv.read_version(ROOT), ROOT).strip()


@pytest.mark.parametrize(
    ("version", "tags", "ok"),
    [
        ("2026.12.24", [], True),
        ("2026.12.24", [(0, 7, 47, 0)], True),
        ("2026.12.24.1", [(0, 7, 47, 0), (2026, 12, 24, 0)], True),
        ("2027.01.05", [(2026, 12, 24, 0), (2026, 12, 24, 1)], True),
        ("2026.12.24", [(2026, 12, 24, 0)], False),
        ("2026.12.24", [(2026, 12, 24, 0), (2026, 12, 24, 1)], False),
        ("2026.12.23", [(0, 7, 47, 0), (2026, 12, 24, 0)], False),
    ],
)
def test_check(version: str, tags: list[tuple[int, int, int, int]], ok: bool) -> None:
    assert (rv.check(version, sorted(tags)) is None) is ok


@pytest.mark.parametrize(
    "text",
    [
        "1.0",
        "v1.0.0",
        "01.0.0",
        "1.0.0-rc1",
        "1.0.0 ",
        "1.0.0\n2.0.0",
        "1.2.3; rm",
        "2026.12.24.0",
        "2026.12.24.01",
        "2026.12.24.100",
        "2026.13.10",
        "2026.02.29",
        "2026.12.32",
        "1999.12.31",
        "v2026.12.24",
        "1.0.0",
        "27.0.0",
        "3000.1.1",
        "2026.1.5",
    ],
)
def test_parse_rejects(text: str) -> None:
    assert rv.parse(text) is None


@pytest.mark.parametrize(
    ("text", "parsed"),
    [
        ("0.7.47", (0, 7, 47, 0)),
        ("2026.12.24", (2026, 12, 24, 0)),
        ("2027.01.05", (2027, 1, 5, 0)),
        ("2026.12.24.1", (2026, 12, 24, 1)),
        ("2028.02.29", (2028, 2, 29, 0)),
    ],
)
def test_parse_reads_old_and_dated_versions(text: str, parsed: tuple[int, int, int, int]) -> None:
    assert rv.parse(text) == parsed


def test_read_version_rejects_extra_lines(tmp_path: Path) -> None:
    (tmp_path / "VERSION").write_text("2026.12.24\n\n")
    with pytest.raises(SystemExit):
        rv.read_version(tmp_path)


@pytest.mark.parametrize("old", ["0.7.48", "1.0.0"])
def test_new_versions_are_dates(tmp_path: Path, old: str) -> None:
    (tmp_path / "VERSION").write_text(old + "\n")
    with pytest.raises(SystemExit):
        rv.read_version(tmp_path)


@pytest.mark.parametrize(
    ("version", "code"),
    [
        ("0.7.47", 7047),
        ("2026.12.24", 26_122_400),
        ("2026.12.24.1", 26_122_401),
        ("2027.01.05", 27_010_500),
        ("4099.12.31.99", 2_099_123_199),
    ],
)
def test_android_codes_rise_and_stay_under_androids_limit(version: str, code: int) -> None:
    assert rv.android_code(version) == code
    assert code <= 2_100_000_000


def test_android_codes_keep_the_order_of_the_versions() -> None:
    order = [
        "0.7.47",
        "2026.12.24",
        "2026.12.24.1",
        "2026.12.24.99",
        "2026.12.25",
        "2026.12.31",
        "2027.01.05",
    ]
    codes = [rv.android_code(v) for v in order]
    assert codes == sorted(codes) and len(set(codes)) == len(codes)
    assert [rv.parse(v) for v in order] == sorted(rv.parse(v) for v in order)


def test_the_android_build_uses_the_same_code() -> None:
    gradle = (ROOT / "android" / "app" / "build.gradle.kts").read_text()
    assert "((year * 10_000 + month * 100 + day) - 20_000_000) * 100 + sameDay" in gradle
    app = (ROOT / "android/app/src/main/kotlin/local/mtgassistantgateway/app/AppUpdate.kt").read_text()
    assert "((year * 10_000 + month * 100 + day) - 20_000_000) * 100 +" in app
    build = (ROOT / "android" / "scripts" / "build.sh").read_text()
    assert 'release_version.py" code' in build and "dump badging" in build


def _tree(tmp_path: Path, version: str) -> Path:
    (tmp_path / "VERSION").write_text(version + "\n")
    (tmp_path / "pyproject.toml").write_text(f'[project]\nname = "x"\nversion = "{version}"\n')
    (tmp_path / "src" / "mtg_gateway").mkdir(parents=True)
    (tmp_path / "src" / "mtg_gateway" / "__init__.py").write_text(f'"""x"""\n\n__version__ = "{version}"\n')
    (tmp_path / ".claude-plugin").mkdir()
    (tmp_path / ".claude-plugin" / "marketplace.json").write_text(
        json.dumps(
            {"metadata": {"version": version}, "plugins": [{"name": "a", "version": version}]}, indent=2
        )
    )
    for rel in ("plugin/a/plugin.json", "plugin/a/.claude-plugin/plugin.json"):
        (tmp_path / rel).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / rel).write_text(json.dumps({"name": "a", "version": version}, indent=2) + "\n")
    (tmp_path / "CHANGELOG.md").write_text(
        f"# Changelog\n\n## [{version}] - 2026-12-24\n\n- New.\n\n## [0.7.47] - 2026-11-11\n\n- Old.\n"
    )
    return tmp_path


@pytest.mark.parametrize("new", ["2026.12.26", "2026.12.24.1", "2027.01.05"])
def test_set_moves_every_copy_and_the_newest_heading_only(tmp_path: Path, new: str) -> None:
    root = _tree(tmp_path, "2026.12.24")
    assert rv.main(["set", new], root) == 0
    assert rv.read_version(root) == new
    assert tomllib.loads((root / "pyproject.toml").read_text())["project"]["version"] == new
    assert f'__version__ = "{new}"' in (root / "src/mtg_gateway/__init__.py").read_text()
    market = json.loads((root / ".claude-plugin/marketplace.json").read_text())
    assert market["metadata"]["version"] == new and market["plugins"][0]["version"] == new
    for rel in ("plugin/a/plugin.json", "plugin/a/.claude-plugin/plugin.json"):
        assert json.loads((root / rel).read_text())["version"] == new
    text = (root / "CHANGELOG.md").read_text()
    assert f"## [{new}] - {new[:10].replace('.', '-')}\n" in text and "## [0.7.47] - 2026-11-11" in text
    assert rv.changelog_section(new, root).strip() == "- New."


def test_set_refuses_a_version_that_is_not_a_date(tmp_path: Path) -> None:
    root = _tree(tmp_path, "2026.12.24")
    with pytest.raises(SystemExit):
        rv.main(["set", "0.7.48"], root)
    assert rv.read_version(root) == "2026.12.24"


def test_a_dated_section_carries_its_own_day(tmp_path: Path) -> None:
    root = _tree(tmp_path, "2026.12.25")
    with pytest.raises(SystemExit):
        rv.changelog_section("2026.12.25", root)


def _repo(tmp_path: Path, version: str) -> Path:
    def git(*args: str) -> None:
        subprocess.run(["git", *args], cwd=tmp_path, check=True, capture_output=True)

    (tmp_path / "VERSION").write_text(version + "\n")
    (tmp_path / "CHANGELOG.md").write_text(
        f"# Changelog\n\n## [{version}] - {version[:10].replace('.', '-')}\n\n- Notes.\n"
    )
    git("init", "-q")
    git("-c", "user.name=t", "-c", "user.email=t@example.test", "commit", "-qm", "c", "--allow-empty")
    git("add", ".")
    git("-c", "user.name=t", "-c", "user.email=t@example.test", "commit", "-qm", "v")
    return tmp_path


def test_release_accepts_a_rerun_of_its_own_tag(tmp_path: Path) -> None:
    root = _repo(tmp_path, "2026.12.24")
    assert rv.main(["release"], root, today=DAY) == 0
    subprocess.run(["git", "tag", "v2026.12.24"], cwd=root, check=True)
    # The tag is on this very commit: a re-run of a release that stopped partway may finish it.
    assert rv.main(["release"], root, today=DAY) == 0
    # A pull request still may not reuse it.
    assert rv.main(["check"], root, today=DAY) == 1


def test_release_refuses_a_version_tagged_on_another_commit(tmp_path: Path) -> None:
    root = _repo(tmp_path, "2026.12.24")
    subprocess.run(["git", "tag", "v2026.12.24", "HEAD~1"], cwd=root, check=True)
    assert rv.main(["release"], root, today=DAY) == 1


def test_every_changelog_section_has_its_date() -> None:
    """Every section carries its date: the pull request dates its own section (docs/VERSIONS.md),
    so none reads "unreleased" once it is on main. A version folded into a later release says so
    instead."""
    heads = re.findall(
        r"^## \[(\d+\.\d+\.\d+(?:\.\d+)?)\] - (.+)$", (ROOT / "CHANGELOG.md").read_text(), re.M
    )
    assert heads
    dated = r"\d{4}-\d{2}-\d{2}|not released on its own, included in \d+\.\d+\.\d+(?:\.\d+)?"
    undated = [v for v, when in heads if not re.fullmatch(dated, when.strip())]
    assert undated == []


@pytest.mark.parametrize(
    ("version", "ok"),
    [
        ("2026.12.23", False),
        ("2026.12.24", True),
        ("2026.12.24.1", True),
        ("2026.12.31", True),
        ("2027.01.01", False),
        ("2099.01.01", False),
    ],
)
def test_a_pull_request_carries_a_day_from_today_to_a_week_ahead(
    tmp_path: Path, version: str, ok: bool
) -> None:
    root = _repo(tmp_path, version)
    assert (rv.main(["check"], root, today=DAY) == 0) is ok


@pytest.mark.parametrize(
    ("version", "ok"), [("2026.12.23", False), ("2026.12.24", True), ("2026.12.25", False)]
)
def test_a_release_happens_only_on_its_own_day(tmp_path: Path, version: str, ok: bool) -> None:
    root = _repo(tmp_path, version)
    assert (rv.main(["release"], root, today=DAY) == 0) is ok
    tags = subprocess.run(["git", "tag"], cwd=root, capture_output=True, text=True, check=True).stdout
    assert tags == ""


def test_a_rerun_of_a_claimed_release_finishes_on_a_later_day(tmp_path: Path) -> None:
    root = _repo(tmp_path, "2026.12.24")
    assert rv.main(["release"], root, today=DAY) == 0
    subprocess.run(["git", "tag", "v2026.12.24"], cwd=root, check=True)
    assert rv.main(["release"], root, today=date(2026, 12, 26)) == 0


def test_set_then_release_on_the_day_it_moved_to(tmp_path: Path) -> None:
    root = _tree(tmp_path, "2026.12.24")
    subprocess.run(["git", "init", "-q"], cwd=root, check=True)
    subprocess.run(
        [
            "git",
            "-c",
            "user.name=t",
            "-c",
            "user.email=t@example.test",
            "commit",
            "-qm",
            "c",
            "--allow-empty",
        ],
        cwd=root,
        check=True,
    )
    later = date(2026, 12, 27)
    assert rv.main(["release"], root, today=later) == 1
    assert rv.main(["set", "2026.12.27"], root) == 0
    assert rv.main(["release"], root, today=later) == 0


def test_release_hands_the_version_and_its_notes_to_the_later_jobs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / "r").mkdir()
    root = _repo(tmp_path / "r", "2026.12.24")
    output = tmp_path / "github_output"
    notes = tmp_path / "notes.md"
    monkeypatch.setenv("GITHUB_OUTPUT", str(output))
    assert rv.main(["release", "--notes", str(notes)], root, today=DAY) == 0
    assert output.read_text() == "version=2026.12.24\n"
    assert notes.read_text() == "- Notes.\n"


def test_the_version_job_sees_every_released_tag() -> None:
    job = (ROOT / ".github/workflows/ci.yml").read_text(encoding="utf-8").split("\n  version:\n")[1]
    job = job.split("\n  claim:\n")[0]
    checkout = job.split("actions/checkout@", 1)[1].split("- id: v", 1)[0]
    assert "fetch-depth: 0" in checkout
