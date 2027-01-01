from __future__ import annotations

import hashlib
import importlib.util
import io
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tarfile
import threading
import tomllib
import urllib.request
import zipfile
from pathlib import Path
from types import ModuleType

import pytest
import yaml

ROOT = Path(__file__).resolve().parent.parent
PKG = (ROOT / "android/app/application-id.txt").read_text(encoding="utf-8").strip()

EMULATOR = r"""
import json, os, subprocess, sys
import xml.etree.ElementTree as ET

DEV = os.environ["DEV"]
STATE = DEV + "/state.json"
PREFS = DEV + "/appdata/shared_prefs/mtgassistant.xml"
ANDROID = "{http://schemas.android.com/apk/res/android}"
MENU = {"Reload": "reload", "Scan cards": "openCamera", "Change gateway": "changeGateway"}

try:
    with open(STATE) as f:
        s = json.load(f)
except OSError:
    s = dict(running=False, reverse=False, connected=False, connects=0, since=None, history=[], seen=0,
             shown={}, task=False, elsewhere=False, late=False, pages={}, top="MainActivity", photo=None,
             key=None, keys=0, dialog=False)


def save():
    with open(STATE, "w") as f:
        json.dump(s, f)


def key_stored():
    try:
        with open(PREFS) as f:
            return "push_key" in f.read()
    except OSError:
        return False


def deliver():
    for m in s["history"][s["seen"]:]:
        s["shown"][m["sequence_id"] or m["id"]] = m["title"]
    s["seen"] = len(s["history"])


def connect():
    if s["running"] and s["reverse"] and not s["connected"]:
        s["connected"] = True
        s["connects"] += 1
        s["since"] = s["history"][s["seen"] - 1]["id"] if s["seen"] else None
        deliver()


def reconnect():
    s["connected"] = False
    connect()


def start_service():
    if key_stored():
        s["running"] = True
        connect()


def act(name):
    if s["elsewhere"]:
        return
    if name == "reload":
        s["pages"]["/"] = s["pages"].get("/", 0) + 1
    elif name == "openCamera":
        s["pages"]["/scan"] = s["pages"].get("/scan", 0) + 1
        s["elsewhere"] = True
    elif name == "changeGateway":
        s["top"] = "SetupActivity"


def curl(args):
    path = next(a for a in args if a.startswith("https://")).split("/control/")[1]
    body = json.loads(args[args.index("-d") + 1]) if "-d" in args else {}
    if path == "state":
        print(json.dumps(dict(connections=int(s["connected"]), connects=s["connects"],
                              last_since=s["since"], pages=s["pages"], seen="", photo=s["photo"],
                              key=s["key"], keys=s["keys"])))
        return
    if path == "send":
        s["history"].append(dict(id=body["id"], title=body["title"], sequence_id=body["sequence_id"]))
        if s["connected"]:
            deliver()
    elif path == "delete":
        s["shown"].pop(body["sequence_id"], None)
    elif path in ("drop", "stall"):
        reconnect()
    elif path == "refuse":
        s["running"] = s["connected"] = False
        with open(PREFS) as f:
            kept = [line for line in f if "push_key" not in line]
        with open(PREFS, "w") as f:
            f.writelines(kept)
    print("{}")


def exported(component):
    name = component.split("/")[1]
    for el in ET.parse(os.environ["MANIFEST"]).getroot().find("application"):
        if el.get(ANDROID + "name") == name:
            return el.get(ANDROID + "exported") == "true"
    return False


def shell(args):
    line = " ".join(args)
    if args[0].startswith("run-as"):
        save()
        env = dict(os.environ, PATH=DEV + "/bin:/usr/bin:/bin")
        sys.exit(subprocess.run(["sh", "-c", line], cwd=DEV + "/root", env=env).returncode)
    if line.startswith("getprop"):
        print(1)
    elif line == "wm size":
        print("Physical size: 1080x2400")
    elif line == "dumpsys window":
        app = os.environ["PKG"] + "/.Main"
        front = "Application Not Responding: " + os.environ["WHOSE"] if s["dialog"] else app
        print("  mCurrentFocus=Window{1 u0 %s}" % front + "\n  more" * 50000)
    elif line.startswith("cat /sdcard/ui.xml") and s["dialog"]:
        print('<node text="Close app" bounds="[0,0][100,50]" />')
        print('<node text="Wait" bounds="[0,100][100,150]" />')
    elif line.startswith("input ") and s["dialog"]:
        if line == "input tap 50 125" and os.environ["SYSTEM_DIALOG"] == "closes":
            s["dialog"] = False
    elif line.startswith("pm grant") and line.endswith("CAMERA"):
        s["late"] = bool(os.environ.get("LATE_PAGE"))
    elif line.startswith("cat /sdcard/ui.xml") and s["late"]:
        s["late"] = False
        act("reload")
    elif line.startswith("cat /sdcard/ui.xml"):
        for i, text in enumerate([*MENU, "Shoot"]):
            print('<node text="%s" bounds="[0,%d][100,%d]" />' % (text, i * 100, i * 100 + 50))
    elif line.startswith("input tap") and int(args[3]) < len(MENU) * 100:
        if not os.environ.get("TAP_LOST"):
            act(list(MENU.values())[int(int(args[3]) / 100)])
    elif line.startswith("input tap") and s["elsewhere"]:
        s["photo"] = "w=2400&h=1800&colors=" + os.environ.get("PHOTO_COLORS", "9")
    elif line.startswith("input swipe") and int(args[5]) > int(args[3]):
        act("reload")
    elif line == "input keyevent KEYCODE_A":
        if not os.environ.get("LETTER_KEY_LOST"):
            s["key"] = "key=a&code=KeyA&number=65"
            s["keys"] += 1
    elif line == "input keyevent KEYCODE_REFRESH":
        if not os.environ.get("REFRESH_KEY_LOST"):
            s["key"] = "key=%s&code=&number=0" % os.environ.get("REFRESH_KEY_READS", "BrowserRefresh")
            s["keys"] += int(os.environ.get("REFRESH_KEY_TIMES", "1"))
        if os.environ.get("REFRESH_KEY_RELOADS"):
            act("reload")
    elif line.startswith("am start-foreground-service"):
        if not exported(args[-1]):
            print("Error: Requires permission not exported", file=sys.stderr)
            sys.exit(1)
        start_service()
    elif line.startswith("am start") or line.startswith("monkey"):
        s["task"] = True
        s["top"] = "MainActivity"
        start_service()
    elif line.startswith("am force-stop"):
        s.update(running=False, connected=False, task=False, elsewhere=False)
    elif line.startswith("am broadcast") and line.endswith(".PushTestHooks"):
        s["task"] = False
    elif line.startswith("dumpsys notification"):
        print("\n".join(list(s["shown"].values()) + (["Always connected"] if s["running"] else [])))
    elif line.startswith("dumpsys activity services"):
        print("NotifyService" if s["running"] else "")
    elif line.startswith("dumpsys activity recents") and s["task"]:
        pkg = os.environ["PKG"]
        print("  * Recent #0: Task{1 A=10100:%s}\n    realActivity={%s/.Main}" % (pkg, pkg))
    elif line.startswith("dumpsys activity activities"):
        print("  topResumedActivity=" + s["top"])
    elif line.startswith("dumpsys deviceidle get"):
        print("IDLE")


def adb(args):
    with open(DEV + "/adb.log", "a") as f:
        f.write(" ".join(args) + "\n")
    cmd, rest = args[0], args[1:]
    if cmd == "shell":
        shell(rest)
    elif cmd == "reverse" and rest[0] == "--remove":
        s["reverse"] = False
    elif cmd == "reverse":
        s["reverse"] = True
        connect()
    elif cmd == "install" and s["running"]:
        reconnect()
    elif cmd == "reboot":
        s["connected"] = s["reverse"] = False
        s["dialog"] = bool(os.environ.get("SYSTEM_DIALOG"))


which, argv = sys.argv[1], sys.argv[2:]
(curl if which == "curl" else adb)(argv)
save()
"""


