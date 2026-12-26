from __future__ import annotations

import re

import pytest

from .kept_android import ROOT, A, _close, flat, function, in_order, manifest, resource, source

SCAN_JS = ROOT / "src" / "mtg_gateway" / "scan" / "static" / "scan.js"
CATCHES_ANY_RUNTIME = {"RuntimeException", "Exception", "Throwable"}


def whole(name: str) -> str:
    return flat(source(name))


def block(text: str, pattern: str) -> str:
    m = re.search(pattern, text)
    assert m, pattern
    brace = text.index("{", m.end())
    return text[brace + 1 : _close(text, brace, "{}")]


def caught_around(body: str, call: str) -> dict[str, str]:
    for m in re.finditer(r"\btry \{", body):
        stop = _close(body, m.end() - 1, "{}")
        if not re.search(call, body[m.end() : stop]):
            continue
        out: dict[str, str] = {}
        rest = stop + 1
        while c := re.compile(r" ?catch \(\w+: ([\w.]+)\) \{").match(body, rest):
            end = _close(body, c.end() - 1, "{}")
            out[c.group(1).rsplit(".", 1)[-1]] = body[c.end() : end].strip()
            rest = end + 1
        return out
    raise AssertionError("no try around " + call)


def own_level(body: str) -> str:
    depth, out = 0, []
    for ch in body:
        depth += ch == "{"
        if depth == 0:
            out.append(ch)
        depth -= ch == "}"
    return "".join(out)


def on_create() -> str:
    return block(whole("MainActivity.kt"), r"override fun onCreate\(savedInstanceState")


def test_a_late_answer_for_an_earlier_photo_never_ends_the_photo_in_flight() -> None:
    event = function("CameraPanel.kt", "onScanEvent")
    completion = block(event, r"if \(completion\)")
    stale = r'if \(expectedSeq >= 0 && ev\.optInt\("seq", -1\) != expectedSeq\) return'
    assert re.search(stale, completion)
    assert in_order(event, stale, r"when \(type\)", r"pageDone\(")


def test_direct_capture_is_asked_only_for_the_photo_in_flight() -> None:
    event = function("CameraPanel.kt", "onScanEvent")
    guard = re.search(r"if \((.*?)\) host\.photoDirect\(seq\)", event)
    assert guard
    assert "awaitingPage &&" in guard.group(1) and "seq == expectedSeq" in guard.group(1)


def test_a_slow_phone_gets_at_least_half_a_minute_to_read_a_photo_before_it_counts_as_lost() -> None:
    panel = whole("CameraPanel.kt")
    ms = re.search(r"PAGE_TIMEOUT_MS = ([\d_]+)L", panel)
    assert ms and int(ms.group(1).replace("_", "")) >= 30_000
    assert "postDelayed(watchdog, PAGE_TIMEOUT_MS)" in function("CameraPanel.kt", "onOcr")


@pytest.mark.parametrize(
    ("link", "shared"),
    [
        ("https://archidekt.com/decks/1", True),
        ("https://gateway.example.test/decks/1", False),
        ("https://archidekt.com.example.test/decks/1", False),
    ],
)
def test_only_an_archidekt_link_that_anyone_can_open_is_shared_as_the_deck(link: str, shared: bool) -> None:
    body = function("DeckShare.kt", "open")
    m = re.search(r'val link = archidektUrl\?\.takeIf \{ it\.startsWith\("([^"]+)"\) \} \?: return', body)
    assert m
    assert link.startswith(m.group(1)) is shared


def test_before_android_14_the_gateway_link_goes_in_the_shared_text_after_the_public_one() -> None:
    body = function("DeckShare.kt", "open")
    assert re.search(r"val older = Build\.VERSION\.SDK_INT < Build\.VERSION_CODES\.UPSIDE_DOWN_CAKE", body)
    call = re.search(r"val text = shareText\((.*?)\) val send", body)
    assert call and re.search(r"\bolder\b.*\bgatewayUrl\b", call.group(1))
    assert "putExtra(Intent.EXTRA_TEXT, text)" in body
    assert in_order(whole("DeckShare.kt"), r"fun shareText\(", r"append\(link\)", r"append\(gatewayUrl\)")


