from __future__ import annotations

import hashlib
import json
import math
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from xml.etree import ElementTree

import pytest

from .kept_android import APP, ROOT, A, flat, function, in_order, manifest, resource, source

SCRIPTS = ROOT / "android/scripts"
PKG = "local.invented.app"


def test_a_gateway_check_that_fails_never_shows_the_http_status_code() -> None:
    check = function("SetupActivity.kt", "checkHealth")
    shown = re.findall(r"getString\(R\.string\.(setup_\w+)([^\n]*?)(?= \}| return| val| if| else|$)", check)
    assert [name for name, _ in shown].count("setup_not_gateway") == 2
    assert all(rest.strip() in ("", ")") for _, rest in shown), shown


def test_a_gateway_that_is_only_degraded_is_still_accepted() -> None:
    check = function("SetupActivity.kt", "checkHealth")
    accepted = re.search(r'optString\("status"\) in setOf\(([^)]*)\)', check).group(1)
    routes = (ROOT / "src/mtg_gateway/gateway_routes.py").read_text()
    answers = re.search(r'\{"status": "(\w+)" if down else "(\w+)"\}', routes).groups()
    assert set(re.findall(r'"(\w+)"', accepted)) == set(answers) == {"ok", "degraded"}


def test_only_a_card_the_page_matched_is_reported_as_found() -> None:
    line = function("ShotLine.kt", "of")
    assert re.search(r"(pending && )?matched && name\.isNotEmpty\(\) -> Outcome\.Found\(", line)
    assert line.count("Outcome.Found(") == 1


def test_a_check_is_noted_before_asking_so_an_unreachable_gateway_is_not_asked_on_every_return() -> None:
    check = function("Updater.kt", "check")
    assert in_order(check, r"Thread \{", r"prefs\.lastUpdateCheck = System", r"try \{", r"latest\(api\)")
    assert check.count("lastUpdateCheck =") == 1


def test_an_app_signed_with_another_key_is_never_offered() -> None:
    check = function("Updater.kt", "check")
    assert in_order(
        check,
        r"!AppUpdate\.sameSigner\(installedCerts\(\), found\.cert\) ->",
        r"R\.string\.update_other_key",
        r"else -> \(\{ ui\.showOffer\(found\) \}\)",
    )


def test_later_silences_a_version_only_for_checks_nobody_asked_for() -> None:
    check = function("Updater.kt", "check")
    assert re.search(r"!manual && AppUpdate\.snoozed\(", check)


def test_an_odd_package_manager_answer_never_crashes_the_update_check() -> None:
    check = function("Updater.kt", "check")
    assert in_order(check, r"try \{", r"installedCerts\(\)", r"catch \(e: (RuntimeException|Exception)\)")


def test_a_failed_save_logs_why_and_tells_the_person_without_the_technical_reason() -> None:
    install = function("Updater.kt", "install")
    said = re.findall(r"R\.string\.update_save_failed\)(\s*\S*)", install)
    assert len(said) == 2 and all(after.strip() == "}" for after in said), said
    assert re.search(r'Log\.w\(TAG, "update not saved: \$\{e\.message\}"\)', install)


def test_a_gateway_that_ships_no_app_means_nothing_to_offer_not_a_failed_check() -> None:
    assert re.search(r"if \(code == 404\) NotShipped\(\)", function("Updater.kt", "open"))
    assert re.search(r"catch \(e: NotShipped\) \{ return null \}", function("Updater.kt", "latest"))


def test_the_update_check_never_follows_a_redirect_to_a_sign_in_page() -> None:
    opened = function("Updater.kt", "open")
    assert in_order(opened, r"conn\.instanceFollowRedirects = false", r"conn\.responseCode")
    assert re.search(r"if \(code != 200\)", opened)


def test_a_download_whose_certificates_android_leaves_out_is_read_the_older_way() -> None:
    info = function("Updater.kt", "archiveInfo")
    assert in_order(
        info,
        r"GET_SIGNING_CERTIFICATES",
        r"if \(withSigners\?\.signingInfo != null\) return withSigners",
        r"return pm\.getPackageArchiveInfo\(apk\.path, PackageManager\.GET_SIGNATURES\)",
    )