def _program(path: Path, body: str) -> None:
    path.write_text(body, encoding="utf-8")
    path.chmod(0o755)


def _push_test(tmp: Path, **env: str) -> tuple[str, list[str]]:
    fake, dev, out = tmp / "bin", tmp / "dev", tmp / "out"
    for folder in (fake, dev / "bin", dev / "root", dev / "appdata", out):
        folder.mkdir(parents=True)
    (tmp / "emulator.py").write_text(EMULATOR, encoding="utf-8")
    for name in ("adb", "curl"):
        _program(fake / name, f'#!/bin/sh\nexec "{sys.executable}" -I -S "{tmp}/emulator.py" {name} "$@"\n')
    _program(fake / "sleep", "#!/bin/sh\n")
    _program(
        fake / "python3",
        f'#!/bin/sh\ncase "$1" in *push_test_gateway.py) exit 0;; esac\nexec "{sys.executable}" "$@"\n',
    )
    _program(dev / "bin" / "run-as", f'#!/bin/sh\nshift\ncd "{dev}/appdata" && exec "$@"\n')
    done = subprocess.run(
        ["bash", str(ROOT / "android/scripts/push-test.sh"), "app.apk", str(out)],
        capture_output=True,
        text=True,
        timeout=300,
        env={
            "PATH": f"{fake}:/usr/bin:/bin",
            "DEV": str(dev),
            "PKG": PKG,
            "WHOSE": "com.android.systemui",
            "MANIFEST": str(ROOT / "android/app/src/main/AndroidManifest.xml"),
            **env,
        },
    )
    return done.stdout + done.stderr, (dev / "adb.log").read_text().splitlines()


