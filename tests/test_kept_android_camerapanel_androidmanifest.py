from __future__ import annotations

import re
from xml.etree import ElementTree

import pytest

from .kept_android import APP, CODE, ROOT, A, flat, function, in_order, manifest, resource, source

GRADLE = ROOT / "android" / "app" / "build.gradle.kts"
PANEL = "CameraPanel.kt"


def _gradle() -> str:
    return flat(GRADLE.read_text())


def _braces(text: str, header: str) -> str:
    m = re.search(header + r"[^{}]*\{", text)
    assert m, f"no block {header}"
    depth = 1
    for i in range(m.end(), len(text)):
        depth += (text[i] == "{") - (text[i] == "}")
        if depth == 0:
            return text[m.end() : i]
    raise AssertionError("unclosed block " + header)


def _fun(which: str) -> str:
    return function(PANEL, which)


def _string(name: str) -> str:
    found = resource("values/strings.xml").find(f"string[@name='{name.split('/')[-1]}']")
    assert found is not None and found.text
    return found.text


def test_the_package_id_is_read_from_the_one_file_that_names_it() -> None:
    values = re.findall(r"\bapplicationId(?:Suffix)? = (.*?)(?= \w+ = | \})", _gradle())
    assert len(values) == 1
    assert values[0].startswith('file("application-id.txt").readText()')


def test_the_app_links_flavor_is_not_built_without_a_gateway_host() -> None:
    components = _braces(_gradle(), r"\bbeforeVariants")
    condition = re.search(r"if \((.*?)\) \{ variant\.enable = false \}", components)
    assert condition
    assert 'variant.flavorName == "applinks"' in condition[1]
    assert "appLinksHost.isEmpty()" in condition[1]


def test_release_environment_variables_win_over_the_keystore_file() -> None:
    signing = _braces(_gradle(), r"\bsigningConfigs")
    first = re.match(r"\s*if \((.*?)\) \{", signing)
    assert first
    assert "RELEASE_KEYSTORE" in first[1] and "keystoreProps" not in first[1]
    assert re.search(r"\} else if \(keystoreProps\.exists\(\)\) \{", signing)


def test_the_release_build_shrinks_unused_library_code_with_the_android_rules() -> None:
    release = _braces(_braces(_gradle(), r"\bbuildTypes"), r"\brelease")
    assert "isMinifyEnabled = true" in release
    assert re.search(r'getDefaultProguardFile\("proguard-android[\w-]*\.txt"\)', release)


def test_lint_writes_the_text_report_that_ci_prints_when_it_fails() -> None:
    ci = flat((ROOT / ".github" / "workflows" / "ci.yml").read_text())
    assert re.search(r"lintPlainDebug\) \|\| \{ cat \S*lint-results-plainDebug\.txt", ci)
    assert "textReport = true" in _braces(_gradle(), r"\blint")


def test_jvm_tests_that_parse_pushes_have_a_real_org_json() -> None:
    tests = ROOT / "android/app/src/test/kotlin/local/mtgassistantgateway/app"
    assert "Push.parse(" in (tests / "PushTest.kt").read_text()
    assert "org.json" in source("Push.kt")
    assert re.search(r'testImplementation\("org\.json:json:\d+"\)', _gradle())


def test_android_is_asked_to_verify_the_app_links_claim() -> None:
    tree = ElementTree.parse(ROOT / "android/app/src/applinks/AndroidManifest.xml")
    claims = [
        f
        for f in tree.getroot().iter("intent-filter")
        if any(d.get(A + "scheme") == "https" for d in f.findall("data"))
    ]
    assert claims
    assert all(f.get(A + "autoVerify") == "true" for f in claims)


def _permissions() -> set[str | None]:
    return {p.get(A + "name") for p in manifest().findall("uses-permission")}


def test_watching_for_the_network_to_return_has_its_permission() -> None:
    assert any("NetworkCallback(" in p.read_text() for p in CODE.glob("*.kt"))
    assert "android.permission.ACCESS_NETWORK_STATE" in _permissions()


def test_starting_the_connection_again_after_a_reboot_has_its_permission() -> None:
    actions = {a.get(A + "name") for a in manifest().iter("action")}
    assert "android.intent.action.BOOT_COMPLETED" in actions
    assert "android.permission.RECEIVE_BOOT_COMPLETED" in _permissions()


def test_a_device_without_a_camera_can_still_install_the_app() -> None:
    features = {f.get(A + "name"): f.get(A + "required") for f in manifest().findall("uses-feature")}
    assert features.get("android.hardware.camera") == "false"
    assert all(v == "false" for k, v in features.items() if str(k).startswith("android.hardware."))


def test_sign_in_cookies_and_page_storage_are_left_out_of_android_11_backups() -> None:
    app = manifest().find("application")
    assert app is not None
    assert app.get(A + "allowBackup") == "false"