def colors(night: bool = False) -> dict[str, str]:
    found = {c.get("name"): c.text for c in resource("values/colors.xml").iter("color")}
    if night:
        found |= {c.get("name"): c.text for c in resource("values-night/colors.xml").iter("color")}
    return found


def rgb(value: str) -> tuple[int, ...]:
    return tuple(int(value[-6:][i : i + 2], 16) for i in (0, 2, 4))


def contrast(one: str, other: str) -> float:
    def light(value: str) -> float:
        parts = [c / 255 for c in rgb(value)]
        r, g, b = [c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in parts]
        return 0.2126 * r + 0.7152 * g + 0.0722 * b

    high, low = sorted((light(one), light(other)), reverse=True)
    return (high + 0.05) / (low + 0.05)


@pytest.mark.parametrize("night", [False, True])
def test_a_disabled_orange_button_keeps_readable_text_on_its_grey_fill(night: bool) -> None:
    items = resource("color/button_primary_text.xml").findall("item")
    disabled = next(i for i in items if i.get(A + "state_enabled") in ("false", None))
    text = disabled.get(A + "color").removeprefix("@color/")
    assert contrast(colors(night)[text], colors(night)["surface_2"]) >= 4.5


@pytest.mark.parametrize("night", [False, True])
def test_text_on_the_orange_fill_is_dark_enough_to_read(night: bool) -> None:
    assert contrast(colors(night)["on_accent"], colors(night)["accent"]) >= 4.5


def card_reach(layer: str) -> float:
    group = resource(f"drawable/{layer}").find("group")
    card = group.find("path")
    steps = re.findall(r"([MhvaL])([^MhvaLz]*)", card.get(A + "pathData"))
    x = y = radius = 0.0
    points = []
    for command, rest in steps:
        nums = [float(n) for n in re.findall(r"-?\d+(?:\.\d+)?", rest)]
        if command == "M":
            x, y = nums[0], nums[1]
        elif command == "h":
            x += nums[0]
        elif command == "v":
            y += nums[0]
        else:
            radius = nums[0]
            x, y = x + nums[-2], y + nums[-1]
        points.append((x, y))
    px, py = float(group.get(A + "pivotX")), float(group.get(A + "pivotY"))
    wide = max(abs(x - px) for x, _ in points) - radius
    tall = max(abs(y - py) for _, y in points) - radius
    reach = math.hypot(wide, tall) + radius + float(card.get(A + "strokeWidth")) / 2
    return reach * max(float(group.get(A + "scaleX")), float(group.get(A + "scaleY")))


@pytest.mark.parametrize("layer", ["ic_launcher_foreground.xml", "ic_launcher_monochrome.xml"])
def test_the_launcher_icons_tilted_card_stays_inside_the_33dp_safe_zone(layer: str) -> None:
    assert card_reach(layer) <= 33


def test_the_themed_icons_card_is_an_outline_so_what_is_inside_it_still_shows() -> None:
    card, *inside = resource("drawable/ic_launcher_monochrome.xml").find("group").findall("path")
    assert card.get(A + "fillColor") is None and card.get(A + "strokeColor")
    assert inside and all(p.get(A + "fillColor") for p in inside)


def test_the_error_box_always_offers_changing_the_gateway() -> None:
    page = resource("layout/activity_main.xml")
    box = next(e for e in page.iter() if e.get(A + "id") == "@+id/error_box")
    button = next(e for e in box.iter() if e.get(A + "id") == "@+id/error_change")
    assert button.get(A + "visibility") is None
    wired = r"R\.id\.error_change\)\.setOnClickListener \{ changeGateway\(\) \}"
    assert re.search(wired, flat(source("MainActivity.kt")))