@pytest.fixture(scope="module")
def awkward_phone(tmp_path_factory: pytest.TempPathFactory) -> tuple[str, list[str]]:
    return _push_test(tmp_path_factory.mktemp("awkward"))


def _lines(output: str, start: str) -> list[str]:
    return [line for line in output.splitlines() if line.startswith(start)]


def test_the_settings_are_written_through_adb_s_single_command_line(
    awkward_phone: tuple[str, list[str]],
) -> None:
    out, _ = awkward_phone
    assert "PASS  set up with the key and the gateway address" in out, out


def test_the_app_is_opened_to_start_its_service_which_adb_may_not_start(
    awkward_phone: tuple[str, list[str]],
) -> None:
    out, _ = awkward_phone
    assert "PASS  connects with the key" in out, out


def test_a_swipe_that_does_not_take_falls_back_to_the_test_hook(awkward_phone: tuple[str, list[str]]) -> None:
    out, _ = awkward_phone
    (line,) = [x for x in out.splitlines() if "swiped away from Recents" in x]
    assert line.startswith("PASS") and "test hook" in line, out


def test_going_offline_cuts_adb_reverse_too_so_a_missed_message_is_really_missed(
    awkward_phone: tuple[str, list[str]],
) -> None:
    out, _ = awkward_phone
    assert "PASS  missed while offline" in out, out


def test_the_app_is_opened_afresh_so_the_gateway_s_page_is_there_to_press(
    awkward_phone: tuple[str, list[str]],
) -> None:
    out, _ = awkward_phone
    (line,) = _lines(out, "PASS  menu: Change gateway") or _lines(out, "FAIL  menu: Change gateway")
    assert line.startswith("PASS"), out


def test_a_menu_tap_that_does_nothing_fails_the_push_test(
    awkward_phone: tuple[str, list[str]], tmp_path: Path
) -> None:
    good, _ = awkward_phone
    dead, _ = _push_test(tmp_path, TAP_LOST="1")
    for button in ("Reload", "Scan cards", "Change gateway"):
        assert "PASS  menu: " + button in good.splitlines(), good
        assert _lines(dead, f"FAIL  menu: {button}: the tap did nothing"), dead


def test_a_page_load_before_the_button_shows_is_not_taken_for_its_tap(tmp_path: Path) -> None:
    dead, _ = _push_test(tmp_path, TAP_LOST="1", LATE_PAGE="1")
    assert _lines(dead, "FAIL  menu: Reload: the tap did nothing"), dead


@pytest.mark.parametrize(
    "check",
    [
        "pulling the page down reloads it",
        "a keyboard's refresh key leaves the page alone (the page got: key=BrowserRefresh&code=&number=0)",
        "the app's camera hands the page a photo (w=2400&h=1800&colors=9)",
    ],
)
def test_the_page_pull_the_refresh_key_and_the_camera_are_tried(
    awkward_phone: tuple[str, list[str]], check: str
) -> None:
    out, _ = awkward_phone
    assert "PASS  " + check in out.splitlines(), out


@pytest.mark.parametrize(
    "phone",
    [
        {"REFRESH_KEY_RELOADS": "1"},
        {"REFRESH_KEY_LOST": "1"},
        {"REFRESH_KEY_READS": "b"},
        {"REFRESH_KEY_TIMES": "2"},
        {"LETTER_KEY_LOST": "1"},
    ],
    ids=[
        "loads the page again",
        "never reaches the page",
        "is another key",
        "comes twice",
        "no letter first",
    ],
)
def test_a_refresh_key_gone_wrong_fails_the_push_test(tmp_path: Path, phone: dict[str, str]) -> None:
    out, _ = _push_test(tmp_path, **phone)
    assert _lines(out, "FAIL  a keyboard's refresh key leaves the page alone"), out


def test_a_photo_of_one_flat_colour_fails_the_push_test(tmp_path: Path) -> None:
    out, _ = _push_test(tmp_path, PHOTO_COLORS="1")
    assert _lines(out, "FAIL  the app's camera hands the page a photo"), out


TOUCHED = (
    "pulling the page down reloads it",
    "a keyboard's refresh key leaves the page alone",
    "the app's camera hands the page a photo",
)