def test_the_app_confirms_a_copy_itself_only_where_android_does_not() -> None:
    receive = function("DeckShare.kt", "onReceive")
    old = block(receive, r"if \(Build\.VERSION\.SDK_INT < Build\.VERSION_CODES\.TIRAMISU\)")
    assert "Toast.makeText(" in old
    assert receive.count("Toast.makeText(") == 1


def test_the_last_picks_copies_are_removed_before_new_ones_are_written() -> None:
    pick = function("FilePick.kt", "forPage")
    assert in_order(pick, r"dir\.deleteRecursively\(\)", r"uris\.mapIndexed", r"FileOutputStream\(")


def test_two_photos_with_the_same_name_are_written_to_separate_folders() -> None:
    pick = function("FilePick.kt", "forPage")
    index = re.search(r"uris\.mapIndexed \{ (\w+), \w+ ->", pick)
    out = re.search(r"val out = (.*?) try \{", pick)
    assert index and out
    assert re.search(rf"\b{index.group(1)}\.toString\(\)", out.group(1))


def test_a_photo_that_cannot_be_converted_is_passed_on_as_it_is() -> None:
    caught = caught_around(function("FilePick.kt", "forPage"), r"ImageDecoder\.decodeBitmap")
    assert "IOException" in caught
    for kind, body in caught.items():
        assert body.endswith("uri") and "throw" not in body, kind


def test_a_decoder_that_does_not_know_a_picked_file_never_crashes_the_app() -> None:
    caught = caught_around(function("FilePick.kt", "forPage"), r"ImageDecoder\.decodeBitmap")
    assert CATCHES_ANY_RUNTIME & set(caught)


def test_only_the_redirect_straight_after_the_consent_page_may_go_to_the_provider() -> None:
    admit = function("GatewayUrl.kt", "admit")
    assert in_order(admit, r"= afterConsent\b", r"\bafterConsent = false\b", r"if \(redirect")


def test_the_keyboard_is_added_as_padding_because_the_window_no_longer_resizes_for_it() -> None:
    body = function("Insets.kt", "padSystemBars")
    assert "val ime = insets.getInsets(WindowInsets.Type.ime())" in body
    padding = re.search(r"v\.setPadding\((.*?)\) WindowInsets\.CONSUMED", body)
    assert padding and re.search(r"maxOf\(bars\.bottom, ime\.bottom\)$", padding.group(1))


def test_a_panel_pinned_to_the_bottom_does_not_grow_at_the_top() -> None:
    body = function("Insets.kt", "padSystemBars")
    assert "val originalTop = root.paddingTop" in body
    assert "v.setPadding(bars.left, if (top) bars.top else originalTop," in body


def test_the_bar_strips_alpha_is_set_after_the_colour_which_resets_it() -> None:
    body = function("Insets.kt", "colour")
    assert in_order(body, r"paint\.color = color\b", r"paint\.alpha = ")


def test_the_nonce_that_ties_scan_events_to_this_activity_is_random() -> None:
    main = whole("MainActivity.kt")
    nonce = re.search(r"val glueNonce = (.*?) @Volatile", main)
    assert nonce and "SecureRandom()" in nonce.group(1) and "nextBytes" in nonce.group(1)
    assert "ScanGlue.install(glueNonce)" in main
    assert 'if (ev.optString("nonce") != nonce) return' in function("CameraPanel.kt", "onScanEvent")


def test_a_light_or_dark_switch_never_reloads_the_page_under_unsaved_edits() -> None:
    changed = function("MainActivity.kt", "onConfigurationChanged")
    assert "themePending = night != nightMode" in changed
    assert "recreate()" not in changed
    main = next(a for a in manifest().iter("activity") if a.get(f"{A}name", "").endswith("MainActivity"))
    assert "uiMode" in main.get(f"{A}configChanges", "").split("|")


def test_before_setup_no_link_can_choose_or_prefill_the_gateway() -> None:
    before = on_create().split("origin = saved")[0]
    assert "val saved = prefs.gatewayOrigin if (saved == null)" in before
    assert not re.search(r"\bintent\b", before)
    assert not re.search(r"\bintent\??\.(data|extras|get\w*Extra)", whole("SetupActivity.kt"))