def test_every_text_field_has_a_label_that_names_it_for_screen_readers() -> None:
    fields = 0
    for layout in (APP / "res/layout").glob("*.xml"):
        root = ElementTree.parse(layout).getroot()
        labelled = {e.get(A + "labelFor", "").split("/")[-1] for e in root.iter()}
        for field in root.iter("EditText"):
            fields += 1
            assert field.get(A + "id").split("/")[-1] in labelled, layout.name
    assert fields


@pytest.mark.parametrize("night", [False, True])
def test_the_always_dark_camera_screens_text_reads_whatever_the_phones_setting(night: bool) -> None:
    used = [e.get(A + "textColor") for e in resource("layout/camera_panel.xml").iter()]
    names = [u.removeprefix("@color/") for u in used if u]
    assert len(names) >= 4
    weak = [n for n in names if contrast(colors(night)[n], colors(night)["cam_bg"]) < 4.5]
    assert not weak, weak


def test_the_shutter_is_the_camera_rows_only_orange_button() -> None:
    styles = {
        s.get("name"): {i.get("name"): i.text for i in s} for s in resource("values/styles.xml").iter("style")
    }
    orange = {
        f"@drawable/{f.stem}"
        for f in (APP / "res/drawable").glob("*.xml")
        if any(s.get(A + "color") == "@color/accent" for s in ElementTree.parse(f).getroot().iter("solid"))
    }
    filled = []
    for view in resource("layout/camera_panel.xml").iter():
        style = styles.get(view.get("style", "").removeprefix("@style/"), {})
        if view.get(A + "background", style.get("android:background")) in orange:
            filled.append(view.get(A + "id"))
    assert filled == ["@+id/shoot"]


def test_a_checked_camera_toggle_is_a_light_see_through_tint_not_orange() -> None:
    tint = colors()["cam_tint_on"]
    red, green, blue = rgb(tint)
    assert red == green == blue >= 200 and 0 < int(tint[1:3], 16) < 128
    assert "@color/cam_tint_on" in (APP / "res/drawable/button_toggle_bg.xml").read_text()


def test_the_launcher_name_is_short_enough_that_launchers_neither_cut_nor_wrap_it() -> None:
    activity = next(a for a in manifest().iter("activity") if a.get(A + "name").endswith("MainActivity"))
    key = activity.get(A + "label").removeprefix("@string/")
    name = next(s.text for s in resource("values/strings.xml").iter("string") if s.get("name") == key)
    assert len(name) <= 12


def theme(folder: str, name: str) -> tuple[str, dict[str, str]]:
    style = next(s for s in resource(f"{folder}/themes.xml").iter("style") if s.get("name") == name)
    return style.get("parent"), {i.get("name"): i.text for i in style}


@pytest.mark.parametrize(("folder", "night"), [("values", False), ("values-night", True)])
def test_the_status_bar_is_the_colour_of_the_pages_top_bar(folder: str, night: bool) -> None:
    bar = theme(folder, "Theme.MtgAssistantGateway")[1]["android:statusBarColor"]
    css = (ROOT / "src/mtg_gateway/theme.py").read_text()
    pages = re.findall(r"--navbar-bg:(#[0-9a-f]{6})", css)
    assert colors(night)[bar.removeprefix("@color/")] == pages[1 if night else 0]


def test_the_camera_panel_is_dark_whatever_the_phones_setting() -> None:
    parent, _ = theme("values", "Theme.MtgAssistantGateway.Camera")
    assert parent == "@android:style/Theme.Material.NoActionBar"
    overrides = [s.get("name") for s in resource("values-night/themes.xml").iter("style")]
    assert "Theme.MtgAssistantGateway.Camera" not in overrides
    assert "R.style.Theme_MtgAssistantGateway_Camera" in source("CameraPanel.kt")


EVERY_DOMAIN = {
    "root",
    "file",
    "database",
    "sharedpref",
    "external",
    "device_root",
    "device_file",
    "device_database",
    "device_sharedpref",
}


