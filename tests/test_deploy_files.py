from __future__ import annotations

import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent


def _env(path: Path) -> dict[str, str]:
    out: dict[str, str] = {}
    for line in path.read_text().splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, v = line.split("=", 1)
            out[k.strip()] = v.strip()
    return out


def test_out_of_the_box_every_change_waits_for_the_members_press():
    from mtg_gateway.config import MANAGED_SETTINGS

    assert MANAGED_SETTINGS["approval_mode_default"].default == "manual"
    assert MANAGED_SETTINGS["approval_mode_max"].default == "auto"
    assert not MANAGED_SETTINGS["approval_mode_default"].env


def _service(compose: str, name: str) -> str:
    m = re.search(rf"^  {name}:\n(.*?)(?=^  \S|^\S)", compose, re.S | re.M)
    assert m, name
    return m.group(1)


@pytest.mark.parametrize("name", ["gateway", "mysticforge"])
def test_compose_services_are_capped(name: str):
    svc = _service((ROOT / "deploy/compose/docker-compose.yml").read_text(), name)
    assert "cap_drop:\n      - ALL\n" in svc
    assert "- no-new-privileges:true" in svc
    assert re.search(r"^          pids: \d+", svc, re.M)


def test_compose_mystic_forge_publishes_no_port():
    svc = _service((ROOT / "deploy/compose/docker-compose.yml").read_text(), "mysticforge")
    assert "ports:" not in svc and "expose:" not in svc


def test_ci_validates_gradle_wrapper_before_android_builds():
    ci = (ROOT / ".github/workflows/ci.yml").read_text()
    for job in ("android-check", "android"):
        body = _service(ci, job)
        check = body.find("gradle/actions/wrapper-validation@")
        build = body.find("run: |")
        assert 0 <= check < build, job
        assert re.search(r"wrapper-validation@[0-9a-f]{40} ", body), job


def test_every_static_file_is_shipped_in_the_package() -> None:
    import tomllib

    root = Path(__file__).resolve().parents[1]
    data = tomllib.loads((root / "pyproject.toml").read_text())["tool"]["setuptools"]["package-data"]
    src = root / "src"
    missing = []
    for pkg, patterns in data.items():
        pkg_dir = src / pkg.replace(".", "/")
        for f in pkg_dir.rglob("*"):
            if not f.is_file() or "__pycache__" in f.parts or f.suffix == ".py":
                continue
            rel = f.relative_to(pkg_dir).as_posix()
            if not rel.startswith("static/"):
                continue
            if rel.startswith("static/vendor/"):
                continue
            sub = [p for p in data if p != pkg and p.startswith(pkg + ".")]
            if any(rel.startswith(s2.split(".", 1)[1].replace(".", "/") + "/") for s2 in sub):
                continue
            if not any(_glob_match(rel, pat) for pat in patterns):
                missing.append(f"{pkg}: {rel}")
    assert not missing, missing


def _glob_match(rel: str, pattern: str) -> bool:
    import fnmatch

    if "**" in pattern:
        return fnmatch.fnmatch(rel, pattern.replace("**/", "*"))
    return rel.count("/") == pattern.count("/") and fnmatch.fnmatch(rel, pattern)


ENV_FILES = ["deploy/stack.env.example", "deploy/compose/.env.example"]
STACK_FILES = ["deploy/portainer-stack.yml", "deploy/compose/docker-compose.yml"]


NAME_VAR = "MTG_SERVER_NAME"


def _switches() -> list[str]:
    from mtg_gateway.config import MANAGED_SETTINGS

    return [s.env for s in MANAGED_SETTINGS.values() if s.env and s.env != NAME_VAR]


