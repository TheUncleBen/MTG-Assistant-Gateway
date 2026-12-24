from __future__ import annotations

import hashlib
import os
import re
import subprocess
import tomllib
from fnmatch import fnmatch
from pathlib import Path
from typing import Any

import pytest
import yaml

ROOT = Path(__file__).resolve().parent.parent
FLOWS: dict[str, dict[Any, Any]] = {
    p.stem: yaml.safe_load(p.read_text(encoding="utf-8"))
    for p in sorted((ROOT / ".github/workflows").glob("*.yml"))
}
SHA = "a" * 40
Job = dict[str, Any]
Step = dict[str, Any]


def _triggers(flow: str) -> dict[str, Any]:
    return FLOWS[flow][True]


def _jobs() -> list[tuple[str, str, Job]]:
    return [(flow, name, job) for flow, doc in FLOWS.items() for name, job in doc["jobs"].items()]


def _steps() -> list[tuple[str, str, Step]]:
    return [(flow, name, step) for flow, name, job in _jobs() for step in job.get("steps", [])]


def _step(flow: str, job: str, *words: str) -> Step:
    found = [s for s in FLOWS[flow]["jobs"][job]["steps"] if all(w in s.get("run", "") for w in words)]
    assert len(found) == 1, (flow, job, words, len(found))
    return found[0]


def _eval(expr: str, ctx: dict[str, Any]) -> Any:
    token = re.compile(r"'[^']*'|&&|\|\||==|!=|!|\(|\)|,|[A-Za-z_][\w.-]*|\s+")
    words = {"&&": " and ", "||": " or ", "!": " not "}
    out: list[str] = []
    pos = 0
    text = expr.strip().removeprefix("${{").removesuffix("}}").strip()
    while pos < len(text):
        m = token.match(text, pos)
        assert m, (expr, text[pos:])
        t, pos = m.group(0), m.end()
        if t in words:
            out.append(words[t])
        elif (t[0].isalpha() or t[0] == "_") and not text[pos:].startswith("("):
            out.append(f"v({t!r})")
        else:
            out.append(" " if t.isspace() else t)
    return eval("".join(out), {"v": lambda n: ctx.get(n, ""), "cancelled": lambda: False})


def _runs(job: Job, ctx: dict[str, Any]) -> bool:
    cond = str(job.get("if", ""))
    needs = job.get("needs", [])
    needs = [needs] if isinstance(needs, str) else needs
    if not re.search(r"cancelled\(|always\(|failure\(", cond):
        if any(ctx.get(f"needs.{n}.result", "success") != "success" for n in needs):
            return False
    return bool(_eval(cond, ctx)) if cond else True


def _fill(text: str, ctx: dict[str, Any]) -> str:
    return re.sub(r"\$\{\{(.*?)\}\}", lambda m: str(_eval(m.group(1), ctx)), str(text))


def _fake(folder: Path, name: str, body: str) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    (folder / name).write_text("#!/usr/bin/env bash\n" + body)
    (folder / name).chmod(0o755)


def _run(
    script: str, tmp_path: Path, env: dict[str, str] | None = None, cwd: Path | None = None
) -> subprocess.CompletedProcess[str]:
    base = {
        "PATH": f"{tmp_path / 'bin'}:{os.environ['PATH']}",
        "HOME": str(tmp_path / "home"),
        "T": str(tmp_path),
        "RUNNER_TEMP": str(tmp_path),
        "GITHUB_OUTPUT": str(tmp_path / "output"),
        "GITHUB_ENV": str(tmp_path / "env"),
        "GITHUB_STEP_SUMMARY": str(tmp_path / "summary"),
        "GITHUB_REPOSITORY": "o/r",
        "GITHUB_SHA": SHA,
    }
    return subprocess.run(
        ["bash", "--noprofile", "--norc", "-e", "-c", script],
        capture_output=True,
        text=True,
        env={**base, **(env or {})},
        cwd=cwd or tmp_path,
        timeout=60,
    )


def _read(path: Path) -> str:
    return path.read_text() if path.exists() else ""


def _outputs(tmp_path: Path) -> dict[str, str]:
    return dict(line.split("=", 1) for line in _read(tmp_path / "output").split())


@pytest.mark.parametrize(
    "changed",
    [
        "src/mtg_gateway/notify.py",
        "android/app/build.gradle.kts",
        "android/scripts/push-test.sh",
        ".github/workflows/android-push-test.yml",
    ],
)
def test_the_push_test_runs_for_every_change_to_what_it_tests(changed: str) -> None:
    assert (ROOT / changed).exists()
    paths = _triggers("android-push-test")["pull_request"]["paths"]
    assert any(fnmatch(changed, p.replace("**", "*")) for p in paths)


