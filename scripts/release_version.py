"""The version rules CI enforces (docs/VERSIONS.md).

    python3 scripts/release_version.py check     # pull requests: VERSION is above every released version
    python3 scripts/release_version.py release   # main: VERSION is not released yet (or its tag is this
                                                 # very commit, a re-run); print the release facts
    python3 scripts/release_version.py set 2026.12.26   # move this release to another day

VERSION (one line, the UTC release date YYYY.MM.DD, or YYYY.MM.DD.N for the Nth extra release that day)
is the single source of the version. Released versions are the repository's v* tags (0.x.y before the
dated releases), so the checkout needs them (actions/checkout with fetch-depth: 0). Both commands also
need a "## [YYYY.MM.DD] - YYYY-MM-DD" section in CHANGELOG.md dated the version's day. ``release``
writes version= to $GITHUB_OUTPUT when it is set, and the changelog section to the file given by --notes.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SEMVER = re.compile(r"(0|[1-9][0-9]{0,5})\.(0|[1-9][0-9]{0,5})\.(0|[1-9][0-9]{0,5})")
DATED = re.compile(r"([0-9]{4})\.([0-9]{2})\.([0-9]{2})(?:\.([1-9][0-9]?))?")
MANIFESTS = ("plugin/*/plugin.json", "plugin/*/.claude-plugin/plugin.json")


def parse_dated(text: str) -> tuple[int, int, int, int] | None:
    m = DATED.fullmatch(text)
    if not m:
        return None
    year, month, day = int(m[1]), int(m[2]), int(m[3])
    try:
        date(year, month, day)
    except ValueError:
        return None
    return (year, month, day, int(m[4] or 0)) if year >= 2000 else None


def parse(text: str) -> tuple[int, int, int, int] | None:
    if (v := parse_dated(text)) is not None:
        return v
    m = SEMVER.fullmatch(text)
    return (int(m[1]), int(m[2]), int(m[3]), 0) if m and not DATED.fullmatch(text) else None


def show(v: tuple[int, int, int, int]) -> str:
    if v[0] >= 2000 and parse_dated(f"{v[0]:04d}.{v[1]:02d}.{v[2]:02d}"):
        return f"{v[0]:04d}.{v[1]:02d}.{v[2]:02d}" + (f".{v[3]}" if v[3] else "")
    return f"{v[0]}.{v[1]}.{v[2]}"


def android_code(version: str) -> int:
    v = parse(version)
    if v is None:
        raise ValueError(version)
    if parse_dated(version):
        year, month, day, n = v
        return ((year * 10_000 + month * 100 + day) - 20_000_000) * 100 + n
    return v[0] * 1_000_000 + v[1] * 1_000 + v[2]


def read_version(root: Path = ROOT) -> str:
    raw = (root / "VERSION").read_text(encoding="utf-8")
    version = raw.strip()
    if raw not in (version, version + "\n") or parse_dated(version) is None:
        raise SystemExit(
            "VERSION must hold one line like 2026.12.24 (2026.12.24.1 for a second release that day), "
            f"not {raw!r}"
        )
    return version


def released(root: Path = ROOT) -> list[tuple[int, int, int, int]]:
    out = subprocess.run(
        ["git", "tag", "--list", "v*"], cwd=root, check=True, capture_output=True, text=True
    ).stdout
    versions = [parse(t[1:]) for t in out.split()]
    return sorted(v for v in versions if v is not None)


def tag_commit(version: str, root: Path = ROOT) -> str | None:
    """The commit the tag v<version> points at, or None when there is no such tag."""
    out = subprocess.run(
        ["git", "rev-parse", "-q", "--verify", f"refs/tags/v{version}^{{commit}}"],
        cwd=root,
        capture_output=True,
        text=True,
    )
    if out.returncode != 0:
        return None
    return out.stdout.strip() or None


def head_commit(root: Path = ROOT) -> str:
    return subprocess.run(
        ["git", "rev-parse", "HEAD"], cwd=root, check=True, capture_output=True, text=True
    ).stdout.strip()


def changelog_section(version: str, root: Path = ROOT) -> str:
    text = (root / "CHANGELOG.md").read_text(encoding="utf-8")
    m = re.search(rf"^## \[{re.escape(version)}\]([^\n]*)\n(.*?)(?=^## |^\[[^\]]+\]: |\Z)", text, re.S | re.M)
    if not m or not m.group(2).strip():
        raise SystemExit(f"CHANGELOG.md has no '## [{version}]' section with notes; add one")
    day = parse_dated(version)
    if day is not None and m.group(1).strip() != f"- {day[0]:04d}-{day[1]:02d}-{day[2]:02d}":
        raise SystemExit(
            f"CHANGELOG.md's '## [{version}]' heading must end with ' - {version[:10].replace('.', '-')}'"
        )
    return m.group(2).strip() + "\n"


def check(version: str, tags: list[tuple[int, int, int, int]]) -> str | None:
    v = parse(version)
    assert v is not None
    if v in tags:
        return f"version {version} is already released; raise VERSION (docs/VERSIONS.md)"
    if tags and v < tags[-1]:
        return f"VERSION {version} is below the newest release {show(tags[-1])}; raise it (docs/VERSIONS.md)"
    return None


def set_version(new: str, root: Path = ROOT) -> None:
    if parse_dated(new) is None:
        raise SystemExit(f"{new!r} is not a date version like 2026.12.24 or 2026.12.24.1")
    old = (root / "VERSION").read_text(encoding="utf-8").strip()
    if parse(old) is None:
        raise SystemExit(f"VERSION holds {old!r}, not a version")
    day = new[:10].replace(".", "-")
    changelog = root / "CHANGELOG.md"
    text = changelog.read_text(encoding="utf-8")
    first = re.search(r"^## \[([^\]]+)\][^\n]*$", text, re.M)
    if not first or first[1] not in (old, new):
        raise SystemExit(f"the newest section of CHANGELOG.md must be '## [{old}]' to move it")
    changelog.write_text(
        text[: first.start()] + f"## [{new}] - {day}" + text[first.end() :], encoding="utf-8"
    )
    (root / "VERSION").write_text(new + "\n", encoding="utf-8")
    for rel, pattern in (
        ("pyproject.toml", r'^version = "[^"]*"$'),
        ("src/mtg_gateway/__init__.py", r'^__version__ = "[^"]*"$'),
    ):
        path = root / rel
        line = pattern.split(" = ")[0].lstrip("^")
        updated, n = re.subn(
            pattern, f'{line} = "{new}"', path.read_text(encoding="utf-8"), count=1, flags=re.M
        )
        if n != 1:
            raise SystemExit(f"{rel} has no version line")
        path.write_text(updated, encoding="utf-8")
    files = [root / ".claude-plugin" / "marketplace.json"]
    files += [path for pattern in MANIFESTS for path in sorted(root.glob(pattern))]
    for path in files:
        raw = path.read_text(encoding="utf-8")
        updated, n = re.subn(rf'("version"\s*:\s*)"{re.escape(old)}"', rf'\g<1>"{new}"', raw)
        if n == 0:
            raise SystemExit(f"{path.relative_to(root)} has no version {old}")
        json.loads(updated)
        path.write_text(updated, encoding="utf-8")


def main(argv: list[str] | None = None, root: Path = ROOT) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("command", choices=["check", "release", "set", "code"])
    ap.add_argument("new", nargs="?", help="set: the new version")
    ap.add_argument("--notes", type=Path, help="release: write the changelog section here")
    args = ap.parse_args(argv)
    if args.command == "set":
        if not args.new:
            ap.error("set needs the new version")
        set_version(args.new, root)
        print(
            f"version {read_version(root)}: VERSION, CHANGELOG.md, pyproject.toml, __init__.py "
            "and the plugin files"
        )
        return 0
    version = read_version(root)
    if args.command == "code":
        print(android_code(version))
        return 0
    tags = released(root)
    if args.command == "release" and tag_commit(version, root) == head_commit(root):
        # This commit already claimed its version (a re-run of a release that stopped partway).
        tags = [t for t in tags if t != parse(version)]
    problem = check(version, tags)
    if problem:
        print(f"::error::{problem}")
        return 1
    notes = changelog_section(version, root)
    print(f"version {version}: not released by another commit, changelog section found")
    if args.command == "release":
        if args.notes:
            args.notes.write_text(notes, encoding="utf-8")
        out = os.environ.get("GITHUB_OUTPUT")
        if out:
            with open(out, "a", encoding="utf-8") as f:
                f.write(f"version={version}\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