def test_only_the_feature_switches_have_an_env_variable_and_each_is_on():
    from mtg_gateway.config import MANAGED_SETTINGS, Settings

    assert MANAGED_SETTINGS["server_name"].env == NAME_VAR
    on = {s.env: s.default for s in MANAGED_SETTINGS.values() if s.env and s.env != NAME_VAR}
    assert set(on) == {
        "MTG_WATCHLISTS_ENABLED",
        "MTG_ARCHIDEKT_BACKUPS",
        "MTG_APPLY_IN_CHAT",
        "MTG_SCAN_ART_ENABLED",
        "MTG_UPDATE_CHECK",
        "MTG_DECK_SYNC_MINUTES",
        "MTG_ACCESS_TOKEN_TTL",
        "MTG_REFRESH_TOKEN_TTL",
        "MTG_BROWSER_SESSION_TTL",
    }
    times = {
        "MTG_DECK_SYNC_MINUTES",
        "MTG_ACCESS_TOKEN_TTL",
        "MTG_REFRESH_TOKEN_TTL",
        "MTG_BROWSER_SESSION_TTL",
    }
    assert all(v is True for k, v in on.items() if k not in times)
    assert all(on[k] > 0 for k in times)
    assert on["MTG_DECK_SYNC_MINUTES"] > 0
    assert Settings.__dataclass_fields__["writes_enabled"].default is True


@pytest.mark.parametrize("name", ENV_FILES)
def test_example_env_files_leave_each_switch_empty_so_the_page_can_change_it(name: str):
    env = _env(ROOT / name)
    for var in _switches():
        assert env.get(var) == "", var
    assert env["MTG_WRITES_ENABLED"] == "true"


@pytest.mark.parametrize("name", ENV_FILES)
def test_example_env_files_have_the_gateway_name_empty_with_its_reason(name: str):
    lines = (ROOT / name).read_text().splitlines()
    at = lines.index(f"{NAME_VAR}=")
    assert "Gateway name" in lines[at - 1] and lines[at - 1].startswith("# ")
    assert f"#{NAME_VAR}=" not in lines
    assert _env(ROOT / name)[NAME_VAR] == ""


@pytest.mark.parametrize("name", STACK_FILES)
def test_stack_files_pass_the_gateway_name_empty(name: str):
    text = (ROOT / name).read_text()
    assert re.findall(rf"^\s*{NAME_VAR}:.*$", text, re.M) == [f"      {NAME_VAR}: ${{{NAME_VAR}:-}}"]


@pytest.mark.parametrize("name", STACK_FILES)
def test_stack_files_pass_each_switch_empty_and_writes_on(name: str):
    text = (ROOT / name).read_text()
    for var in _switches():
        assert re.findall(rf"^\s*{var}:.*$", text, re.M) == [f"      {var}: ${{{var}:-}}"], var
    assert "      MTG_WRITES_ENABLED: ${MTG_WRITES_ENABLED:-true}\n" in text


COVERED = [
    ("deploy/stack.env.example", ["deploy/portainer-stack.yml"]),
    (
        "deploy/compose/.env.example",
        [
            "deploy/compose/docker-compose.yml",
            "deploy/proxy/caddy/compose.caddy.yml",
            "deploy/proxy/traefik/compose.traefik.yml",
        ],
    ),
]
EXAMPLE_LINE = re.compile(r"^(# ?)?([A-Z][A-Z0-9_]*)=(.*)$")


def _interpolated(files: list[str]) -> dict[str, tuple[str, str]]:
    out: dict[str, tuple[str, str]] = {}
    for f in files:
        for line in (ROOT / f).read_text().splitlines():
            if line.lstrip().startswith("#"):
                continue
            for m in re.finditer(r"\$\{([A-Z][A-Z0-9_]*)(:?[-?])?([^}]*)\}", line):
                out.setdefault(m.group(1), (m.group(2) or "", m.group(3)))
    return out


def _example(name: str, *, optional_only: bool = False) -> dict[str, str]:
    out: dict[str, str] = {}
    required = False
    for line in (ROOT / name).read_text().splitlines():
        if line.startswith("# ---"):
            required = "(REQUIRED)" in line
        m = EXAMPLE_LINE.match(line)
        if m and not (optional_only and required):
            out[m.group(2)] = m.group(3)
    return out