def test_the_runner_grants_kvm_before_the_emulator_starts(tmp_path: Path) -> None:
    steps = FLOWS["android-push-test"]["jobs"]["push-test"]["steps"]
    boot = next(i for i, s in enumerate(steps) if "-no-window" in s.get("run", ""))
    fake = tmp_path / "bin"
    _fake(fake, "sudo", 'echo "$*" >> "$T/sudo"\nif [ "$1" = tee ]; then cat > "$T/rule"; fi\n')
    for step in steps[:boot]:
        if "sudo " in step.get("run", ""):
            assert _run(step["run"], tmp_path).returncode == 0
    rule, calls = _read(tmp_path / "rule"), _read(tmp_path / "sudo")
    assert 'KERNEL=="kvm"' in rule and 'MODE="0666"' in rule
    assert "udevadm control --reload-rules" in calls and "udevadm trigger --name-match=kvm" in calls


def _emulator(tmp_path: Path, pointer: str, emulator: str) -> subprocess.CompletedProcess[str]:
    sdk = tmp_path / "sdk"
    tools = sdk / "cmdline-tools/latest/bin"
    _fake(tools, "sdkmanager", "exit 0\n")
    _fake(
        tools,
        "avdmanager",
        f'echo "$ANDROID_AVD_HOME" > "$T/made-in"\nmkdir -p "{pointer}"\ntouch "{pointer}/push.ini"\n',
    )
    _fake(
        sdk / "emulator",
        "emulator",
        'case "$1" in\n'
        '-list-avds) [ -f "$ANDROID_AVD_HOME/push.ini" ] && echo push; exit 0 ;;\n'
        "-accel-check) exit 0 ;;\n"
        "esac\n"
        f'echo "$ANDROID_AVD_HOME" > "$T/started-in"\n{emulator}\n',
    )
    _fake(sdk / "platform-tools", "adb", '[ -f "$T/booted" ] && echo 1\nexit 0\n')
    _fake(tmp_path / "bin", "sleep", 'echo >> "$T/waits"\nexec /bin/sleep 0.02\n')
    step = _step("android-push-test", "push-test", "-no-window")
    ctx = {"runner.temp": str(tmp_path)}
    env = {k: _fill(v, ctx) for k, v in step["env"].items()}
    return _run(step["run"], tmp_path, {**env, "ANDROID_HOME": str(sdk)})


@pytest.mark.parametrize("pointer", ["$ANDROID_AVD_HOME", "$HOME/.android/avd"])
def test_the_emulator_finds_the_virtual_device_wherever_the_tool_wrote_it(
    tmp_path: Path, pointer: str
) -> None:
    out = _emulator(tmp_path, pointer, 'touch "$T/booted"; exec /bin/sleep 1')
    assert out.returncode == 0, out.stdout + out.stderr
    assert _read(tmp_path / "made-in") == _read(tmp_path / "started-in") != ""


def test_the_boot_wait_stops_at_once_when_the_emulator_quits(tmp_path: Path) -> None:
    out = _emulator(tmp_path, "$ANDROID_AVD_HOME", "exit 1")
    assert out.returncode != 0
    assert "the emulator stopped" in out.stdout
    assert _read(tmp_path / "waits").count("\n") < 60


def _group(flow: str, ctx: dict[str, Any]) -> str:
    return _fill(FLOWS[flow]["concurrency"]["group"], ctx)


def _cancels(flow: str, ctx: dict[str, Any]) -> bool:
    value = FLOWS[flow]["concurrency"]["cancel-in-progress"]
    return value if isinstance(value, bool) else bool(_eval(value, ctx))


def _run_ctx(event: str, n: int, pr: int | str = "") -> dict[str, Any]:
    return {
        "github.event_name": event,
        "github.event.pull_request.number": pr,
        "github.ref": f"refs/pull/{pr}/merge" if pr else "refs/heads/main",
        "github.sha": str(n) * 40,
        "github.run_id": str(n),
    }


STOPPABLE = [f for f, d in FLOWS.items() if "concurrency" in d and f != "full-sweep"]