def test_a_system_dialog_over_the_app_is_answered_before_the_screen_is_touched(tmp_path: Path) -> None:
    out, _ = _push_test(tmp_path, SYSTEM_DIALOG="closes")
    assert "note: in front of the app: mCurrentFocus=Window{1 u0 Application Not Responding" in out, out
    for check in TOUCHED:
        assert _lines(out, "PASS  " + check), out


def test_a_dialog_that_stays_fails_every_check_that_touches_the_screen(tmp_path: Path) -> None:
    out, _ = _push_test(tmp_path, SYSTEM_DIALOG="stays")
    for check in TOUCHED:
        assert _lines(out, "FAIL  " + check), out
    assert 'on the screen: text="Close app" text="Wait"' in out, out


def test_a_box_about_the_app_itself_is_a_failure_and_is_not_answered(tmp_path: Path) -> None:
    out, calls = _push_test(tmp_path, SYSTEM_DIALOG="closes", WHOSE=PKG)
    assert _lines(out, "FAIL  the app answers"), out
    assert "shell input tap 50 125" not in calls


def test_a_failing_android_unit_test_is_named_with_its_message(tmp_path: Path) -> None:
    android = tmp_path / "android"
    (android / "scripts").mkdir(parents=True)
    shutil.copy(ROOT / "android/scripts/test.sh", android / "scripts/test.sh")
    results = "app/build/test-results/testPlainDebugUnitTest"
    _program(
        android / "gradlew",
        f"#!/bin/sh\nmkdir -p {results}\ncat > {results}/TEST-DeckTest.xml <<'XML'\n"
        '<testcase name="opens">\n<failure message="expected 3 cards but was 2">\n</failure>\n</testcase>\n'
        "XML\nexit 1\n",
    )
    done = subprocess.run(
        ["bash", str(android / "scripts/test.sh")],
        capture_output=True,
        text=True,
        env={"PATH": "/usr/bin:/bin", "ANDROID_HOME": str(tmp_path)},
    )
    assert done.returncode == 1
    assert "TEST-DeckTest: " in done.stdout and "expected 3 cards but was 2" in done.stdout


SECRET_SCRIPT = ROOT / "deploy/compose/make-secrets.sh"


def _secrets(tmp: Path, typed: str = "s3cret\n", stty: str = "", uid: int = 1000, **env: str):
    fake = tmp / "bin"
    fake.mkdir(exist_ok=True)
    _program(fake / "stty", f'#!/bin/sh\necho "$@" >> "{tmp}/stty.log"\n{stty}\n')
    _program(fake / "id", f"#!/bin/sh\necho {uid}\n")
    _program(fake / "chown", f'#!/bin/sh\necho "$@" >> "{tmp}/chown.log"\n')
    return subprocess.run(
        ["sh", str(SECRET_SCRIPT)],
        cwd=tmp,
        input=typed,
        capture_output=True,
        text=True,
        timeout=30,
        env={"PATH": f"{fake}:/usr/bin:/bin", **env},
    )


def test_running_make_secrets_again_keeps_every_secret_already_there(tmp_path: Path) -> None:
    first = _secrets(tmp_path)
    assert first.returncode == 0, first.stderr
    files = sorted((tmp_path / "secrets").glob("*.txt"))
    assert len(files) == 5
    before = {f.name: f.read_bytes() for f in files}
    again = _secrets(tmp_path, typed="other\n")
    assert again.returncode == 0, again.stderr
    assert {f.name: f.read_bytes() for f in files} == before


@pytest.mark.parametrize(
    ("typed", "stty"),
    [
        ("", ""),
        ("", '[ "$1" = -echo ] && { kill -INT "$PPID"; kill -INT "$$"; }; :'),
        ("", '[ "$1" = -echo ] && kill -TERM "$PPID"; :'),
    ],
    ids=["nothing typed", "ctrl-c", "terminated"],
)
def test_the_terminal_echo_comes_back_however_the_secret_prompt_ends(
    tmp_path: Path, typed: str, stty: str
) -> None:
    _secrets(tmp_path, typed=typed, stty=stty)
    calls = (tmp_path / "stty.log").read_text().split()
    assert "-echo" in calls and calls[-1] == "echo", calls


