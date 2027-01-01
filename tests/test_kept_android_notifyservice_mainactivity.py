from __future__ import annotations

import json
import re
import shutil
import subprocess

import pytest

from mtg_gateway.notify import STREAM_KEEPALIVE

from .kept_android import CODE, ROOT, flat, function, in_order, source
from .test_scan_browser import GLUE_NONCE, android_glue

needs_node = pytest.mark.skipif(shutil.which("node") is None, reason="node is needed to run the glue")


def block(name: str, start: str) -> str:
    text = source(name)
    m = re.search(start, text)
    assert m, f"{name} has no {start}"
    at = text.index("{", m.end() - 1)
    depth = 0
    for i in range(at, len(text)):
        depth += (text[i] == "{") - (text[i] == "}")
        if depth == 0:
            return flat(text[m.start() : i + 1])
    raise AssertionError("unclosed block")


def number(name: str, const: str) -> int:
    m = re.search(rf"const val {const} = ([\d_]+)", source(name))
    assert m, const
    return int(m.group(1).replace("_", ""))


def bridge_methods() -> dict[str, str]:
    bridge = block("MainActivity.kt", r"private inner class NativeBridge ")
    parts = bridge.split("@JavascriptInterface")[1:]
    return {re.search(r"fun (\w+)\(", p).group(1): p for p in parts}


def test_a_new_window_link_to_a_gateway_page_opens_in_the_app_itself() -> None:
    popup = block("MainActivity.kt", r"override fun onCreateWindow\(")
    assert re.search(
        r"if \(GatewayUrl\.isGateway\(origin, url\)\) web\.loadUrl\(url\) else openExternal", popup
    )


def test_a_popup_that_never_navigates_is_destroyed_after_a_while() -> None:
    popup = block("MainActivity.kt", r"override fun onCreateWindow\(")
    assert re.search(r"popup\.postDelayed\(\{ popup\.destroy\(\) \}, [\d_]+\)", popup)


def test_the_bridge_notes_which_page_called_when_the_call_arrives_not_on_the_ui_thread() -> None:
    gate = block("MainActivity.kt", r"private fun onGatewayPage\(")
    assert in_order(gate, r"val gen = pageGen\b", r"web\.post \{")


def test_a_bridge_call_from_a_replaced_page_does_nothing_on_the_next_one() -> None:
    gate = block("MainActivity.kt", r"private fun onGatewayPage\(")
    posted = gate.split("web.post {", 1)[1]
    assert in_order(posted, r"gen == pageGen &&", r"gatewayPage", r"action\(\)")


def test_every_bridge_method_that_tells_or_does_something_answers_only_a_gateway_page() -> None:
    methods = bridge_methods()
    assert {"version", "signInReturn", "notificationsState", "pullAllowed", "openCamera"} <= set(methods)
    open_to_all = [n for n, body in methods.items() if not re.search(r"onGatewayPage|gatewayPage", body)]
    assert open_to_all == ["backKey"]


def test_an_open_layer_takes_the_back_key_at_once_even_on_the_first_page() -> None:
    layer = bridge_methods()["layer"]
    assert in_order(layer, r"layerOpen = open", r"syncBackCallback\(\)")
    assert "layerOpen" in function("MainActivity.kt", "syncBackCallback")


def test_the_app_tells_the_page_that_back_asks_it_first_so_layers_keep_no_history() -> None:
    assert re.search(r"fun backKey\(\): Boolean = true\b", bridge_methods()["backKey"])
    layers = (ROOT / "src/mtg_gateway/static/layers.js").read_text()
    assert "native.backKey" in layers


def test_the_pull_layer_learns_of_a_touch_at_once_without_waiting_for_the_ui_thread() -> None:
    pull = bridge_methods()["pullAllowed"]
    assert "pagePull = allowed" in pull
    assert "onGatewayPage" not in pull and ".post" not in pull
    assert re.search(r"@Volatile private var pagePull", source("MainActivity.kt"))


def test_the_process_wide_service_worker_client_never_keeps_a_finished_screen_alive() -> None:
    client = block("MainActivity.kt", r"return object : ServiceWorkerClient\(\) ")
    assert "ref.get()?." in client and not re.search(r"\bactivity\b", client)