@pytest.mark.parametrize(
    ("path", "section"),
    [
        ("xml/backup_rules.xml", None),
        ("xml/data_extraction_rules.xml", "cloud-backup"),
        ("xml/data_extraction_rules.xml", "device-transfer"),
    ],
)
def test_no_sign_in_cookie_or_saved_gateway_is_ever_backed_up_or_moved(
    path: str, section: str | None
) -> None:
    rules = resource(path) if section is None else resource(path).find(section)
    assert {e.get("domain") for e in rules.findall("exclude") if e.get("path") == "."} == EVERY_DOMAIN
    assert not rules.findall("include")


def stand_in(folder: Path, name: str, body: str) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    (folder / name).write_text("#!/usr/bin/env bash\n" + body)
    (folder / name).chmod(0o755)


class Tree:
    def __init__(self, base: Path) -> None:
        self.base, self.bin, self.sdk = base, base / "bin", base / "sdk"
        self.android = base / "android"
        (self.android / "scripts").mkdir(parents=True)
        (self.android / "app").mkdir()
        (base / "scripts").mkdir()
        self.sdk.mkdir()
        for name in ("build.sh", "push-test.sh"):
            shutil.copy(SCRIPTS / name, self.android / "scripts" / name)
        shutil.copy(ROOT / "scripts/release_version.py", base / "scripts")
        shutil.copy(ROOT / "VERSION", base / "VERSION")
        (self.android / "app/application-id.txt").write_text(PKG + "\n")
        for tool in ("java", "curl", "unzip"):
            stand_in(self.bin, tool, "exit 0\n")
        os.symlink(sys.executable, self.bin / "python3")

    def build(self, *args: str, **env: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            ["bash", str(self.android / "scripts/build.sh"), *args],
            cwd=self.base,
            capture_output=True,
            text=True,
            timeout=60,
            env={"PATH": f"{self.bin}:/usr/bin:/bin", **env},
        )


def test_command_line_tools_that_do_not_match_the_pinned_checksum_stop_the_build(tmp_path: Path) -> None:
    tree = Tree(tmp_path)
    stand_in(tree.bin, "curl", 'while [ "$1" != -o ]; do shift; done\necho tampered > "$2"\n')
    stand_in(tree.bin, "unzip", f"touch {tmp_path}/unpacked\nexit 1\n")
    r = tree.build("debug")
    assert r.returncode == 1 and "checksum mismatch" in r.stderr, r.stderr
    assert not (tmp_path / "unpacked").exists()


@pytest.mark.parametrize(
    ("env", "passed"),
    [
        ({"UPDATE_REPO": ""}, ["-PupdateRepo="]),
        ({"UPDATE_REPO": "invented/name"}, ["-PupdateRepo=invented/name"]),
        ({}, []),
    ],
)
def test_an_update_repo_set_but_empty_is_passed_on_to_turn_the_update_check_off(
    tmp_path: Path, env: dict[str, str], passed: list[str]
) -> None:
    tree = Tree(tmp_path)
    stand_in(tree.android, "gradlew", f'printf "%s\\n" "$@" > {tmp_path}/args\nexit 1\n')
    tree.build("debug", ANDROID_HOME=str(tree.sdk), **env)
    args = (tmp_path / "args").read_text().splitlines()
    assert [a for a in args if a.startswith("-PupdateRepo")] == passed


SIGNING = {"RELEASE_KEY_ALIAS": "invented", "RELEASE_STORE_PASS": "not-a-secret"}


def test_a_keystore_named_by_a_relative_path_reaches_gradle_as_an_absolute_one(tmp_path: Path) -> None:
    tree = Tree(tmp_path)
    (tmp_path / "release.keystore").write_text("key")
    stand_in(tree.android, "gradlew", f'echo "$RELEASE_KEYSTORE" > {tmp_path}/seen\nexit 1\n')
    tree.build("release", ANDROID_HOME=str(tree.sdk), RELEASE_KEYSTORE="release.keystore", **SIGNING)
    assert (tmp_path / "seen").read_text().strip() == str(tmp_path / "release.keystore")