@pytest.mark.parametrize(
    ("env", "dotenv", "owner"),
    [
        ({"PUID": "1234", "PGID": "2345"}, "", "1234:2345"),
        ({}, "PUID=4321\nPGID=5432\n", "4321:5432"),
        ({}, "", "1000:1000"),
    ],
)
def test_secrets_made_as_root_belong_to_the_user_the_container_runs_as(
    tmp_path: Path, env: dict[str, str], dotenv: str, owner: str
) -> None:
    if dotenv:
        (tmp_path / ".env").write_text(dotenv)
    done = _secrets(tmp_path, uid=0, **env)
    assert done.returncode == 0, done.stderr
    assert (tmp_path / "chown.log").exists(), "nothing was handed over"
    args = (tmp_path / "chown.log").read_text().split()
    assert args[0] == owner
    handed = {Path(a).name for a in args[1:]}
    assert handed == {"secrets"} | {f.name for f in (tmp_path / "secrets").glob("*.txt")}


def _entry(tmp: Path, script: str, uid: int, command: list[str], **env: str) -> list[str]:
    fake = tmp / "bin"
    fake.mkdir(exist_ok=True)
    log = tmp / "calls.log"
    _program(fake / "id", f"#!/bin/sh\n[ $# = 1 ] && echo {uid} || echo 1000\n")
    for name in ("chown", "groupmod", "usermod", "setpriv"):
        _program(fake / name, f'#!/bin/sh\necho "{name} $*" >> "{log}"\n')
    done = subprocess.run(
        ["sh", "-c", 'umask 022; exec sh "$0" "$@"', str(ROOT / script), *command],
        cwd=tmp,
        capture_output=True,
        text=True,
        timeout=30,
        env={"PATH": f"{fake}:/usr/bin:/bin", **env},
    )
    assert done.returncode == 0, done.stderr
    return log.read_text().splitlines() if log.exists() else []


def test_what_the_gateway_writes_is_closed_to_every_other_user(tmp_path: Path) -> None:
    _entry(tmp_path, "docker/entrypoint.sh", 1000, ["sh", "-c", "mkdir backups && : > backups/db"])
    for name in ("backups", "backups/db"):
        assert stat.S_IMODE((tmp_path / name).stat().st_mode) & 0o077 == 0, name


@pytest.mark.parametrize("script", ["docker/entrypoint.sh", "docker/forge/entrypoint.sh"])
def test_started_as_root_the_container_runs_its_program_as_puid_and_pgid(tmp_path: Path, script: str) -> None:
    calls = _entry(tmp_path, script, 0, ["serve"], PUID="1234", PGID="2345")
    (drop,) = [c.split() for c in calls if c.startswith("setpriv ")]
    assert {"--reuid=1234", "--regid=2345", "--no-new-privs"} <= set(drop)
    assert drop[-1] == "serve"


def test_a_changed_puid_is_given_every_copy_saved_before_an_upgrade(tmp_path: Path) -> None:
    data, backups = tmp_path / "data", tmp_path / "backups"
    for folder in (data, backups):
        (folder / "before-upgrade").mkdir(parents=True)
        (folder / "before-upgrade" / "schema-1.db").write_text("x")
    calls = _entry(
        tmp_path,
        "docker/entrypoint.sh",
        0,
        ["serve"],
        PUID="1234",
        PGID="2345",
        MTG_DATA_DIR=str(data),
        MTG_BACKUP_DIR=str(backups),
    )
    for folder in (data, backups):
        saved = str(folder / "before-upgrade")
        assert f"chown -R 1234:2345 {saved}" in calls, calls


def _instructions(name: str) -> list[list[tuple[str, str]]]:
    text = (ROOT / name).read_text(encoding="utf-8")
    text = re.sub(r"(?m)^\s*#.*\n", "", text).replace("\\\n", " ")
    stages: list[list[tuple[str, str]]] = []
    for line in text.splitlines():
        word, _, rest = line.strip().partition(" ")
        if word == "FROM":
            stages.append([])
        if word and stages:
            stages[-1].append((word, rest.strip()))
    return stages


def _run_line(name: str, holding: str) -> str:
    (found,) = [rest for stage in _instructions(name) for w, rest in stage if w == "RUN" and holding in rest]
    return found


def _download(tmp: Path, sha: str | None) -> subprocess.CompletedProcess[str]:
    fake, opt, scratch = tmp / "bin", tmp / "opt", tmp / "scratch"
    for folder in (fake, scratch):
        folder.mkdir()
    jar = "forge-gui-desktop-1.0-jar-with-dependencies.jar"
    with tarfile.open(tmp / "release.tar.bz2", "w:bz2") as tar:
        info = tarfile.TarInfo(jar)
        tar.addfile(info, io.BytesIO(b""))
    real = hashlib.sha256((tmp / "release.tar.bz2").read_bytes()).hexdigest()
    _program(
        fake / "curl",
        f'#!/bin/sh\nwhile [ "$1" != -o ]; do shift; done\ncp "{tmp}/release.tar.bz2" "$2"\n',
    )
    line = _run_line("docker/forge/Dockerfile", "curl -fsSL")
    line = line.replace("/tmp/", f"{scratch}/").replace("/opt/", f"{opt}/")
    return subprocess.run(
        ["sh", "-c", line],
        capture_output=True,
        text=True,
        env={
            "PATH": f"{fake}:/usr/bin:/bin",
            "FORGE_URL": "https://releases.example.invalid/forge.tar.bz2",
            "FORGE_ASSET": "forge.tar.bz2",
            "FORGE_SHA256": sha or real,
        },
    )