def test_a_destroyed_screen_never_unhooks_a_newer_screens_client() -> None:
    release = function("MainActivity.kt", "release")
    assert in_order(
        release, r"if \(owner\?\.get\(\) !== activity\) return", r"setServiceWorkerClient\(null\)"
    )


def test_the_service_goes_to_the_foreground_before_it_may_stop_itself() -> None:
    start = function("NotifyService.kt", "onStartCommand")
    before = start.split("startForeground(", 1)[0]
    assert "stopSelf" not in before and "return" not in before and "isKey" not in before


@pytest.mark.parametrize(
    ("which", "call"),
    [("onStartCommand", r"startForeground\("), ("start", r"startForegroundService\(")],
)
def test_a_foreground_start_android_refuses_never_crashes_the_app(which: str, call: str) -> None:
    body = function("NotifyService.kt", which)
    assert in_order(body, r"try \{", call, r"\} catch \(e: (RuntimeException|Exception)\)")


def test_android_starts_the_listener_again_after_stopping_it_for_memory() -> None:
    start = function("NotifyService.kt", "onStartCommand")
    assert start.rstrip(" }").endswith("return START_STICKY")


def test_a_connection_that_ends_at_once_backs_off_like_a_failed_one() -> None:
    loop = function("NotifyService.kt", "loop")
    assert in_order(
        loop,
        r"Push\.Refusal\.NONE && SystemClock\.elapsedRealtime\(\) - started < Push\.WORKED_MS\) \{",
        r"outcome = Push\.Refusal\.RETRY",
        r"when \(outcome\)",
    )


def test_a_refused_key_is_forgotten_so_notifications_stop_for_good() -> None:
    loop = function("NotifyService.kt", "loop")
    stop = loop.split("Push.Refusal.STOP -> {", 1)[1].split("}", 1)[0]
    assert in_order(stop, r"prefs\.pushKey = null", r"stopSelf\(\)")


def test_an_alarm_is_set_before_each_wait_so_a_sleeping_phone_tries_again() -> None:
    loop = function("NotifyService.kt", "loop")
    assert in_order(loop, r"retryAt = SystemClock", r"\bschedule\(\)", r"wake\.wait\(")


def test_a_try_that_fell_due_in_deep_sleep_runs_as_soon_as_the_phone_wakes() -> None:
    loop = function("NotifyService.kt", "loop")
    assert in_order(
        loop,
        r"while \(running\) \{",
        r"val left = retryAt - SystemClock\.elapsedRealtime\(\)",
        r"if \(left <= 0\) break",
        r"wake\.wait\(left\)",
    )


def test_a_stream_that_stalls_before_its_first_message_is_asked_again_from_its_last_line() -> None:
    listen = function("NotifyService.kt", "listen")
    assert "Push.since(prefs.pushLastId, prefs.pushLastTime)" in listen
    assert in_order(
        listen,
        r"r\.readLine\(\)",
        r"if \(prefs\.pushLastId == null\) Push\.lineTime\(line\)\?\.let \{ prefs\.pushLastTime = it \}",
    )


def test_the_alarms_drop_of_a_quiet_connection_runs_off_the_main_thread() -> None:
    tick = function("NotifyService.kt", "tick")
    assert "disconnect()" in tick
    assert tick.count("disconnect()") == len(
        re.findall(r"Thread\(\{ c\.disconnect\(\) \}[^)]*\)\.start", tick)
    )


def test_every_wake_lock_is_taken_with_a_time_limit() -> None:
    takes = [a for f in CODE.glob("*.kt") for a in re.findall(r"\.acquire\(([^)]*)\)", f.read_text())]
    assert takes and all(a.strip() for a in takes), takes


def test_a_message_read_or_dismissed_elsewhere_leaves_this_phone() -> None:
    handle = function("NotifyService.kt", "handle")
    remove = handle.split("is Push.Action.Remove ->", 1)[1].split("Push.Action.Alive", 1)[0]
    assert "nm.cancel(action.tag, MESSAGE_ID)" in remove