@pytest.mark.parametrize("flow", STOPPABLE)
def test_only_a_newer_push_to_the_same_pull_request_stops_or_queues_behind_a_run(flow: str) -> None:
    first, second = (_run_ctx("pull_request", n, pr=7) for n in (1, 2))
    assert _group(flow, first) == _group(flow, second)
    assert _cancels(flow, second)
    assert _group(flow, first) != _group(flow, _run_ctx("pull_request", 3, pr=8))
    for event in ("push", "workflow_dispatch"):
        if event not in _triggers(flow) or flow == "release-rehearsal":
            continue
        first, second = (_run_ctx(event, n) for n in (1, 2))
        assert _group(flow, first) != _group(flow, second), event
        assert not _cancels(flow, second), event


WRITERS = {
    ("ci", "claim", "contents"),
    ("ci", "image", "packages"),
    ("ci", "release", "contents"),
    ("forge-image", "claim", "contents"),
    ("forge-image", "image", "packages"),
    ("forge-update", "check", "issues"),
    ("mystic-forge-image", "claim", "contents"),
    ("mystic-forge-image", "image", "packages"),
}


def test_the_token_is_read_only_except_in_the_jobs_that_claim_and_publish() -> None:
    writers = set()
    for flow, name, job in _jobs():
        assert FLOWS[flow]["permissions"]["contents"] == "read", flow
        for scope, level in job.get("permissions", FLOWS[flow]["permissions"]).items():
            if level == "write":
                writers.add((flow, name, scope))
    assert writers == WRITERS


def _publishes(job: Job) -> bool:
    perms = job.get("permissions", {})
    return "environment" in job or "write" in (perms.get("contents"), perms.get("packages"))


@pytest.mark.parametrize(
    ("flow", "name"), [(f, n) for f, n, j in _jobs() if _publishes(j)], ids=lambda x: str(x)
)
def test_nothing_is_signed_or_published_outside_main(flow: str, name: str) -> None:
    job = FLOWS[flow]["jobs"][name]
    needs = job.get("needs", [])
    ok = {f"needs.{n}.result": "success" for n in ([needs] if isinstance(needs, str) else needs)}
    elsewhere = [_run_ctx("pull_request", 1, pr=7), _run_ctx("workflow_dispatch", 1)]
    elsewhere[1]["github.ref"] = "refs/heads/topic"
    for ctx in elsewhere:
        if ctx["github.event_name"] in _triggers(flow):
            assert not _runs(job, {**ctx, **ok}), ctx["github.event_name"]
    if "push" in _triggers(flow):
        assert _triggers(flow)["push"]["branches"] == ["main"]
        assert _runs(job, {**_run_ctx("push", 1), **ok, "needs.claim.outputs.build": "true"})


def test_a_pull_request_never_runs_an_emulated_build() -> None:
    emulated = [
        (flow, job)
        for flow, _name, job in _jobs()
        if any("setup-qemu-action" in s.get("uses", "") for s in job.get("steps", []))
    ]
    assert emulated
    for flow, job in emulated:
        if "pull_request" not in _triggers(flow):
            continue
        needs = job.get("needs", [])
        ctx = _run_ctx("pull_request", 1, pr=7)
        ctx.update({f"needs.{n}.result": "success" for n in needs})
        ctx.update({"needs.changes.outputs.docs_only": "false"})
        assert not _runs(job, ctx), flow


def _diff(tmp_path: Path, flow: str, files: list[str]) -> dict[str, str]:
    listing = "".join(f + "\n" for f in files)
    (tmp_path / "files").write_text(listing)
    _fake(tmp_path / "bin", "git", 'cat "$T/files"\n')
    step = _step(flow, "changes", "git diff")
    out = _run(step["run"], tmp_path, {"EVENT": "pull_request", "BASE": "b", "HEAD": "h"})
    assert out.returncode == 0, out.stderr
    written = _outputs(tmp_path)
    ctx = {f"steps.{step['id']}.outputs.{k}": v for k, v in written.items()}
    return {k: _fill(v, ctx) for k, v in FLOWS[flow]["jobs"]["changes"]["outputs"].items()}


@pytest.mark.parametrize(
    ("files", "image_built", "app_checked"),
    [
        (["docs/a.md", "README.md"], False, False),
        (["docs/pictures/a.png"], False, False),
        (["plugin/a/skills/b/SKILL.md"], True, False),
        (["src/mtg_gateway/app.py", "docs/a.md"], True, False),
        (["android/app/build.gradle.kts"], False, True),
    ],
)
def test_only_changes_that_reach_the_image_build_it(
    tmp_path: Path, files: list[str], image_built: bool, app_checked: bool
) -> None:
    outputs = _diff(tmp_path, "ci", files)
    ctx = _run_ctx("pull_request", 1, pr=7)
    ctx.update({f"needs.changes.outputs.{k}": v for k, v in outputs.items()})
    jobs = FLOWS["ci"]["jobs"]
    assert _runs(jobs["smoke"], ctx) is image_built
    assert _runs(jobs["android-check"], ctx) is app_checked