@pytest.mark.parametrize(("example", "files"), COVERED)
def test_every_variable_the_stack_reads_is_in_its_example(example: str, files: list[str]):
    read, listed = set(_interpolated(files)), set(_example(example))
    assert read - listed == set()
    assert listed - read == set()


@pytest.mark.parametrize(("example", "files"), COVERED)
def test_every_optional_example_value_is_its_default(example: str, files: list[str]):
    read = _interpolated(files)
    for var, value in _example(example, optional_only=True).items():
        op, default = read[var]
        if op == ":?" or var == "MTG_BACKUP_COPY_DIR":
            continue
        assert value == default, (var, value, default)


@pytest.mark.parametrize("name", ENV_FILES + STACK_FILES)
def test_no_removed_variable_is_left_in_the_deploy_files(name: str):
    text = (ROOT / name).read_text()
    for gone in (
        "MTG_CHATGPT_NAME", "MTG_LOG_LEVEL", "MTG_APPROVAL_MODE", "MTG_FORGE_GAMES",
        "MTG_ARCHIDEKT_BACKUP_FOLDER", "MTG_AUTHENTIK_API_URL", "MTG_ALLOWED_HOSTS", "MTG_IMAGE",
        "MF_NODE", "MF_TAG", "FORGE_TAG", "FORGE_XMX", "FORGE_MAX_PARALLEL", "COMPOSE_PROFILES",
        "MTG_PLUGIN_DIR", "MTG_APP_DIR", "MTG_SCAN_GLARE", "MTG_REAUTH_INTERVAL",
    ):  # fmt: skip
        assert gone not in text, gone


@pytest.mark.parametrize(
    ("name", "service"),
    [("deploy/portainer-stack.yml", "mtg-assistant-ntfy"), ("deploy/compose/docker-compose.yml", "ntfy")],
)
def test_ntfy_has_room_for_every_phone_the_gateway_relays(name: str, service: str):
    from mtg_gateway.notify import STREAM_MAX_TOTAL

    svc = _service((ROOT / name).read_text(), service)
    limits = dict(re.findall(r'^      (NTFY_VISITOR_[A-Z_]+): "([^"]+)"$', svc, re.M))
    assert int(limits["NTFY_VISITOR_SUBSCRIPTION_LIMIT"]) > STREAM_MAX_TOTAL
    assert int(limits["NTFY_VISITOR_REQUEST_LIMIT_BURST"]) >= 2 * STREAM_MAX_TOTAL
    assert limits["NTFY_VISITOR_REQUEST_LIMIT_REPLENISH"] == "1s"


def test_a_release_build_refuses_a_tree_with_the_push_test_hook(tmp_path: Path):
    import shutil
    import subprocess

    scripts = tmp_path / "android" / "scripts"
    scripts.mkdir(parents=True)
    shutil.copy(ROOT / "android/scripts/build.sh", scripts / "build.sh")
    (tmp_path / "android/app/src/debug").mkdir(parents=True)
    r = subprocess.run(
        ["bash", str(scripts / "build.sh"), "release", "--throwaway"], capture_output=True, text=True
    )
    assert r.returncode == 1 and "android/app/src/debug exists" in r.stderr, r.stderr


def test_the_release_manifest_check_finds_the_hook_and_never_passes_on_nothing(tmp_path: Path):
    import subprocess

    check = ROOT / "android/scripts/check-release-manifest.sh"
    build = tmp_path / "build"

    def run() -> subprocess.CompletedProcess[str]:
        return subprocess.run(["bash", str(check), str(build), "plain"], capture_output=True, text=True)

    assert run().returncode == 1
    merged = build / "intermediates/merged_manifest/plainRelease/processPlainReleaseMainManifest"
    merged.mkdir(parents=True)
    (merged / "AndroidManifest.xml").write_text("<manifest><application/></manifest>")
    assert run().returncode == 0
    packaged = build / "intermediates/packaged_manifests/plainRelease/processPlainReleaseManifestForPackage"
    packaged.mkdir(parents=True)
    (packaged / "AndroidManifest.xml").write_text(
        '<manifest><application><receiver android:name="local.mtgassistantgateway.app.PushTestHooks" />'
        "</application></manifest>"
    )
    r = run()
    assert r.returncode == 1 and "PushTestHooks" in r.stderr
    assert subprocess.run(["bash", str(check), str(build), "applinks"], capture_output=True).returncode == 1