@pytest.mark.parametrize(("sha", "built"), [(None, True), ("0" * 64, False)])
def test_the_forge_image_builds_only_from_the_archive_with_the_recorded_sha256(
    tmp_path: Path, sha: str | None, built: bool
) -> None:
    done = _download(tmp_path, sha)
    assert (done.returncode == 0) is built, done.stdout + done.stderr
    assert (tmp_path / "opt" / "forge").exists() is built


def test_the_forge_image_knows_a_card_forge_lists_under_another_printed_name(tmp_path: Path) -> None:
    dockerfile = "docker/forge/Dockerfile"
    work, opt = tmp_path / "fb", tmp_path / "opt"
    work.mkdir()
    cards = opt / "forge" / "res" / "cardsfolder"
    cards.mkdir(parents=True)
    with zipfile.ZipFile(cards / "cardsfolder.zip", "w") as z:
        z.writestr("all.txt", "".join(f"Name:Filler {i}\n" for i in range(20000)) + "Name:Old Lantern\n")
    (tmp_path / "scryfall-names.json").write_text(json.dumps({"New Lantern": ["Old Lantern"]}))
    (tmp_path / "precons.json").write_text(
        json.dumps(
            [{"name": f"P{i}", "commander": [f"Filler {i}"], "main": [[99, "Filler 9"]]} for i in range(3)]
        )
    )
    (copy,) = [r for s in _instructions(dockerfile) for w, r in s if w == "COPY" and "build_names.py" in r]
    for source in copy.split()[:-1]:
        made = tmp_path / Path(source).name
        shutil.copy(made if made.exists() else ROOT / source, work)
    line = _run_line(dockerfile, "build_names.py")
    line = line.replace("/tmp/fb", str(work)).replace("/opt/", f"{opt}/")
    line = line.replace("python3", f'"{sys.executable}"')
    done = subprocess.run(
        ["sh", "-c", line],
        capture_output=True,
        text=True,
        env={
            "PATH": "/usr/bin:/bin",
            "PYTHONDONTWRITEBYTECODE": "1",
            "FORGE_NAMES": str(opt / "forge-index" / "names.txt"),
        },
    )
    assert done.returncode == 0, done.stderr
    aliases = json.loads((opt / "forge-index" / "aliases.json").read_text())
    assert aliases == {"New Lantern": "Old Lantern"}


def test_the_forge_image_s_java_is_new_enough_for_the_class_archive_the_service_asks_for() -> None:
    service = (ROOT / "docker/forge/forge_service.py").read_text(encoding="utf-8")
    assert "-XX:+AutoCreateSharedArchive" in service
    base = _instructions("docker/forge/Dockerfile")[-1][0][1]
    version = re.search(r"eclipse-temurin:(\d+)", base)
    assert version and int(version.group(1)) >= 19, base


@pytest.mark.parametrize("folder", ["docker/forge", "docker/mystic-forge"])
def test_an_image_installs_the_package_that_brings_setpriv_for_its_entrypoint(folder: str) -> None:
    assert "exec setpriv " in (ROOT / folder / "entrypoint.sh").read_text(encoding="utf-8")
    installed = [
        word
        for w, rest in _instructions(f"{folder}/Dockerfile")[-1]
        if w == "RUN"
        for command in rest.split("&&")
        if command.strip().startswith("apt-get install")
        for word in command.split()
    ]
    assert "util-linux" in installed


@pytest.mark.parametrize(("head", "built"), [("abc123", True), ("fff999", False)])
def test_the_research_image_builds_only_from_the_pinned_commit(
    tmp_path: Path, head: str, built: bool
) -> None:
    fake, src, patches = tmp_path / "bin", tmp_path / "src", tmp_path / "patches"
    for folder in (fake, src, patches):
        folder.mkdir()
    (src / "VERSION").write_text("1.0.0\n")
    (patches / "one.patch").write_text("")
    _program(fake / "git", '#!/bin/sh\n[ "$1" = rev-parse ] && echo "$HEAD_IS"\nexit 0\n')
    line = _run_line("docker/mystic-forge/Dockerfile", "git init").replace("/patches/", f"{patches}/")
    done = subprocess.run(
        ["sh", "-c", line],
        cwd=src,
        capture_output=True,
        text=True,
        env={
            "PATH": f"{fake}:/usr/bin:/bin",
            "MF_REPO": "https://code.example.invalid/mf.git",
            "MF_COMMIT": "abc123",
            "MF_VERSION": "1.0.0",
            "HEAD_IS": head,
        },
    )
    assert (done.returncode == 0) is built, done.stderr


