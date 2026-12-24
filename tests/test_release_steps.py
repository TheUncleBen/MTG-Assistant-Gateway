from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest
import yaml

ROOT = Path(__file__).resolve().parent.parent
FLOWS = ROOT / ".github/workflows"
HEAD, OTHER = "a" * 40, "b" * 40
MAIN_ONLY = {
    "ci.yml": ["claim", "android", "image", "release"],
    "forge-image.yml": ["claim", "image"],
    "mystic-forge-image.yml": ["claim", "image"],
}

GH = """#!{python}
import json, os, sys
from pathlib import Path

state = Path(os.environ["STAND_IN"])
have = json.loads((state / "have.json").read_text())
args = sys.argv[1:]
with (state / "calls").open("a") as f:
    f.write("gh " + " ".join(args) + "\\n")
fields = dict(args[i + 1].split("=", 1) for i, a in enumerate(args) if a == "-f")
if args[0] == "release":
    if args[1] == "view":
        sys.exit(0 if args[2] in have["releases"] else 1)
    if "--notes-file" in args:
        (state / "notes.md").write_text(Path(args[args.index("--notes-file") + 1]).read_text())
    sys.exit(0)
path = next(a for a in args[1:] if a.startswith("repos/"))
if fields:
    if fields["ref"] in have["refs"]:
        sys.exit("Reference already exists")
    sys.exit(0)
if "matching-refs" in path:
    print("\\n".join(r for r in have["refs"] if r.startswith("refs/tags/v")))
    sys.exit(0)
if have["down"] and have["down"] in path:
    sys.exit("error connecting to api.github.com")
if "/git/tags/" in path:
    print(path.rsplit("/", 1)[1].removeprefix("tag-"))
    sys.exit(0)
ref = "refs/" + path.split("/git/ref/")[1]
if ref not in have["refs"]:
    print('{"message":"Not Found","status":"404"}')
    sys.exit("gh: Not Found (HTTP 404)")
sha = have["refs"][ref]
kind = "tag" if sha.startswith("tag-") else "commit"
print(kind + " " + sha if ".object.type" in " ".join(args) else sha)
"""
DOCKER = '#!/bin/sh\necho "docker $*" >> "$STAND_IN/calls"\n'
DATE = '#!/bin/sh\n[ "$*" = "-u +%Y.%m.%d" ] || exit 9\necho "$TODAY"\n'


def _jobs(flow: str) -> dict[str, Any]:
    return yaml.safe_load((FLOWS / flow).read_text(encoding="utf-8"))["jobs"]


def _script(flow: str, job: str, starts: str) -> str:
    steps = [s for s in _jobs(flow)[job]["steps"] if "run" in s]
    found = [s["run"] for s in steps if s.get("name", s.get("id", "")).startswith(starts)]
    assert len(found) == 1, f"{flow} {job} {starts}"
    return found[0]


class StandIn:
    def __init__(self, folder: Path) -> None:
        self.folder = folder
        self.bin = folder / "bin"
        self.runner = folder / "runner"
        for d in (self.bin, self.runner):
            d.mkdir()
        for name, text in (
            ("gh", GH.replace("{python}", sys.executable)),
            ("docker", DOCKER),
            ("date", DATE),
        ):
            (self.bin / name).write_text(text)
            (self.bin / name).chmod(0o755)

    def run(
        self, script: str, refs: dict[str, str], releases: tuple[str, ...] = (), down: str = "", **env: str
    ):
        have = {"refs": refs, "releases": releases, "down": down}
        (self.folder / "have.json").write_text(json.dumps(have))
        for name in ("calls", "out", "summary"):
            (self.folder / name).write_text("")
        done = subprocess.run(
            ["bash", "--noprofile", "--norc", "-eo", "pipefail", "-c", script],
            env={
                "PATH": f"{self.bin}:{os.environ['PATH']}",
                "STAND_IN": str(self.folder),
                "RUNNER_TEMP": str(self.runner),
                "GITHUB_OUTPUT": str(self.folder / "out"),
                "GITHUB_STEP_SUMMARY": str(self.folder / "summary"),
                "GITHUB_REPOSITORY": "example/gateway",
                "GITHUB_SHA": HEAD,
                **env,
            },
            capture_output=True,
            text=True,
            timeout=60,
        )
        return done, (self.folder / "calls").read_text().splitlines(), (self.folder / "out").read_text()