@pytest.mark.parametrize(("flow", "name"), [("ci", "android-check"), ("ci", "smoke"), ("e2e", "e2e")])
def test_a_draft_pull_request_is_skipped_until_it_is_marked_ready(flow: str, name: str) -> None:
    job = FLOWS[flow]["jobs"][name]
    ctx = _run_ctx("pull_request", 1, pr=7)
    ctx.update(
        {
            "needs.changes.outputs.android": "true",
            "needs.changes.outputs.docs_only": "false",
            "needs.changes.outputs.relevant": "true",
        }
    )
    assert _runs(job, {**ctx, "github.event.pull_request.draft": False})
    assert not _runs(job, {**ctx, "github.event.pull_request.draft": True})
    assert "ready_for_review" in _triggers(flow)["pull_request"]["types"]


@pytest.mark.parametrize(
    ("files", "relevant"),
    [([], "true"), (["docs/a.md"], "false"), (["src/mtg_gateway/app.py"], "true")],
)
def test_the_end_to_end_suite_runs_when_the_diff_is_empty(
    tmp_path: Path, files: list[str], relevant: str
) -> None:
    assert _diff(tmp_path, "e2e", files)["relevant"] == relevant


def test_every_action_is_pinned_to_a_full_commit() -> None:
    used = [s["uses"] for _f, _j, s in _steps() if "uses" in s]
    assert used
    assert [u for u in used if not re.fullmatch(r"[\w./-]+@[0-9a-f]{40}", u)] == []


@pytest.mark.parametrize("code", [0, 1])
def test_a_pull_request_fails_when_the_release_check_refuses_its_version(tmp_path: Path, code: int) -> None:
    _fake(tmp_path / "bin", "python3", f'echo "$*" >> "$T/calls"\nexit {code}\n')
    step = _step("ci", "version", "release_version.py")
    out = _run(step["run"], tmp_path, {"EVENT": "pull_request"})
    assert _read(tmp_path / "calls") == "scripts/release_version.py check\n"
    assert out.returncode == code


def _needed(flow: str, name: str) -> set[str]:
    needs = FLOWS[flow]["jobs"][name].get("needs", [])
    needs = [needs] if isinstance(needs, str) else needs
    return set(needs).union(*[_needed(flow, n) for n in needs])


def _on_oldest_python() -> list[str]:
    spec = tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]["requires-python"]
    oldest = re.search(r">=([\d.]+)", spec)
    assert oldest
    return [
        name
        for name, job in FLOWS["ci"]["jobs"].items()
        if any(s.get("with", {}).get("python-version") == oldest.group(1) for s in job.get("steps", []))
    ]


def test_the_oldest_python_that_is_allowed_compiles_and_imports_the_package() -> None:
    jobs = _on_oldest_python()
    assert jobs
    runs = " ".join(s.get("run", "") for n in jobs for s in FLOWS["ci"]["jobs"][n]["steps"])
    assert "compileall -q src" in runs and 'import mtg_gateway.app"' in runs


@pytest.mark.parametrize("name", ["claim", "image", "release"])
def test_nothing_is_tagged_or_published_before_the_oldest_python_passed(name: str) -> None:
    assert set(_on_oldest_python()) & _needed("ci", name)


FAKE_GH_REFS = """echo "$*" >> "$T/calls"
case "$*" in
  *"git/refs -f"*) [ -n "${TAKEN:-}" ] && exit 1; exit 0 ;;
  *"git/tags/"*) echo "$TARGET" ;;
  *"git/ref/"*".object.type"*) echo "$KIND $REF" ;;
  *"git/ref/"*) echo "$REF" ;;
  "release view"*) exit 1 ;;
  "release create"*)
    while [ $# -gt 0 ]; do [ "$1" = --notes-file ] && cp "$2" "$T/notes-seen"; shift; done ;;
esac
"""


@pytest.mark.parametrize(
    ("kind", "ref", "target", "ok"),
    [
        ("commit", SHA, "", True),
        ("commit", "b" * 40, "", False),
        ("tag", "c" * 40, SHA, True),
        ("tag", "c" * 40, "b" * 40, False),
    ],
)
def test_a_version_tag_counts_as_this_commits_by_the_commit_it_leads_to(
    tmp_path: Path, kind: str, ref: str, target: str, ok: bool
) -> None:
    _fake(tmp_path / "bin", "gh", FAKE_GH_REFS)
    step = _step("ci", "claim", "git/refs")
    env = {"VERSION": "2026.12.24", "TAKEN": "1", "KIND": kind, "REF": ref, "TARGET": target}
    out = _run(step["run"], tmp_path, env)
    assert (out.returncode == 0) is ok, out.stdout + out.stderr