def test_the_default_test_run_leaves_out_the_tests_that_need_a_deployed_stack(tmp_path: Path) -> None:
    shutil.copy(ROOT / "pyproject.toml", tmp_path)
    (tmp_path / "tests" / "e2e").mkdir(parents=True)
    (tmp_path / "tests" / "test_here.py").write_text("def test_here():\n    pass\n")
    (tmp_path / "tests" / "e2e" / "test_stack.py").write_text("def test_needs_a_stack():\n    pass\n")
    done = subprocess.run(
        [sys.executable, "-m", "pytest", "--collect-only", "-q", "-p", "no:cacheprovider"],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"},
    )
    assert "test_here" in done.stdout, done.stdout + done.stderr
    assert "test_needs_a_stack" not in done.stdout


def test_a_hung_test_prints_its_stacks_before_ci_gives_up_on_the_job() -> None:
    options = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["tool"]["pytest"]
    after = options["ini_options"].get("faulthandler_timeout", 0)
    ci = yaml.safe_load((ROOT / ".github/workflows/ci.yml").read_text(encoding="utf-8"))
    limits = [
        job["timeout-minutes"] * 60
        for job in ci["jobs"].values()
        if any(s.get("run", "").startswith("pytest") for s in job.get("steps", []))
    ]
    assert limits and 0 < after < min(limits)


LSTM_CORES = {f"core/tesseract-core{kind}-lstm.wasm.js" for kind in ("", "-simd", "-relaxedsimd")}


def _fetcher(tmp: Path) -> ModuleType:
    (tmp / "scripts").mkdir()
    copy = tmp / "scripts" / "fetch_ocr_assets.py"
    shutil.copy(ROOT / "scripts/fetch_ocr_assets.py", copy)
    spec = importlib.util.spec_from_file_location("kept_fetch_ocr_assets", copy)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _releases(module: ModuleType, monkeypatch: pytest.MonkeyPatch) -> list[str]:
    served: dict[str, bytes] = {}
    for item in [*module.ASSETS, *module.MODELS]:
        if "extract" in item:
            names = set(item["extract"])
            if any("core" in n for n in names):
                names |= {f"package/tesseract-core{k}.wasm.js" for k in ("", "-simd", "-relaxedsimd")}
                names |= {f"package/{Path(n).name}" for n in LSTM_CORES}
            packed = io.BytesIO()
            with tarfile.open(fileobj=packed, mode="w:gz") as tar:
                for name in sorted(names):
                    info = tarfile.TarInfo(name)
                    info.size = len(name)
                    tar.addfile(info, io.BytesIO(name.encode()))
            served[item["url"]] = packed.getvalue()
        else:
            served[item["url"]] = b"bytes of " + item["url"].encode()
        monkeypatch.setitem(item, "sha256", hashlib.sha256(served[item["url"]]).hexdigest())
    asked: list[str] = []

    def urlopen(request: urllib.request.Request, timeout: float) -> io.BytesIO:
        asked.append(request.full_url)
        return io.BytesIO(served[request.full_url])

    monkeypatch.setattr(urllib.request, "urlopen", urlopen)
    return asked


def _files(folder: Path) -> set[str]:
    return {p.relative_to(folder).as_posix() for p in folder.rglob("*") if p.is_file()}


@pytest.mark.parametrize("kind", ["ASSETS", "MODELS"])
def test_a_download_that_does_not_match_its_sha256_stops_the_fetch_unused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, kind: str
) -> None:
    module = _fetcher(tmp_path)
    _releases(module, monkeypatch)
    bad = getattr(module, kind)[0]
    monkeypatch.setitem(bad, "sha256", "0" * 64)
    with pytest.raises(SystemExit) as stopped:
        module.main()
    assert bad["url"] in str(stopped.value)
    got = _files(tmp_path / "src")
    assert not any(name.endswith(".tflite") for name in got)
    if kind == "ASSETS":
        assert not got