@pytest.fixture
def stand_in(tmp_path: Path) -> StandIn:
    return StandIn(tmp_path)


def test_the_main_only_jobs_are_the_ones_rehearsed() -> None:
    for flow in FLOWS.glob("*.yml"):
        jobs = _jobs(flow.name)
        main_only = [
            name
            for name, job in jobs.items()
            if "github.ref == 'refs/heads/main'" in str(job.get("if", ""))
            or str(job.get("if", "")) == "github.event_name == 'push'"
        ]
        assert main_only == MAIN_ONLY.get(flow.name, []), flow.name


def _uses(jobs: dict[str, Any], names: list[str]) -> set[str]:
    return {s["uses"] for n in names for s in jobs[n].get("steps", []) if "uses" in s}


def test_every_add_on_of_a_main_only_job_also_runs_before_the_merge() -> None:
    rehearsal = _jobs("release-rehearsal.yml")
    before = _uses(rehearsal, list(rehearsal)) | _uses(_jobs("ci.yml"), ["android-check"])
    needed = {u for flow, names in MAIN_ONLY.items() for u in _uses(_jobs(flow), names)}
    assert needed and needed <= before


def test_the_rehearsal_uses_the_same_helpers_and_publishes_nothing() -> None:
    text = (FLOWS / "release-rehearsal.yml").read_text(encoding="utf-8")
    rights = re.findall(r"^ +(?:contents|packages|actions): (\w+)$", text, re.M)
    assert rights and set(rights) == {"read"}
    assert "push: true" not in text and "imagetools create" not in text and "ANDROID_" not in text
    for flow, names in MAIN_ONLY.items():
        for step in (s for n in names for s in _jobs(flow)[n].get("steps", [])):
            pins = [v for v in step.get("with", {}).values() if "@sha256:" in str(v)]
            assert all(p in text for p in pins)


def test_the_gateway_tag_is_claimed_once(stand_in: StandIn) -> None:
    script = _script("ci.yml", "claim", "Create tag")
    tag = "refs/tags/v2026.12.24"
    env = {"VERSION": "2026.12.24", "TODAY": "2026.12.24"}
    done, calls, _ = stand_in.run(script, {}, **env)
    assert done.returncode == 0, done.stderr
    assert calls[-1] == f"gh api repos/example/gateway/git/refs -f ref={tag} -f sha={HEAD}"
    done, calls, _ = stand_in.run(script, {tag: HEAD}, **env)
    assert done.returncode == 0 and "a re-run" in done.stdout and not _writes(calls)
    done, _, _ = stand_in.run(script, {tag: OTHER}, **env)
    assert done.returncode == 1 and "belongs to another commit" in done.stdout
    assert stand_in.run(script, {}, VERSION="0.7.48", TODAY="2026.12.24")[0].returncode == 1


def _writes(calls: list[str]) -> list[str]:
    return [c for c in calls if " -f " in c]


@pytest.mark.parametrize("version", ["2026.12.24", "2026.12.24.1"])
def test_failed_jobs_run_again_after_midnight_release_nothing(stand_in: StandIn, version: str) -> None:
    script = _script("ci.yml", "claim", "Create tag")
    done, calls, _ = stand_in.run(script, {}, VERSION=version, TODAY="2026.12.25")
    assert done.returncode == 1 and "is not today (2026.12.25 UTC)" in done.stdout
    assert not _writes(calls)
    done, calls, _ = stand_in.run(script, {}, VERSION=version, TODAY="2026.12.24")
    assert done.returncode == 0 and len(_writes(calls)) == 1


def test_a_claimed_release_is_finished_on_a_later_day(stand_in: StandIn) -> None:
    script = _script("ci.yml", "claim", "Create tag")
    env = {"VERSION": "2026.12.24", "TODAY": "2026.12.25"}
    for at in (HEAD, f"tag-{HEAD}"):
        done, calls, _ = stand_in.run(script, {"refs/tags/v2026.12.24": at}, **env)
        assert done.returncode == 0 and "a re-run" in done.stdout and not _writes(calls)
    done, calls, _ = stand_in.run(script, {"refs/tags/v2026.12.24": f"tag-{OTHER}"}, **env)
    assert done.returncode == 1 and "is not today" in done.stdout and not _writes(calls)