def _release(tmp_path: Path, **env: str) -> subprocess.CompletedProcess[str]:
    _fake(tmp_path / "bin", "gh", FAKE_GH_REFS)
    (tmp_path / "notes").mkdir()
    (tmp_path / "notes/notes.md").write_text("Changes\n")
    step = _step("ci", "release", "release create")
    base = {"VERSION": "2026.12.24", "CERT": "", "IMAGE_NAME": "ghcr.io/Owner/app"}
    return _run(step["run"], tmp_path, {**base, **env})


@pytest.mark.parametrize(("ref", "ok"), [(SHA, True), ("b" * 40, False)])
def test_a_release_branch_left_on_another_commit_fails_the_release(
    tmp_path: Path, ref: str, ok: bool
) -> None:
    out = _release(tmp_path, TAKEN="1", REF=ref)
    assert (out.returncode == 0) is ok, out.stdout + out.stderr
    assert ("release create" in _read(tmp_path / "calls")) is ok


def test_the_release_notes_give_the_checksum_of_each_app_file(tmp_path: Path) -> None:
    app = tmp_path / "app"
    app.mkdir()
    files = {"x.apk": b"apk bytes", "x.aab": b"bundle bytes"}
    for name, data in files.items():
        (app / name).write_bytes(data)
    out = _release(tmp_path)
    assert out.returncode == 0, out.stderr
    notes = (tmp_path / "notes-seen").read_text()
    for name, data in files.items():
        lines = [x for x in notes.splitlines() if name in x]
        assert lines and hashlib.sha256(data).hexdigest() in lines[0], (name, notes)


@pytest.mark.parametrize("flow", ["forge-image", "mystic-forge-image"])
@pytest.mark.parametrize(
    ("taken", "ref", "build"),
    [("", "", "true"), ("1", SHA, "true"), ("1", "b" * 40, "false")],
    ids=["new tag", "re-run of the claiming commit", "claimed by an earlier commit"],
)
def test_an_image_tag_is_built_only_for_the_commit_that_claimed_it(
    tmp_path: Path, flow: str, taken: str, ref: str, build: str
) -> None:
    _fake(tmp_path / "bin", "gh", FAKE_GH_REFS)
    step = _step(flow, "claim", "git/refs")
    out = _run(step["run"], tmp_path, {"TAG": "1.0.0-x1", "TAKEN": taken, "REF": ref})
    assert out.returncode == 0, out.stderr
    assert _outputs(tmp_path) == {"build": build}


@pytest.mark.parametrize("flow", ["forge-image", "mystic-forge-image"])
@pytest.mark.parametrize("tag", ["1.0 x", "1.0/../../heads/main", "1.0\nbuild=true", "-x"])
def test_the_claim_job_refuses_a_bad_tag_before_it_touches_the_repository(
    tmp_path: Path, flow: str, tag: str
) -> None:
    _fake(tmp_path / "bin", "gh", FAKE_GH_REFS)
    step = _step(flow, "claim", "git/refs")
    out = _run(step["run"], tmp_path, {"TAG": tag})
    assert out.returncode != 0
    assert not (tmp_path / "calls").exists()


def test_a_hung_browser_test_fails_its_job_within_two_hours() -> None:
    jobs = [
        j
        for _f, _n, j in _jobs()
        if any("playwright install" in s.get("run", "") for s in j.get("steps", []))
    ]
    assert len(jobs) >= 4
    for job in jobs:
        assert 0 < job.get("timeout-minutes", 360) <= 120


def test_one_failing_leg_of_a_matrix_never_stops_the_others() -> None:
    matrices = [(f, n, j["strategy"]) for f, n, j in _jobs() if "matrix" in j.get("strategy", {})]
    assert {f for f, _n, _s in matrices} >= {"ci", "e2e", "full-sweep"}
    for flow, name, strategy in matrices:
        assert strategy.get("fail-fast", True) is False, (flow, name)


def test_a_lint_error_in_the_app_fails_the_android_check(tmp_path: Path) -> None:
    _fake(tmp_path / "android/scripts", "test.sh", "exit 0\n")
    _fake(tmp_path / "android", "gradlew", 'case "$*" in *lint*) exit 1 ;; esac\n')
    step = _step("ci", "android-check", "gradlew")
    assert _run(step["run"], tmp_path).returncode != 0
    _fake(tmp_path / "android", "gradlew", "exit 0\n")
    assert _run(step["run"], tmp_path).returncode == 0