def test_retry_after_a_refused_page_goes_home_instead_of_reloading_it() -> None:
    retry = block(on_create(), r"R\.id\.error_retry\)\.setOnClickListener")
    assert re.search(r'if \(retryHome\) web\.loadUrl\(origin \+ "/"\) else web\.reload\(\)', retry)


def test_the_error_box_of_a_gateway_that_never_loads_offers_another_address() -> None:
    assert re.search(r"R\.id\.error_change\)\.setOnClickListener \{ changeGateway\(\) \}", on_create())
    box = next(v for v in resource("layout/activity_main.xml").iter() if v.get(f"{A}id") == "@+id/error_box")
    assert "@+id/error_change" in [v.get(f"{A}id") for v in box.iter()]


def test_the_launch_update_check_skips_a_recreate_such_as_a_theme_switch() -> None:
    create = on_create()
    assert create.count("updater.checkAtSetPoint()") == 1
    assert "if (savedInstanceState == null) updater.checkAtSetPoint()" in create


def test_opening_the_app_after_a_force_stop_starts_the_notification_service_again() -> None:
    assert "NotifyService.start(this)" in own_level(on_create())


def test_after_a_restore_the_saved_page_wins_over_the_old_intents_link() -> None:
    assert in_order(
        on_create(), r" savedInstanceState != null -> \{", r"web\.restoreState\(", r"linked != null ->"
    )


def test_a_restored_blank_page_which_has_no_retry_starts_at_home() -> None:
    restored = block(on_create(), r"savedInstanceState != null ->")
    home = re.search(r'if \((.*)\) web\.loadUrl\(origin \+ "/"\)', restored)
    assert home and "restored == null" in home.group(1)
    assert re.search(r"currentItem\?\.url in listOf\(null, BLANK\)", home.group(1))


def test_the_systems_limit_on_network_callbacks_never_crashes_the_app() -> None:
    caught = caught_around(function("MainActivity.kt", "watchNetwork"), r"registerDefaultNetworkCallback")
    assert CATCHES_ANY_RUNTIME & set(caught)


def test_the_web_view_keeps_the_local_storage_that_holds_the_scan_draft() -> None:
    assert "localStorage.setItem(DRAFT_KEY" in SCAN_JS.read_text()
    assert "s.domStorageEnabled = true" in function("MainActivity.kt", "configureWebView")


def test_the_live_camera_video_plays_without_a_tap() -> None:
    assert "h('video', { playsinline: true, autoplay: true" in SCAN_JS.read_text()
    assert "s.mediaPlaybackRequiresUserGesture = false" in function("MainActivity.kt", "configureWebView")


def test_a_link_that_opens_a_new_window_reaches_the_app() -> None:
    assert "s.setSupportMultipleWindows(true)" in function("MainActivity.kt", "configureWebView")
    assert "override fun onCreateWindow(" in whole("MainActivity.kt")


def test_page_text_follows_the_phones_font_size_setting() -> None:
    web = function("MainActivity.kt", "configureWebView")
    assert "s.textZoom = Math.round(resources.configuration.fontScale * 100)" in web
    main = next(a for a in manifest().iter("activity") if a.get(f"{A}name", "").endswith("MainActivity"))
    assert "fontScale" not in main.get(f"{A}configChanges", "").split("|")


def test_a_photo_request_that_reaches_the_service_worker_is_answered_there_too() -> None:
    web = function("MainActivity.kt", "configureWebView")
    assert (
        "ServiceWorkerController.getInstance().setServiceWorkerClient(ServiceWorkerClients.photo(this))"
        in web
    )
    worker = block(whole("MainActivity.kt"), r"object ServiceWorkerClients")
    assert "photoResponse(request.url.toString())" in block(worker, r"fun photo\(activity: MainActivity\)")


def test_later_puts_that_update_off_for_three_days() -> None:
    main = whole("MainActivity.kt")
    assert "updateOffer?.let(updater::later)" in block(main, r"updateLater\.setOnClickListener")
    later = function("Updater.kt", "later")
    assert (
        "snoozedUpdateCode = offer.versionCode" in later
        and "snoozedUpdateAt = System.currentTimeMillis()" in later
    )
    days = re.search(r"const val SNOOZE_MS = (\d+)L \* 24 \* 3600 \* 1000", whole("AppUpdate.kt"))
    assert days and int(days.group(1)) == 3