def test_the_scanner_s_model_lands_where_the_gateway_reads_it_and_not_among_the_served_files(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from mtg_gateway.scan import picture

    module = _fetcher(tmp_path)
    _releases(module, monkeypatch)
    assert module.main() == 0
    (model,) = [p for p in tmp_path.rglob("*.tflite")]
    package = picture.MODEL_FILE.parents[2]
    assert model.relative_to(tmp_path / "src" / "mtg_gateway") == picture.MODEL_FILE.relative_to(package)
    assert "static" not in model.parts


def test_every_download_names_a_fixed_release_never_a_moving_one(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    module = _fetcher(tmp_path)
    asked = _releases(module, monkeypatch)
    assert module.main() == 0
    for url in asked:
        assert not {"latest", "main", "master"} & set(url.split("/")), url
    (model,) = [u for u in asked if u.endswith(".tflite")]
    assert model.split("/")[-2].isdigit(), model


def test_the_fetched_ocr_cores_are_the_lstm_ones_the_scan_page_asks_for(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    page = (ROOT / "src/mtg_gateway/scan/static/scan.js").read_text(encoding="utf-8")
    assert re.search(r"createWorker\(\s*'eng',\s*1\b", page)
    module = _fetcher(tmp_path)
    _releases(module, monkeypatch)
    assert module.main() == 0
    vendor = tmp_path / "src/mtg_gateway/scan/static/vendor"
    assert {n for n in _files(vendor) if n.startswith("core/") and not n.endswith(".gz")} == LSTM_CORES


KEY = "mtg-InventedKeyForThisTest1"


class Wire:
    def __init__(self, request: bytes) -> None:
        self.request = io.BytesIO(request)
        self.sent = b""
        self.written = threading.Event()
        self.waiting = threading.Event()
        self.hang_up = threading.Event()
        self.asked_for_more = False

    def makefile(self, mode: str, buffering: int = -1) -> Wire:
        return self

    def readline(self, limit: int = -1) -> bytes:
        line = self.request.readline(limit)
        if not line:
            self.asked_for_more = True
        return line

    def read(self, count: int = -1) -> bytes:
        data = self.request.read(count)
        if not data:
            self.waiting.set()
            assert self.hang_up.wait(10)
        return data

    def sendall(self, data: bytes) -> None:
        self.sent += bytes(data)
        if b'"event": "open"' in self.sent:
            self.written.set()

    def flush(self) -> None:
        pass

    def close(self) -> None:
        pass


def _gateway(monkeypatch: pytest.MonkeyPatch) -> ModuleType:
    monkeypatch.setenv("PUSH_TEST_KEY", KEY)
    monkeypatch.setenv("PUSH_TEST_KEEPALIVE", "30")
    spec = importlib.util.spec_from_file_location(
        "kept_push_test_gateway", ROOT / "android/scripts/push_test_gateway.py"
    )
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setattr(module.Handler, "log_message", lambda *args: None)
    return module


def _call(module: ModuleType, method: str, path: str, body: dict[str, str] | None = None) -> bytes:
    raw = json.dumps(body).encode() if body is not None else b""
    head = f"{method} {path} HTTP/1.0\r\nContent-Length: {len(raw)}\r\n\r\n"
    wire = Wire(head.encode() + raw)
    module.Handler(wire, ("192.0.2.1", 1), None)
    return wire.sent.partition(b"\r\n\r\n")[2]


def _stream(module: ModuleType) -> tuple[Wire, threading.Thread]:
    request = f"GET /app/notifications/stream HTTP/1.1\r\nAuthorization: Bearer {KEY}\r\n\r\n"
    wire = Wire(request.encode())
    thread = threading.Thread(target=module.Handler, args=(wire, ("192.0.2.1", 1), None), daemon=True)
    thread.start()
    assert wire.written.wait(10)
    return wire, thread


def test_the_test_gateway_ends_a_stream_by_closing_its_connection(monkeypatch: pytest.MonkeyPatch) -> None:
    module = _gateway(monkeypatch)
    wire, thread = _stream(module)
    _call(module, "POST", "/control/drop", {})
    thread.join(10)
    assert not thread.is_alive()
    assert not wire.asked_for_more


def test_a_stalled_stream_is_no_longer_counted_or_sent_to(monkeypatch: pytest.MonkeyPatch) -> None:
    module = _gateway(monkeypatch)
    wire, thread = _stream(module)
    _call(module, "POST", "/control/stall", {})
    assert wire.waiting.wait(10)
    counted = json.loads(_call(module, "GET", "/control/state"))["connections"]
    _call(module, "POST", "/control/send", {"id": "m1", "title": "After the stall"})
    wire.hang_up.set()
    thread.join(10)
    assert counted == 0
    assert b"After the stall" not in wire.sent