def test_the_signing_key_is_removed_when_the_build_fails(tmp_path: Path) -> None:
    _fake(
        tmp_path / "android/scripts",
        "build.sh",
        'cp "$RELEASE_KEYSTORE" "$T/seen"\nexit 1\n',
    )
    step = _step("ci", "android", "upload.jks", "base64")
    out = _run(step["run"], tmp_path, {"KEYSTORE_B64": "a2V5"})
    assert out.returncode != 0
    assert (tmp_path / "seen").read_text() == "key"
    assert not (tmp_path / "upload.jks").exists()


def test_the_docker_hub_sign_in_runs_only_when_the_owner_set_a_username() -> None:
    logins = [
        s for _f, _j, s in _steps() if "login-action" in s.get("uses", "") and "registry" not in s["with"]
    ]
    assert len(logins) >= 2
    for step in logins:
        assert not _eval(step.get("if", "True"), {"env.DOCKERHUB_USERNAME": ""})
        assert _eval(step.get("if", "True"), {"env.DOCKERHUB_USERNAME": "someone"})


def _from_docker_hub(image: str) -> bool:
    first, _, rest = image.partition("/")
    return not rest or "." not in first or first.endswith("docker.io")


def test_no_workflow_pulls_an_image_from_docker_hub() -> None:
    images = [v for _f, _n, j in _jobs() for k, v in j.get("env", {}).items() if k.endswith("_IMAGE")]
    for _f, _j, step in _steps():
        uses, given = step.get("uses", ""), step.get("with", {})
        if "setup-buildx-action" in uses:
            images.append(given.get("driver-opts", "image=moby/buildkit").partition("image=")[2])
        if "setup-qemu-action" in uses:
            images.append(given.get("image", "tonistiigi/binfmt"))
    assert len(images) > 8
    assert [i for i in images if _from_docker_hub(i)] == []


def test_the_suites_that_cost_minutes_never_run_on_a_push() -> None:
    on_push = {f for f in FLOWS if "push" in _triggers(f)}
    assert on_push == {"ci", "forge-image", "mystic-forge-image", "release-rehearsal"}
    assert _triggers("release-rehearsal")["push"] == {
        "branches-ignore": ["main"],
        "paths": [".github/workflows/release-rehearsal.yml"],
    }


FAKE_DOCKER_LOGS = """echo "$*" >> "$T/calls"
case "$1" in
  ps) for a in "$@"; do case "$a" in name=*) echo "c-${a#name=}" ;; esac; done ;;
  logs)
    shift
    n=1000000
    [ "$1" = --tail ] && { n=$2; shift 2; }
    f="$T/log-$1"
    [ -f "$f" ] && tail -n "$n" "$f"
    ;;
esac
exit 0
"""


def _service_logs(tmp_path: Path, logs: dict[str, list[str]]) -> str:
    for name, lines in logs.items():
        (tmp_path / f"log-c-{name}").write_text("".join(x + "\n" for x in lines))
    _fake(tmp_path / "bin", "docker", FAKE_DOCKER_LOGS)
    step = _step("e2e", "e2e", "docker service ls")
    out = _run(step["run"], tmp_path)
    assert out.returncode == 0, out.stderr
    return out.stdout


def test_service_logs_are_read_from_the_containers_so_the_step_cannot_hang(tmp_path: Path) -> None:
    out = _service_logs(tmp_path, {"mtg_mtg-assistant-gateway": ["gateway said this"]})
    assert "gateway said this" in out
    assert "service logs" not in _read(tmp_path / "calls")


def test_an_early_gateway_warning_is_still_printed_after_a_long_debug_log(tmp_path: Path) -> None:
    lines = ["t WARNING early-trouble"] + [f"t DEBUG line {i}" for i in range(2000)]
    out = _service_logs(tmp_path, {"mtg_mtg-assistant-gateway": lines})
    assert "early-trouble" in out


def test_a_refused_password_stays_in_the_authentik_logs_behind_later_lines(tmp_path: Path) -> None:
    lines = ["login_failed refused-password"]
    lines += ["later event"] * 500
    lines += ['{"path": "/static/a.js"}'] * 2000
    out = _service_logs(tmp_path, {"e2eedge_authentik-server": lines})
    assert "refused-password" in out
    assert "/static/a.js" not in out