EMPTIED_IN_0746 = {
    "MTG_ACCESS_TOKEN_TTL": "3600",
    "MTG_REFRESH_TOKEN_TTL": "2592000",
    "MTG_BROWSER_SESSION_TTL": "7200",
}


@pytest.mark.parametrize("name", ENV_FILES)
def test_every_value_the_older_examples_set_and_these_leave_empty_is_named_in_the_update_steps(name: str):
    env = _env(ROOT / name)
    upgrading = (ROOT / "docs" / "UPGRADING.md").read_text()
    step_one = upgrading.split("1. **Your values.**", 1)[1].split("2. **Secrets.**", 1)[0]
    bullet = upgrading.split("- **0.7.45 or older:** the older example files", 1)[1].split("\n- **", 1)[0]
    for var, old in EMPTIED_IN_0746.items():
        assert env[var] == "", var
        assert f"`{var}={old}`" in step_one, var
        assert f"`{var}={old}`" in bullet, var


def test_the_stacks_pass_no_variable_that_nothing_reads() -> None:
    for name in ("deploy/portainer-stack.yml", "deploy/compose/docker-compose.yml"):
        assert "DISABLE_IPV6" not in (ROOT / name).read_text(), name
    code = list((ROOT / "src").rglob("*.py")) + [p for p in (ROOT / "docker").rglob("*") if p.is_file()]
    assert not any("DISABLE_IPV6" in p.read_text(errors="ignore") for p in code)


def test_the_push_test_gives_up_on_an_emulator_that_never_comes_back(tmp_path: Path):
    import re
    import subprocess
    import time

    script = (ROOT / "android/scripts/push-test.sh").read_text(encoding="utf-8")
    boot = re.search(r"(?ms)^boot\(\) \{\n.*?^\}\n", script)
    helpers = re.search(r"(?m)^until_ok\(\) .*$", script)
    assert boot is not None and helpers is not None
    fake = tmp_path / "bin"
    fake.mkdir()
    (fake / "adb").write_text('#!/usr/bin/env bash\n[ "$1" = wait-for-device ] && exec sleep 600\nexit 0\n')
    (fake / "adb").chmod(0o755)
    body = f'{helpers.group(0)}\n{boot.group(0)}\nPORT=1\nboot; echo "boot=$?"\n'
    started = time.monotonic()
    r = subprocess.run(
        ["bash", "-c", body],
        capture_output=True,
        text=True,
        timeout=60,
        env={"PATH": f"{fake}:/usr/bin:/bin", "PUSH_TEST_BOOT_WAIT": "2"},
    )
    assert "boot=1" in r.stdout, (r.stdout, r.stderr)
    assert time.monotonic() - started < 30


def _push_test_boot(tmp_path: Path, adb: str) -> tuple[str, float, str]:
    import re
    import subprocess
    import time

    script = (ROOT / "android/scripts/push-test.sh").read_text(encoding="utf-8")
    parts = [
        re.search(r"(?m)^until_ok\(\) .*$", script),
        re.search(r"(?ms)^boot\(\) \{\n.*?^\}\n", script),
        re.search(r"(?ms)^boot_after_reboot\(\) \{\n.*?^\}\n", script),
    ]
    assert all(parts)
    fake = tmp_path / "bin"
    fake.mkdir(exist_ok=True)
    (fake / "adb").write_text(adb)
    (fake / "adb").chmod(0o755)
    run = f'PORT=1\nOUT={tmp_path}\nboot_after_reboot; echo "boot=$?"\n'
    body = "\n".join(p.group(0) for p in parts) + "\n" + run
    started = time.monotonic()
    r = subprocess.run(
        ["bash", "-c", body],
        capture_output=True,
        text=True,
        timeout=90,
        env={"PATH": f"{fake}:/usr/bin:/bin", "PUSH_TEST_BOOT_WAIT": "2", "T": str(tmp_path)},
    )
    calls = (tmp_path / "calls").read_text() if (tmp_path / "calls").exists() else ""
    return r.stdout + r.stderr, time.monotonic() - started, calls