def test_every_notification_tap_opens_the_apps_own_screen_with_its_link_rules() -> None:
    text = flat(source("NotifyService.kt"))
    opened = re.findall(r"PendingIntent\.getActivity\(\s*(?:this|context), [^,]+, (\w+),", text)
    built = re.findall(r"val open = Intent\(([^)]*)\)", text)
    assert opened and len(opened) == len(built) and set(opened) == {"open"}
    assert all("MainActivity::class.java" in b for b in built), built


def test_a_deck_message_updated_while_it_shows_does_not_sound_again() -> None:
    assert ".setOnlyAlertOnce(true)" in function("NotifyService.kt", "message")


def test_each_kind_of_alert_stacks_in_a_group_of_its_own() -> None:
    assert re.search(
        r"\.setGroup\(GROUP_PREFIX \+ m\.kind\.ifEmpty \{", function("NotifyService.kt", "message")
    )
    assert "GROUP_PREFIX + kind.ifEmpty" in function("NotifyService.kt", "summarize")


def test_mark_read_takes_the_message_off_the_phone_before_any_network_call() -> None:
    mark = block("NotifyService.kt", r"class MarkRead : BroadcastReceiver\(\) ")
    assert in_order(mark, r"nm\?\.cancel\(tag, MESSAGE_ID\)", r"goAsync\(\)", r"openConnection\(\)")


def test_mark_read_reaches_the_gateway_so_the_bell_and_other_phones_follow() -> None:
    mark = block("NotifyService.kt", r"class MarkRead : BroadcastReceiver\(\) ")
    assert in_order(mark, r"Push\.READ_PATH", r"write\(Push\.readBody\(tag\)", r"c\.responseCode")


def test_a_channel_exists_for_a_test_message_or_one_that_names_no_kind() -> None:
    general = re.search(r'const val GENERAL = "(\w+)"', source("Push.kt")).group(1)
    assert f'const val CHANNEL_MESSAGES = "{general}"' in source("NotifyService.kt")
    made = function("NotifyService.kt", "channels")
    assert re.search(r"createNotificationChannel\(\s*NotificationChannel\(CHANNEL_MESSAGES,", made)


def test_one_gateways_sign_in_provider_is_never_used_for_another() -> None:
    asked = function("Prefs.kt", "providerFor")
    assert re.search(r"if \(p\.getString\(KEY_PROVIDER_FOR, null\) == gateway\) .*KEY_PROVIDER, null", asked)
    assert "else null" in asked


def test_a_pending_sign_in_is_wiped_whole_when_read_so_a_code_finishes_only_once() -> None:
    kept = set(re.findall(r"put\w+\((KEY_\w+),", function("Prefs.kt", "setPendingSignIn")))
    wiped = set(re.findall(r"remove\((KEY_\w+)\)", function("Prefs.kt", "takePendingSignIn")))
    assert kept and kept == wiped


def test_a_browser_sign_in_older_than_the_longest_wait_is_not_finished() -> None:
    take = function("Prefs.kt", "takePendingSignIn")
    assert re.search(r"now - at <= BrowserSignIn\.MAX_AGE_MS\) verifier else null", take)


def test_the_app_waits_longer_than_two_of_the_gateways_keepalives_before_giving_up() -> None:
    assert number("Push.kt", "READ_TIMEOUT_MS") > 2 * STREAM_KEEPALIVE * 1000


def test_the_apps_working_photo_is_as_large_as_the_pages() -> None:
    page = (ROOT / "src/mtg_gateway/scan/static/scan.js").read_text()
    assert number("ScanGlue.kt", "PHOTO_MAX") == int(re.search(r"const PHOTO_MAX = (\d+);", page).group(1))


def run_glue(steps: str) -> dict:
    stubs = """
    const events = [], tabs = [];
    const box = { textContent: '', setAttribute() {}, remove() {} };
    global.window = global;
    global.document = { addEventListener() {}, getElementById: () => null, createElement: () => ({
        getContext: () => ({ drawImage() {} }), setAttribute() {} }),
      body: { querySelector: () => box, appendChild() {} }, querySelector: () => null };
    global.Image = class { set src(u) { this.naturalWidth = 8; this.naturalHeight = 8;
      setImmediate(() => this.onload()); } };
    global.MtgNative = { scanEvent: (j) => events.push(JSON.parse(j)) };
    const nothing = () => {};
    window.__scan = { state: { items: [], tab: 'camera', ocrState: 'missing', pending: null },
      flattenCard: () => null, flatTitleRegion: nothing, infoRegionOf: nothing, scanRegion: async () => {},
      showTab: (t) => tabs.push(t), noCardFrame: nothing, undoLastAdd: nothing };
    """
    script = f"{stubs}\neval({json.dumps(android_glue())});\n{steps}\n"
    out = subprocess.run(["node", "-e", script], capture_output=True, text=True, check=True, timeout=60)
    return json.loads(out.stdout)