@pytest.mark.parametrize("name", ["smoke-arm64", "smoke-amd64"])
@pytest.mark.parametrize(
    ("any_format", "commander", "ok"),
    [("99.60", "99.71", True), ("99.30", "99.71", False), ("99.60", "99.40", False)],
    ids=["what Forge reached", "cards lost overall", "Commander cards lost"],
)
def test_the_coverage_gate_passes_todays_forge_and_blocks_one_that_lost_a_few_tenths(
    tmp_path: Path, name: str, any_format: str, commander: str, ok: bool
) -> None:
    _fake(
        tmp_path / "bin",
        "docker",
        'while [ $# -gt 0 ] && [ "$1" != coverage.py ]; do shift; done\n'
        'share=$ANY; [ "$2" = /tmp/commander.json ] && share=$COMMANDER\n'
        'echo "coverage $share"\n'
        'awk -v s="$share" -v f="$3" "BEGIN { exit !(s >= f) }"\n',
    )
    step = _step("forge-image", name, "coverage.py")
    out = _run(step["run"], tmp_path, {"ANY": any_format, "COMMANDER": commander})
    assert (out.returncode == 0) is ok, out.stdout + out.stderr


def test_a_measurement_never_fails_the_build() -> None:
    measures = [s for _f, _j, s in _steps() if re.search(r"ci_measure|measure_recognition", s.get("run", ""))]
    assert len(measures) >= 3
    for step in measures:
        assert step.get("continue-on-error") is True, step["name"]


@pytest.mark.parametrize("flow", ["ci", "forge-image", "mystic-forge-image"])
def test_no_image_is_published_when_a_check_it_needs_did_not_pass(flow: str) -> None:
    job = FLOWS[flow]["jobs"]["image"]
    checks = [n for n in job["needs"] if n != "pin"]
    ctx = _run_ctx("push", 1)
    ctx.update({f"needs.{n}.result": "success" for n in job["needs"]})
    assert _runs(job, ctx)
    for need in checks:
        for result in ("failure", "skipped"):
            assert not _runs(job, {**ctx, f"needs.{need}.result": result}), (need, result)


def test_both_published_forge_architectures_are_smoke_tested_first() -> None:
    jobs = FLOWS["forge-image"]["jobs"]
    push = next(s for s in jobs["image"]["steps"] if s.get("with", {}).get("push"))
    for platform in push["with"]["platforms"].split(","):
        smoke = f"smoke-{platform.split('/')[1]}"
        assert smoke in jobs["image"]["needs"]
        assert any("ci_smoke_forge.sh" in s.get("run", "") for s in jobs[smoke]["steps"])


@pytest.mark.parametrize(("open_issues", "created"), [("0", True), ("1", False)])
def test_a_new_forge_release_gets_one_issue_however_often_the_check_runs(
    tmp_path: Path, open_issues: str, created: bool
) -> None:
    _fake(
        tmp_path / "bin",
        "gh",
        'echo "$1 $2" >> "$T/calls"\n'
        'case "$*" in\n'
        "  *.tag_name*) echo forge-99.0.0 ;;\n"
        "  *browser_download_url*) echo https://downloads.invalid/a ;;\n"
        f'  "issue list"*) echo {open_issues} ;;\n'
        "esac\n",
    )
    _fake(tmp_path / "bin", "curl", 'while [ "$1" != -o ]; do shift; done\ntouch "$2"\n')
    step = _step("forge-update", "check", "issue create")
    out = _run(step["run"], tmp_path, cwd=ROOT)
    assert out.returncode == 0, out.stderr
    assert ("issue create" in _read(tmp_path / "calls")) is created


def test_the_long_click_sweep_starts_only_by_its_label_or_by_hand() -> None:
    job = FLOWS["full-sweep"]["jobs"]["sweep"]
    assert set(_triggers("full-sweep")) == {"pull_request", "workflow_dispatch", "workflow_call"}
    assert _triggers("full-sweep")["pull_request"]["types"] == ["labeled"]
    ctx = {**_run_ctx("pull_request", 1, pr=7), "github.event.action": "labeled"}
    assert _runs(job, {**ctx, "github.event.label.name": "full-sweep"})
    assert not _runs(job, {**ctx, "github.event.label.name": "bug"})
    assert _runs(job, _run_ctx("workflow_dispatch", 1))
    called = FLOWS["ci"]["jobs"]["click-test"]
    assert called["uses"] == "./.github/workflows/full-sweep.yml"
    when = " ".join(called["if"].split())
    assert "(contains(github.event.pull_request.labels.*.name, 'full-sweep') || " in when
    assert when.endswith("(github.event_name == 'workflow_dispatch' && github.ref != 'refs/heads/main'))")
    assert when.startswith("!cancelled() && (contains(")