@pytest.mark.parametrize(
    ("attribute", "sections"),
    [("dataExtractionRules", ["cloud-backup", "device-transfer"]), ("fullBackupContent", ["."])],
)
def test_nothing_stored_is_backed_up_or_moved_to_another_phone(attribute: str, sections: list[str]) -> None:
    app = manifest().find("application")
    assert app is not None
    reference = app.get(A + attribute)
    assert reference and reference.startswith("@xml/")
    rules = resource(f"xml/{reference.removeprefix('@xml/')}.xml")
    for name in sections:
        section = rules if name == "." else rules.find(name)
        assert section is not None
        assert not section.findall("include")
        excluded = {e.get("domain") for e in section.findall("exclude") if e.get("path") == "."}
        assert {"root", "file", "database", "sharedpref", "external"} <= excluded


def test_the_launcher_shows_the_short_name_and_settings_the_full_one() -> None:
    app = manifest().find("application")
    assert app is not None
    launcher = [
        a
        for a in app.findall("activity")
        if any(c.get(A + "name") == "android.intent.category.LAUNCHER" for c in a.iter("category"))
    ]
    assert len(launcher) == 1
    short = _string(str(launcher[0].get(A + "label")))
    full = _string(str(app.get(A + "label")))
    assert len(short) < len(full)


def test_a_light_or_dark_switch_waits_for_the_next_page_before_redrawing() -> None:
    main = next(a for a in manifest().iter("activity") if str(a.get(A + "name")).endswith(".MainActivity"))
    assert "uiMode" in str(main.get(A + "configChanges")).split("|")
    changed = function("MainActivity.kt", "onConfigurationChanged")
    assert "themePending = " in changed and "recreate()" not in changed


def test_the_gateway_connection_runs_as_special_use_as_no_other_service_type_fits() -> None:
    service = next(s for s in manifest().iter("service") if str(s.get(A + "name")).endswith(".NotifyService"))
    assert service.get(A + "foregroundServiceType") == "specialUse"
    assert "android.permission.FOREGROUND_SERVICE_SPECIAL_USE" in _permissions()


@pytest.mark.parametrize("receiver", ["$Tick", "$MarkRead", "$CopyReceiver"])
def test_no_other_app_can_reach_the_apps_own_receivers(receiver: str) -> None:
    found = [r for r in manifest().iter("receiver") if str(r.get(A + "name")).endswith(receiver)]
    assert len(found) == 1
    assert found[0].get(A + "exported") == "false"
    assert found[0].find("intent-filter") is None


def test_the_camera_panel_stays_dark_so_its_text_reads_over_the_viewfinder() -> None:
    inflated = re.search(
        r"val view: View = LayoutInflater\.from\(ContextThemeWrapper\(activity, R\.style\.(\w+)\)\)",
        flat(source(PANEL)),
    )
    assert inflated
    name = inflated[1].replace("_", ".")
    styles = [
        s
        for path in sorted((APP / "res").glob("values*/themes.xml"))
        for s in ElementTree.parse(path).getroot().findall(f"style[@name='{name}']")
    ]
    assert styles
    for style in styles:
        parent = str(style.get("parent"))
        assert "Light" not in parent and "DayNight" not in parent


def test_touches_on_the_camera_panel_never_reach_the_page_underneath() -> None:
    assert re.search(r"\binit \{ view\.isClickable = true\b", flat(source(PANEL)))


def test_the_preview_is_centre_cropped_as_the_dashed_box_mapping_assumes() -> None:
    kinds = re.findall(r"previewView\.scaleType = PreviewView\.ScaleType\.(\w+)", source(PANEL))
    assert kinds == ["FILL_CENTER"]


def test_the_flash_slider_is_read_out_by_its_own_name_not_the_exposure_one() -> None:
    named = re.search(
        r"torchStrength\.contentDescription = activity\.getString\(R\.string\.(\w+)\)",
        source(PANEL),
    )
    assert named
    assert _string(named[1]) != _string("exposure")


def test_leaving_the_panel_waits_for_the_camera_to_close_before_the_page_is_told() -> None:
    destroy = _fun("destroy")
    at_once = re.search(r".*\bif \(([^{}]*)\) \{ onClosed\(\) return \}", destroy)
    assert at_once
    assert [c.strip() for c in at_once[1].split("||")] == [
        "state == null",
        "state.value?.type == CameraState.Type.CLOSED",
    ]
    assert re.search(r"cs\.type == CameraState\.Type\.CLOSED\) finish\.run\(\)", destroy)
    assert "state.observeForever(observer)" in destroy
    assert re.search(r"panel\.destroy \{.*ScanGlue\.END", function("MainActivity.kt", "closeCamera"))


def test_closing_the_camera_hands_the_lens_back() -> None:
    assert "closeCamera()" in _fun("pause") and "pause()" in _fun("destroy")
    assert re.search(r"\b(p|provider)\?\.unbindAll\(\)", _fun("closeCamera"))