@needs_node
def test_every_event_carries_the_installs_nonce_and_the_panel_drops_the_rest() -> None:
    got = run_glue("window.__mtgNative.begin(); process.stdout.write(JSON.stringify({ events }));")
    assert got["events"] and all(e["nonce"] == GLUE_NONCE for e in got["events"])
    panel = function("CameraPanel.kt", "onScanEvent")
    assert in_order(panel, r'if \(ev\.optString\("nonce"\) != nonce\) return', r"when \(type\)")


@needs_node
def test_the_page_leaves_its_camera_tab_so_the_app_alone_holds_the_lens() -> None:
    got = run_glue("window.__mtgNative.begin(); process.stdout.write(JSON.stringify({ tabs }));")
    assert got["tabs"] == ["list"]


@needs_node
def test_a_photo_never_reports_the_card_an_earlier_one_left_waiting() -> None:
    got = run_glue(
        """
        window.__scan.state.pending = { card: { name: 'Sol Ring', set: 'frc', collector_number: '21' } };
        window.__mtgNative.onPhoto('https://gateway.example/p/1', null);
        setTimeout(() => process.stdout.write(JSON.stringify({ events })), 50);
        """
    )
    done = [e for e in got["events"] if e["type"] == "done"]
    assert len(done) == 1
    assert (done[0]["pending"], done[0]["matched"], done[0]["name"]) == (False, False, "")


@needs_node
@pytest.mark.parametrize(
    ("page", "own"),
    [("{}", False), ("{ __scan: {} }", False), ("{ __scan: { ownCamera: true } }", True)],
)
def test_only_a_page_with_its_own_live_camera_replaces_the_camera_panel(page: str, own: bool) -> None:
    probe = re.search(r'const val OWN_CAMERA: String = "([^"]*)"', source("ScanGlue.kt")).group(1)
    script = f"global.window = {page}; process.stdout.write(JSON.stringify(eval({json.dumps(probe)})));"
    out = subprocess.run(["node", "-e", script], capture_output=True, text=True, check=True, timeout=60)
    assert json.loads(out.stdout) is own


def test_a_photo_the_phone_refuses_to_save_fails_the_way_the_app_expects() -> None:
    text = flat(source("ScanPhoto.kt"))
    assert re.search(r"catch \(e: RuntimeException\) \{ [^}]*throw IOException\(e\) \}", text)


def test_back_on_change_gateway_returns_to_the_page_instead_of_leaving_the_app() -> None:
    create = function("SetupActivity.kt", "onCreate")
    assert in_order(
        create,
        r"gatewayOrigin\?\.let \{",
        r"addCallback\(this, object : OnBackPressedCallback\(true\)",
        r"startActivity\(Intent\(this@SetupActivity, MainActivity::class\.java\)\)",
        r"finish\(\)",
    )


def test_an_address_is_saved_only_after_it_answers_as_a_gateway_on_healthz() -> None:
    create = function("SetupActivity.kt", "onCreate")
    assert in_order(
        create,
        r"val problem = checkHealth\(r\.origin\)",
        r"if \(problem == null\) \{",
        r"prefs\.gatewayOrigin = r\.origin",
    )
    assert create.count("prefs.gatewayOrigin = ") == 1
    assert '"/healthz"' in function("SetupActivity.kt", "checkHealth")


def test_moving_to_another_gateway_stops_the_old_ones_notifications() -> None:
    create = function("SetupActivity.kt", "onCreate")
    assert in_order(
        create,
        r"if \(prefs\.gatewayOrigin != r\.origin\) NotifyService\.stop\(this\)",
        r"prefs\.gatewayOrigin = r\.origin",
    )