OWN = "ghcr.io/theuncleben"


def _pull(tmp_path: Path, gateway: str, forge: str, refused: bool) -> subprocess.CompletedProcess[str]:
    _fake(
        tmp_path / "bin",
        "docker",
        'echo "$*" >> "$T/calls"\n'
        '[ "$1" = login ] && cat > /dev/null\n'
        f'[ "$1" = pull ] && exit {int(refused)}\n'
        "exit 0\n",
    )
    step = _step("live-research-smoke", "smoke", "docker pull")
    env = {"MTG_IMAGE": gateway, "MF_IMAGE": forge, "MF_OWN_TAG": "1.0.0-x1", "GHCR_TOKEN": "t"}
    return _run(_fill(step["run"], {"github.actor": "someone"}), tmp_path, env)


def test_the_live_smoke_names_its_images_in_lowercase_whatever_the_owners_login_is(tmp_path: Path) -> None:
    ctx = {"github.repository_owner": "SomeOwner", "inputs.gateway_tag": ""}
    gateway = _fill(FLOWS["live-research-smoke"]["env"]["MTG_IMAGE"], ctx)
    assert gateway == gateway.lower()
    out = _pull(tmp_path, gateway, f"{OWN}/mf:1.0.0-x1", refused=False)
    assert out.returncode == 0, out.stdout + out.stderr


@pytest.mark.parametrize("tail", ["\nsecond-line", "\n", " extra"])
def test_the_live_smoke_refuses_a_tag_that_is_bad_anywhere_in_the_string(tmp_path: Path, tail: str) -> None:
    out = _pull(tmp_path, f"{OWN}/app:ok{tail}", f"{OWN}/mf:1.0.0-x1", refused=False)
    assert out.returncode != 0
    assert not (tmp_path / "calls").exists()


@pytest.mark.parametrize(("tag", "built"), [("latest", True), ("0.7.9", False)])
def test_the_live_smoke_never_builds_in_place_of_a_requested_gateway_tag(
    tmp_path: Path, tag: str, built: bool
) -> None:
    out = _pull(tmp_path, f"{OWN}/app:{tag}", f"{OWN}/mf:1.0.0-x1", refused=True)
    assert (out.returncode == 0) is built, out.stdout + out.stderr
    assert (f"build -t {OWN}/app:{tag}" in _read(tmp_path / "calls")) is built


@pytest.mark.parametrize(("tag", "built"), [("1.0.0-x1", True), ("1.0.0-x0", False), ("latest", False)])
def test_the_live_smoke_builds_an_unpublished_research_image_only_for_this_branchs_tag(
    tmp_path: Path, tag: str, built: bool
) -> None:
    out = _pull(tmp_path, f"{OWN}/app:latest", f"{OWN}/mf:{tag}", refused=True)
    assert (out.returncode == 0) is built, out.stdout + out.stderr
    assert ("build -f docker/mystic-forge/Dockerfile" in _read(tmp_path / "calls")) is built


def test_the_live_smoke_starts_the_gateway_with_writes_off(tmp_path: Path) -> None:
    _fake(tmp_path / "bin", "docker", 'echo "$*" >> "$T/calls"\n')
    _fake(tmp_path / "bin", "curl", "exit 0\n")
    step = _step("live-research-smoke", "smoke", "docker run", "--name gw")
    out = _run(step["run"], tmp_path, {"MF_IMAGE": "mf", "MTG_IMAGE": "gw-image"})
    assert out.returncode == 0, out.stderr
    gateway = next(x for x in _read(tmp_path / "calls").splitlines() if x.endswith(" gw-image"))
    assert "-e MTG_WRITES_ENABLED=false " in gateway
    assert gateway.count("MTG_WRITES_ENABLED") == 1


def test_the_live_smoke_token_is_never_on_a_command_line(tmp_path: Path) -> None:
    _fake(
        tmp_path / "bin",
        "docker",
        'echo "$*" >> "$T/calls"\ncat > /dev/null\nprintf %s "$SMOKE_TOKEN" > "$T/passed"\n',
    )
    step = _step("live-research-smoke", "smoke", "save_token")
    out = _run(step["run"], tmp_path)
    assert out.returncode == 0, out.stderr
    token = (tmp_path / "token").read_text()
    assert len(token) > 30
    assert (tmp_path / "passed").read_text() == token
    assert token not in (tmp_path / "calls").read_text()