def release(tmp_path: Path, apk_cert: str) -> tuple[subprocess.CompletedProcess[str], Path]:
    tree = Tree(tmp_path)
    (tmp_path / "release.keystore").write_text("key")
    out = tree.android / "app/build/outputs"
    stand_in(
        tree.android,
        "gradlew",
        f"mkdir -p {out}/apk/plain/release {out}/bundle/plainRelease\n"
        f"echo apk > {out}/apk/plain/release/app-plain-release.apk\n"
        f"echo aab > {out}/bundle/plainRelease/app-plain-release.aab\n",
    )
    stand_in(tree.android / "scripts", "check-release-manifest.sh", "exit 0\n")
    stand_in(
        tree.bin,
        "keytool",
        'while [ $# -gt 0 ]; do [ "$1" = -file ] && printf certificate > "$2"; shift; done\nexit 0\n',
    )
    tools = tree.sdk / "build-tools/36.0.0"
    stand_in(tools, "apksigner", f'echo "Signer #1 certificate SHA-256 digest: {apk_cert}"\n')
    code = subprocess.run(
        [sys.executable, str(tmp_path / "scripts/release_version.py"), "code"],
        capture_output=True,
        text=True,
        check=True,
    ).stdout.strip()
    stand_in(tools, "aapt2", f"echo \"package: versionCode='{code}'\"\n")
    r = tree.build(
        "release",
        ANDROID_HOME=str(tree.sdk),
        RELEASE_KEYSTORE=str(tmp_path / "release.keystore"),
        **SIGNING,
    )
    return r, tree.android / "out/mtg-assistant-gateway.json"


def test_an_apk_apksigner_reports_under_another_certificate_fails_the_release(tmp_path: Path) -> None:
    r, described = release(tmp_path, "ab" * 32)
    assert r.returncode == 1 and "does not report the keystore's certificate" in r.stderr, r.stderr
    assert not described.exists()


def test_a_build_with_its_own_package_id_writes_that_id_for_the_gateway_to_vouch_for(tmp_path: Path) -> None:
    cert = hashlib.sha256(b"certificate").hexdigest()
    r, described = release(tmp_path, cert)
    assert r.returncode == 0, r.stderr
    written = json.loads(described.read_text())
    assert (written["package_name"], written["cert_sha256"]) == (PKG, cert)


def prepare(tmp_path: Path) -> tuple[Path, list[Path]]:
    tree = Tree(tmp_path)
    stand_in(
        tree.bin,
        "openssl",
        'while [ $# -gt 0 ]; do case "$1" in -out|-keyout) echo x > "$2";; esac; shift; done\n',
    )
    before = set(tree.android.rglob("*"))
    subprocess.run(
        ["bash", str(tree.android / "scripts/push-test.sh"), "--prepare", str(tmp_path / "certs")],
        check=True,
        capture_output=True,
        timeout=60,
        env={"PATH": f"{tree.bin}:/usr/bin:/bin"},
    )
    return tree.android / "app", [p for p in set(tree.android.rglob("*")) - before if p.is_file()]


def test_only_a_debug_build_is_told_to_trust_the_push_tests_certificate(tmp_path: Path) -> None:
    _, written = prepare(tmp_path)
    configs = [p for p in written if p.name == "push_test_network.xml"]
    assert len(configs) == 1
    root = ElementTree.parse(configs[0]).getroot()
    assert [child.tag for child in root] == ["debug-overrides"]
    assert "@raw/push_test_ca" in [c.get("src") for c in root.iter("certificates")]


def test_the_push_tests_hook_and_certificate_are_written_only_into_the_debug_source_set(
    tmp_path: Path,
) -> None:
    app, written = prepare(tmp_path)
    assert any(p.name == "PushTestHooks.kt" for p in written)
    assert all(p.is_relative_to(app / "src/debug") for p in written), written


def script_part(pattern: str) -> str:
    found = re.search(pattern, (SCRIPTS / "push-test.sh").read_text(encoding="utf-8"))
    assert found, pattern
    return found.group(0)