def test_after_a_reboot_the_push_test_restarts_adb_once_and_waits_again(tmp_path: Path):
    adb = (
        "#!/usr/bin/env bash\n"
        'echo "$1" >> "$T/calls"\n'
        '[ "$1" = start-server ] && touch "$T/seen"\n'
        '[ "$1" = wait-for-device ] && [ ! -f "$T/seen" ] && exec sleep 600\n'
        '[ "$1" = shell ] && echo 1\n'
        "exit 0\n"
    )
    out, took, calls = _push_test_boot(tmp_path, adb)
    assert "boot=0" in out, out
    assert calls.split().count("kill-server") == 1 and calls.split().count("start-server") == 1, calls
    assert "first wait failed" in (tmp_path / "reboot.txt").read_text()
    assert took < 30


def test_after_a_reboot_the_push_test_gives_up_after_one_retry(tmp_path: Path):
    adb = (
        '#!/usr/bin/env bash\necho "$1" >> "$T/calls"\n[ "$1" = wait-for-device ] && exec sleep 600\nexit 0\n'
    )
    out, took, calls = _push_test_boot(tmp_path, adb)
    assert "boot=1" in out, out
    assert calls.split().count("wait-for-device") == 2, calls
    assert "second wait failed" in (tmp_path / "reboot.txt").read_text()
    assert took < 30
    script = (ROOT / "android/scripts/push-test.sh").read_text(encoding="utf-8")
    assert "timeout 30 adb logcat -d" in script and "if ! boot_after_reboot; then" in script


def test_every_variable_the_gateway_reads_is_documented() -> None:
    src = (ROOT / "src" / "mtg_gateway" / "config.py").read_text(encoding="utf-8")
    read = set(re.findall(r'_env\w*\(\s*"([A-Z0-9_]+)"', src))
    assert "MTG_PUBLIC_URL" in read and len(read) > 20
    stacks = [(ROOT / f).read_text(encoding="utf-8") for f in STACK_FILES]
    docs = [(ROOT / f).read_text(encoding="utf-8") for f in (*ENV_FILES, "docs/DEPLOY.md")]

    def named(name: str, text: str) -> bool:
        return bool(re.search(rf"\b{name}\b", text))

    missing = [
        name
        for name in sorted(read)
        if not all(named(name, t) for t in stacks) and not all(named(name, t) for t in docs)
    ]
    assert missing == []


PATCH_SETS = {
    "1.3.2-mag8": "ae8ffb335b4b53c31ca7fa098056638075f8be6bc77f7135bacc734bc5b86793",
    "1.3.2-mag9": "6b0f43d67fe0c3471a4496a0479a8b35129c4afddcad854d5cedc2fbe165dc2c",
    "1.4.1-mag1": "6b0f43d67fe0c3471a4496a0479a8b35129c4afddcad854d5cedc2fbe165dc2c",
}


def _patch_set_digest(folder: Path) -> str:
    import hashlib

    h = hashlib.sha256()
    for p in sorted(folder.glob("*.patch")):
        h.update(p.name.encode() + b"\0" + p.read_bytes() + b"\0")
    return h.hexdigest()


def test_a_changed_patch_set_gets_a_new_research_image_tag() -> None:
    dockerfile = (ROOT / "docker/mystic-forge/Dockerfile").read_text(encoding="utf-8")
    tag = "-".join(
        re.search(rf"^ARG {name}=(\S+)", dockerfile, re.M).group(1) for name in ("MF_VERSION", "MF_LOCAL")
    )
    assert PATCH_SETS.get(tag) == _patch_set_digest(ROOT / "docker/mystic-forge/patches"), (
        f"the patches changed: raise MF_LOCAL above {tag} and record the new set here"
    )