def test_another_accounts_key_stops_the_running_service_before_it_is_used() -> None:
    start = function("MainActivity.kt", "startNotifications")
    changed = block(start, r"if \(prefs\.pushKey != key\)")
    assert in_order(changed, r"NotifyService\.stop\(this\)", r"prefs\.pushKey = key")
    assert in_order(start, r"prefs\.pushKey = key", r"NotifyService\.start\(this\)")


def test_the_page_is_reloaded_after_notifications_start_so_it_shows_the_new_state() -> None:
    start = function("MainActivity.kt", "startNotifications")
    after = start.split("NotifyService.start(this)")[1]
    assert re.search(r"\bweb\.reload\(\)", own_level(after))


def test_the_battery_exemption_is_asked_for_at_most_once() -> None:
    ask = function("MainActivity.kt", "askToRunInBackground")
    assert in_order(
        ask, r"if \(prefs\.batteryAsked\) return", r"prefs\.batteryAsked = true", r"startActivity\("
    )


def test_a_phone_without_the_battery_settings_screen_does_not_crash() -> None:
    caught = caught_around(function("MainActivity.kt", "askToRunInBackground"), r"startActivity\(")
    assert {"ActivityNotFoundException", *CATCHES_ANY_RUNTIME} & set(caught)


def test_once_android_was_asked_a_refused_notification_permission_reads_blocked() -> None:
    state = function("MainActivity.kt", "notificationsState")
    blocked = state.split('-> "blocked"')[0]
    assert "!NotifyService.canPost(this)" in blocked and "prefs.notifyAsked" in blocked
    answer = function("MainActivity.kt", "onRequestPermissionsResult")
    assert "prefs.notifyAsked = true" in block(answer, r"REQ_PERM_NOTIFY ->")


def test_only_the_old_dynamic_shortcuts_are_removed_and_the_watchlist_one_stays() -> None:
    drop = function("MainActivity.kt", "dropDynamicShortcuts")
    old = re.search(r"\.filter \{ it in setOf\(([^)]*)\) \}", drop)
    assert old and set(re.findall(r'"(\w+)"', old.group(1))) == {"decks", "scan", "proposals"}
    assert "removeDynamicShortcuts(old)" in drop


@pytest.mark.parametrize(
    ("which", "call"),
    [
        ("dropDynamicShortcuts", r"sm\.dynamicShortcuts"),
        ("syncWatchlistShortcut", r"sm\.addDynamicShortcuts"),
    ],
)
def test_a_locked_users_shortcut_calls_never_crash_and_are_tried_again_later(which: str, call: str) -> None:
    caught = caught_around(function("MainActivity.kt", which), call)
    assert {"IllegalStateException", *CATCHES_ANY_RUNTIME} & set(caught)


def test_a_shortcut_over_the_launchers_limit_never_crashes_the_app() -> None:
    caught = caught_around(function("MainActivity.kt", "syncWatchlistShortcut"), r"sm\.addDynamicShortcuts")
    assert {"IllegalArgumentException", *CATCHES_ANY_RUNTIME} & set(caught)


def test_the_floating_button_never_covers_the_tab_bar_of_a_gateway_page() -> None:
    fab = function("MainActivity.kt", "syncFab")
    assert "if (camera == null && !gatewayPage) View.VISIBLE else View.GONE" in fab


def test_shortcuts_are_read_and_changed_off_the_screens_thread_one_change_at_a_time() -> None:
    main = whole("MainActivity.kt")
    assert "private val shortcutWork = Executors.newSingleThreadExecutor()" in main
    for which in ("dropDynamicShortcuts", "syncWatchlistShortcut"):
        calls = re.findall(rf"(.{{23}})(?<!fun ){which}\(", main)
        assert calls == ["shortcutWork.execute { "], which


def test_a_keyboards_refresh_key_goes_to_the_page_and_never_reloads_past_unsent_text() -> None:
    keys = function("PullLayout.kt", "dispatchKeyEvent")
    assert in_order(
        keys,
        r"if \(event\?\.keyCode == KeyEvent\.KEYCODE_REFRESH\) "
        r"return focusedChild\?\.dispatchKeyEvent\(event\) \?: false",
        r"return super\.dispatchKeyEvent\(event\)",
    )