def seconds(name: str, text: str) -> int:
    return int(re.search(rf"const val {name} = ([\d_]+)", text).group(1).replace("_", "")) // 1000


def test_a_delivery_is_waited_for_past_the_apps_own_recovery_from_a_silent_connection() -> None:
    push = source("Push.kt")
    connect = re.search(r"c\.connectTimeout = ([\d_]+)", function("NotifyService.kt", "listen"))
    recovery = seconds("READ_TIMEOUT_MS", push) + seconds("ALARM_SLACK_MS", push)
    recovery += int(connect.group(1).replace("_", "")) // 1000
    assert int(script_part(r"(?m)^DELIVER=(\d+)$").split("=")[1]) > recovery


@pytest.mark.parametrize("check", ['shows "Invented title"', "running", "key_stored"])
def test_a_match_early_in_a_long_dump_still_passes_under_pipefail(tmp_path: Path, check: str) -> None:
    stand_in(
        tmp_path,
        "adb",
        'echo "Invented title NotifyService"\n'
        'echo "<string name=\\"push_key\\">invented-key</string>"\n'
        "yes filler | head -n 400000\n",
    )
    names = ("notes", "prefs", "shows", "running", "key_stored")
    parts = "\n".join(script_part(rf"(?m)^{n}\(\) .*$") for n in names)
    r = subprocess.run(
        ["bash", "-c", f"set -uo pipefail\nPKG={PKG}\nKEY=invented-key\n{parts}\n{check}\n"],
        capture_output=True,
        timeout=60,
        env={"PATH": f"{tmp_path}:/usr/bin:/bin"},
    )
    assert r.returncode == 0


def recents(tmp_path: Path, dump: str) -> list[str]:
    (tmp_path / "dump").write_text(dump)
    stand_in(tmp_path, "adb", f"cat {tmp_path}/dump\n")
    function_text = script_part(r"(?ms)^recents_tasks\(\) \{\n.*?^\}\n")
    r = subprocess.run(
        ["bash", "-c", f"PKG={PKG}\n{function_text}\nrecents_tasks\n"],
        capture_output=True,
        text=True,
        check=True,
        timeout=60,
        env={"PATH": f"{tmp_path}:{Path(sys.executable).parent}:/usr/bin:/bin"},
    )
    return r.stdout.splitlines()


def task(number: int, header: str, *lines: str) -> str:
    return f"  * Recent #{number}: Task{{ab{number} {header}}}\n" + "".join(f"    {n}\n" for n in lines)


def test_a_recents_task_never_takes_in_what_is_printed_after_it(tmp_path: Path) -> None:
    dump = (
        task(0, f"A=10001:{PKG} U=0", "mHidden=false")
        + "  Fallback home: hidden=true\n"
        + task(1, "A=10002:org.invented.launcher U=0", "mHidden=false")
        + f"  Last launched: realActivity={PKG}/.MainActivity\n"
    )
    listed = recents(tmp_path, dump)
    assert len(listed) == 1 and "Recent #0" in listed[0], listed


@pytest.mark.parametrize(
    "header",
    [f"type=standard A=10001:{PKG} U=0", f"I={PKG}/.MainActivity U=0"],
)
def test_the_app_is_found_in_recents_from_a_task_header_alone(tmp_path: Path, header: str) -> None:
    assert len(recents(tmp_path, task(0, header))) == 1


@pytest.mark.parametrize(
    "mark", ["inRecents=false", "isAvailable=false", "excludeFromRecents", "mHidden=true", "hidden=true"]
)
def test_a_task_nobody_can_swipe_away_is_not_counted_as_in_recents(tmp_path: Path, mark: str) -> None:
    dump = task(0, f"A=10001:{PKG} U=0", mark) + task(1, f"A=10001:{PKG} U=0", "mHidden=false")
    listed = recents(tmp_path, dump)
    assert len(listed) == 1 and "Recent #1" in listed[0], listed