def test_a_still_that_never_arrives_cannot_leave_shoot_frozen() -> None:
    assert in_order(
        _fun("capture"),
        r"shoot\.isEnabled = false",
        r"ui\.postDelayed\(captureWatchdog, \w+\)",
        r"OnceGate",
    )
    assert re.search(r"val captureWatchdog = Runnable \{ if \(capturing\) captureFailed\(", source(PANEL))
    assert in_order(_fun("captureFailed"), r"capturing = false", r"shoot\.isEnabled = camera")


def test_a_focus_answer_for_a_shot_already_given_up_on_takes_no_picture() -> None:
    capture = _fun("capture")
    gate = re.search(r"OnceGate \{ if \(([^{}]*)\) takePicture\(ic\) \}", capture)
    assert gate and "token == shotToken" in gate[1].split(" && ")
    assert in_order(capture, r"val token = \+\+shotToken", r"OnceGate")


def test_the_picture_waits_for_focus_on_the_dashed_box_to_finish_or_time_out() -> None:
    capture = _fun("capture")
    between = re.search(r"startFocusAndMetering\(action\)(.*?)focus\.addListener\(", capture)
    assert between and between[1].strip() == ""
    assert in_order(
        capture,
        r"createPoint\(box\.centerX\(\), box\.centerY\(\)\)",
        r"focus\.addListener\(\{",
        r"gate\.fire\(\) \}, activity\.mainExecutor\)",
        r"ui\.postDelayed\(\{",
        r"gate\.fire\(\) \}, FOCUS_TIMEOUT_MS\)",
    )


def test_every_shot_takes_the_rotation_of_that_moment() -> None:
    assert in_order(
        _fun("takePicture"),
        r"ic\.targetRotation = displayRotation\(\)",
        r"ic\.takePicture\(",
    )


def test_a_picture_from_a_camera_closed_meanwhile_is_dropped() -> None:
    take = _fun("takePicture")
    saved = take[take.index("fun onImageSaved") : take.index("fun onError")]
    assert in_order(saved, r"if \(imageCapture !== wanted\) return", r"onJpeg\(")


def test_a_picture_the_watchdog_gave_up_on_is_ignored() -> None:
    assert in_order(
        _fun("onJpeg"),
        r"if \(!capturing\) return",
        r"removeCallbacks\(captureWatchdog\)",
        r"host\.photo\(",
    )


def test_a_late_picture_is_not_sent_while_the_page_still_has_another() -> None:
    assert in_order(
        _fun("onJpeg"),
        r"if \([^{}]*\|\| awaitingPage\b[^{}]*\) return",
        r"awaitingPage = true",
        r"host\.photo\(",
    )


def test_a_camera_failure_logs_its_code_and_shows_only_plain_words() -> None:
    failed = _fun("cameraFailed")
    assert re.search(r'Log\.w\(TAG, "[^"]*\$code', failed)
    assert re.search(r"status\.text = activity\.getString\(R\.string\.camera_error\) \}$", failed)
    assert "%" not in _string("camera_error")


def test_preview_and_photo_shapes_are_compared_in_the_photos_orientation() -> None:
    turns = re.findall(r"uprightSize\([^()]*, (\w+)\.rotationDegrees\)", _fun("guideFractions"))
    assert turns == ["cr", "cr"]
    assert "val cr = imageCapture?.resolutionInfo" in _fun("guideFractions")


def test_no_dashed_box_is_sent_when_preview_and_photo_differ_in_shape() -> None:
    guide = _fun("guideFractions")
    check = re.search(r"if \(Math\.abs\(pa - ca\) > ([\d.]+)f\) return null", guide)
    assert check and float(check[1]) < 3 / 2 - 4 / 3
    assert guide.index(check[0]) < guide.index("TorchMath.guideFractions(")


def test_save_photo_is_not_flashed_while_auto_goes_on_to_the_next_shot() -> None:
    offered = re.search(r"showSave\((.*?)\) if \(autoToggle", _fun("pageDone"))
    assert offered
    assert "!autoToggle.isChecked" in offered[1].split(" && ")


def test_text_recognition_progress_starts_the_wait_for_the_page_over() -> None:
    assert re.search(
        r'if \(awaitingPage && \(state == "loading" \|\| state == "ready"\)\) \{ '
        r"ui\.removeCallbacks\(watchdog\) ui\.postDelayed\(watchdog, PAGE_TIMEOUT_MS\) \}",
        _fun("onOcr"),
    )


def test_an_event_without_this_panels_nonce_does_nothing() -> None:
    events = _fun("onScanEvent")
    assert in_order(
        events,
        r'if \(ev\.optString\("nonce"\) != nonce\) return',
        r'ev\.optString\("type"\)',
        r"showResult\(",
    )