@pytest.mark.parametrize("down", ["/git/ref/", "/git/tags/"])
def test_a_tag_that_cannot_be_read_asks_for_another_run(stand_in: StandIn, down: str) -> None:
    script = _script("ci.yml", "claim", "Create tag")
    refs = {"refs/tags/v2026.12.24": f"tag-{HEAD}"}
    for today in ("2026.12.24", "2026.12.25"):
        done, calls, _ = stand_in.run(script, refs, down=down, VERSION="2026.12.24", TODAY=today)
        assert done.returncode == 1 and "run the failed jobs again" in done.stdout
        assert "error connecting" in done.stdout and "is not today" not in done.stdout
        assert not _writes(calls)


@pytest.mark.parametrize(
    ("flow", "tag"),
    [("forge-image.yml", "forge-2.0.16-mag1"), ("mystic-forge-image.yml", "mystic-forge-1-m")],
)
def test_an_engine_image_is_built_only_by_the_commit_that_claims_it(
    stand_in: StandIn, flow: str, tag: str
) -> None:
    script = _script(flow, "claim", "claim")
    short = tag.removeprefix("mystic-").removeprefix("forge-")
    ref = f"refs/tags/{tag}"
    for refs, built in (({}, "true"), ({ref: HEAD}, "true"), ({ref: OTHER}, "false")):
        done, calls, out = stand_in.run(script, refs, TAG=short)
        assert done.returncode == 0, done.stderr
        assert out == f"build={built}\n" and f"ref={ref}" in calls[0]
    assert stand_in.run(script, {}, TAG="bad tag")[0].returncode == 1


def test_latest_moves_only_to_the_newest_version(stand_in: StandIn) -> None:
    script = _script("ci.yml", "image", "Move latest")
    env = {"IMAGE_NAME": "ghcr.io/example/gateway", "VERSION": "2026.12.24"}
    old = {"refs/tags/v0.7.47": OTHER, "refs/tags/v2026.12.24": HEAD}
    done, calls, _ = stand_in.run(script, old, **env)
    assert done.returncode == 0, done.stderr
    move = "docker buildx imagetools create -t ghcr.io/example/gateway:latest ghcr.io/example/gateway:"
    assert calls[-1] == move + "2026.12.24"
    done, calls, _ = stand_in.run(script, {**old, "refs/tags/v2026.12.24.1": OTHER}, **env)
    assert done.returncode == 0 and not [c for c in calls if c.startswith("docker")]


@pytest.mark.parametrize("app", [True, False])
def test_the_release_step_makes_the_branch_and_the_release(stand_in: StandIn, app: bool) -> None:
    script = _script("ci.yml", "release", "Branch and GitHub release")
    (stand_in.runner / "notes").mkdir()
    (stand_in.runner / "notes/notes.md").write_text("What changed\n")
    if app:
        (stand_in.runner / "app").mkdir()
        for name in ("mtg-assistant-gateway-release.apk", "mtg-assistant-gateway-release.aab"):
            (stand_in.runner / "app" / name).write_text("app")
    env = {"VERSION": "2026.12.24", "CERT": "c" * 64 if app else "", "IMAGE_NAME": "ghcr.io/Example/Gateway"}
    done, calls, _ = stand_in.run(script, {}, **env)
    assert done.returncode == 0, done.stderr
    assert f"ref=refs/heads/release/2026.12.24 -f sha={HEAD}" in calls[0]
    assert calls[-1].startswith("gh release create v2026.12.24 -R example/gateway --verify-tag")
    assert (".apk" in calls[-1]) is app
    notes = (stand_in.folder / "notes.md").read_text()
    assert notes.startswith("What changed\n") and "`ghcr.io/example/gateway:2026.12.24`" in notes
    assert ("SHA-256" in notes) is app
    again, calls, _ = stand_in.run(script, {"refs/heads/release/2026.12.24": HEAD}, ("v2026.12.24",), **env)
    assert again.returncode == 0, again.stderr
    assert any(c.startswith("gh release edit v2026.12.24") for c in calls)
    assert not any("release create" in c for c in calls)
    taken, _, _ = stand_in.run(script, {"refs/heads/release/2026.12.24": OTHER}, **env)
    assert taken.returncode == 1 and "exists on another commit" in taken.stdout
