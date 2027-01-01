from __future__ import annotations

import re

import pytest

from .kept_android import CODE, _close, flat, function, in_order, resource, source

CATCHES_ANY_RUNTIME = {"RuntimeException", "Exception", "Throwable"}


def whole(name: str) -> str:
    return flat(source(name))


def main_kt() -> str:
    return whole("MainActivity.kt")


def main_fun(which: str) -> str:
    return function("MainActivity.kt", which)


def block(text: str, pattern: str) -> str:
    m = re.search(pattern, text)
    assert m, pattern
    brace = text.index("{", m.end())
    return text[brace + 1 : _close(text, brace, "{}")]


def otherwise(text: str, pattern: str) -> str:
    m = re.search(pattern, text)
    assert m, pattern
    end = _close(text, text.index("{", m.end()), "{}")
    tail = re.compile(r" ?else \{").match(text, end + 1)
    assert tail, "no else after " + pattern
    return text[tail.end() : _close(text, tail.end() - 1, "{}")]


def test_the_scan_page_is_parked_on_its_list_before_the_panel_takes_the_camera() -> None:
    panel = main_fun("openPanelOnPage")
    begun = block(panel, r"web\.evaluateJavascript\(ScanGlue\.BEGIN\)")
    assert "openCamera(pendingAuto)" in begun
    assert panel.count("openCamera(") == 1
    begin = block(whole("ScanGlue.kt"), r"begin: function \(\)")
    assert "s.showTab('list')" in begin


def test_the_scan_page_is_reloaded_for_its_hooks_once_and_never_in_a_loop() -> None:
    panel = main_fun("openPanelOnPage")
    again = block(panel, r"else if \(!scanReloaded\)")
    assert in_order(again, r"scanReloaded = true", r"web\.loadUrl\(")


def test_the_auth_tab_launcher_is_registered_while_the_activity_is_built_as_android_requires() -> None:
    assert re.search(r"\bval authTab = AuthTabIntent\.registerActivityResultLauncher\(this\)", main_kt())


def test_the_browser_probe_never_uses_the_gateways_address_which_the_app_may_claim() -> None:
    probe = main_fun("customTabBrowser")
    address = re.search(r'Intent\(Intent\.ACTION_VIEW, Uri\.parse\("(https://[^"]+)"\)\)', probe)
    assert address
    assert not re.search(r"\borigin\b", probe)


def test_a_sign_in_tries_the_https_return_first() -> None:
    assert "first: SignInLeg = SignInLeg.HTTPS_AUTH_TAB" in main_kt()


def test_the_scheme_return_is_used_only_after_https_or_where_https_cannot_work() -> None:
    start = main_fun("startBrowserSignIn")
    https = (
        r"val host = if \(first == SignInLeg\.HTTPS_AUTH_TAB\) BrowserSignIn\.authTabHost\(origin\) else null"
    )
    assert re.search(https, start)
    assert "schemeReturn = host == null" in start


def test_the_browser_chooser_leaves_this_app_out_so_sign_in_never_returns_into_its_page() -> None:
    start = main_fun("startBrowserSignIn")
    chooser = start.split("Intent.createChooser(tab.intent, null)")[1].split("Log.i(")[0]
    left_out = r"EXTRA_EXCLUDE_COMPONENTS, arrayOf\(ComponentName\(this, MainActivity::class\.java\)\)"
    assert re.search(left_out, chooser)


def test_a_refused_scheme_return_which_gave_no_code_goes_on_in_a_custom_tab() -> None:
    result = main_fun("onAuthTabResult")
    refused = block(result, r"BrowserSignIn\.isSchemeRefusal\(returned\) ->")
    assert "startBrowserSignIn(it.next, it.fresh, SignInLeg.CUSTOM_TAB)" in refused


def test_a_failed_https_verification_tries_the_scheme_auth_tab_before_a_custom_tab() -> None:
    result = main_fun("onAuthTabResult")
    step = "if (started.leg == SignInLeg.HTTPS_AUTH_TAB) SignInLeg.SCHEME_AUTH_TAB else SignInLeg.CUSTOM_TAB"
    assert step in result
    assert "startBrowserSignIn(started.next, started.fresh, nextLeg)" in result


def test_a_sign_in_code_is_consumed_only_once() -> None:
    take = main_fun("takeSignInCode")
    assert in_order(take, r"BrowserSignIn\.codeOf\(", r"intent\.action = null", r"return code")
    assert "if (intent?.action != Intent.ACTION_VIEW) return null" in take


def test_an_address_the_glue_cannot_quote_never_crashes_the_app() -> None:
    assert "require(PHOTO_URL.matches(url))" in function("ScanGlue.kt", "onPhoto")
    handoff = main_fun("openCamera")
    tried = re.search(
        r"try \{ ScanGlue\.onPhoto\(.*?\} catch \(e: (\w+)\) \{ panel\.handoffFailed\(\)", handoff
    )
    assert tried and tried.group(1) in {"IllegalArgumentException", *CATCHES_ANY_RUNTIME}


def test_the_photo_the_page_asked_for_is_handed_out_only_once() -> None:
    direct = block(main_kt(), r"override fun photoDirect\(seq: Int\)")
    assert "current.first == seq" in direct
    assert in_order(direct, r"val current = photo\b", r"\bphoto = null\b", r"web\.evaluateJavascript\(")


def test_the_pages_camera_comes_back_only_once_the_panels_camera_is_released() -> None:
    close = main_fun("closeCamera")
    released = block(close, r"panel\.destroy")
    assert "web.evaluateJavascript(ScanGlue.END, null)" in released
    assert close.count("ScanGlue.END") == 1


def test_slow_photo_conversion_never_runs_on_the_main_thread() -> None:
    picked = main_fun("onActivityResult")
    worker = block(picked, r"\bThread\(")
    assert "FilePick.forPage(" in worker
    assert main_kt().count("FilePick.forPage(") == 1
    assert re.search(r'\}, "[\w-]+"\)\.start\(\)', picked)


def test_a_camera_refused_for_good_opens_the_apps_settings_page() -> None:
    answer = main_fun("onRequestPermissionsResult")
    for_good = r"if \(!shouldShowRequestPermissionRationale\(Manifest\.permission\.CAMERA\)\)"
    assert "ACTION_APPLICATION_DETAILS_SETTINGS" in block(answer, for_good)


def test_the_app_settings_request_goes_to_the_gateway_only_and_follows_no_redirect() -> None:
    fetch = main_fun("fetchProvider")
    assert "URL(gateway + GatewayUrl.APP_CONFIG_PATH)" in fetch
    assert in_order(fetch, r"conn\.instanceFollowRedirects = false", r"conn\.responseCode")


def test_no_code_calls_read_n_bytes_which_the_oldest_supported_android_lacks() -> None:
    for path in CODE.glob("*.kt"):
        assert not re.search(r"\.readNBytes\(", path.read_text()), path.name
    assert "read(buf, 0, " in main_fun("readNBytesCompat")


def test_an_outside_link_opens_only_apps_that_take_links_from_a_browser() -> None:
    out = main_fun("openExternal")
    assert in_order(out, r"Intent\.ACTION_VIEW, uri", r"startActivity\(intent\)")
    assert "addCategory(Intent.CATEGORY_BROWSABLE)" in out
    assert "intent.component = null" in out and "intent.selector = null" in out


def test_a_download_outlives_its_screen_by_using_the_application_context() -> None:
    download = main_fun("download")
    assert "val app = applicationContext" in download
    worker = block(download, r"\bThread")
    assert "fetchToDownloads(app, " in worker
    assert not re.search(r"\bthis\b", worker)


def test_a_download_follows_no_redirect_and_says_the_session_ended() -> None:
    fetch = main_fun("fetchToDownloads")
    assert in_order(fetch, r"conn\.instanceFollowRedirects = false", r"conn\.responseCode")
    assert "if (code in 300..399 || code == 401) return app.getString(R.string.download_signed_out)" in fetch


def test_back_is_taken_over_only_when_there_is_somewhere_to_go() -> None:
    sync = main_fun("syncBackCallback")
    assert "backCallback.isEnabled = camera != null || web.canGoBack() || layerOpen" in sync


def test_a_link_intent_is_consumed_so_a_recreate_does_not_follow_it_again() -> None:
    take = main_fun("takeLink")
    assert in_order(take, r"intent\.action = null", r"return target\b")


def test_only_a_gateway_page_is_ever_loaded_for_a_shared_or_pasted_link() -> None:
    linked = main_fun("linkedPage")
    returned = re.findall(r"\breturn ([\w.]+)", linked)
    assert set(returned) == {"null", "target.url"}
    assert "is SharedLink.Target.Open -> return target.url" in linked


def test_discords_own_share_is_answered_with_how_to_share_the_deck_link() -> None:
    linked = main_fun("linkedPage")
    assert "SharedLink.isDiscord(target.first) -> getString(R.string.link_discord_message)" in linked
    strings = {s.get("name"): s.text or "" for s in resource("values/strings.xml").iter("string")}
    assert "archidekt.com link" in strings["link_discord_message"]


def test_only_the_photo_number_in_flight_is_served() -> None:
    served = main_fun("photoResponse")
    gone = block(served, r"if \(current == null \|\| wanted != current\.first\)")
    assert "404" in gone
    assert "val wanted = ScanGlue.photoSeqOf(origin, url) ?: return null" in served


def test_a_tapped_link_always_opens_and_only_untapped_ones_are_rate_limited() -> None:
    asked = block(main_kt(), r"Nav\.BROWSER ->")
    assert re.search(r"if \(request\.hasGesture\(\) \|\| nav\.openUnasked\(", asked)
    assert "openExternal(request.url)" in asked


def test_a_new_page_load_takes_down_the_older_error_message() -> None:
    started = main_fun("onPageStarted")
    before = started.split("nav.pageStarted(url)")[0]
    assert "errorBox.visibility = View.GONE" in before


def test_a_foreign_page_that_keeps_coming_back_is_stopped_and_not_reopened_in_a_loop() -> None:
    refused = block(main_fun("onPageStarted"), r"if \(!allowed\)")
    handed = block(refused, r"if \(nav\.handOff\(SystemClock\.elapsedRealtime\(\)\)\)")
    assert "openExternal(" in handed
    stopped = otherwise(refused, r"if \(nav\.handOff\(")
    assert "openExternal(" not in stopped and "retryHome = true" in stopped


def test_a_refused_page_is_unloaded_so_its_scripts_stop_running() -> None:
    refused = block(main_fun("onPageStarted"), r"if \(!allowed\)")
    stopped = otherwise(refused, r"if \(nav\.handOff\(")
    assert in_order(refused, r"view\.stopLoading\(\)", r"if \(nav\.handOff\(")
    assert "view.loadUrl(BLANK)" in stopped


def test_back_never_reloads_the_refused_page_under_the_blank_one() -> None:
    blank = block(main_fun("onPageFinished"), r"if \(url == BLANK\)")
    assert in_order(blank, r"view\.clearHistory\(\)", r"syncBackCallback\(\)")


def test_a_gateway_page_after_a_browser_sign_in_checks_for_an_update() -> None:
    finished = main_fun("onPageFinished")
    signed_in = re.search(r"val signedIn = (.*?) if \(nav\.pageFinished", finished)
    assert signed_in and "|| signInPosted" in signed_in.group(1)
    assert "updater.checkAtSetPoint()" in block(finished, r"if \(signedIn\)")
    assert in_order(main_fun("finishBrowserSignIn"), r"signInPosted = true", r"web\.postUrl\(")


def test_after_sign_in_or_a_refusal_those_pages_leave_the_history() -> None:
    assert "if (nav.pageFinished(url)) view.clearHistory()" in main_fun("onPageFinished")


def test_a_theme_redraw_never_happens_under_a_file_being_picked() -> None:
    finished = main_fun("onPageFinished")
    assert "recreate()" in block(finished, r"if \(themePending && fileCallback == null\)")
    assert finished.count("recreate()") == 1


def test_a_new_page_closes_the_camera_panel_before_it_can_start_its_own_camera() -> None:
    finished = main_fun("onPageFinished")
    assert in_order(finished, r"if \(camera != null\) closeCamera\(\)", r"scanPageReady\(\)")


def test_a_pending_scan_is_dropped_when_another_page_loads_first() -> None:
    finished = main_fun("onPageFinished")
    scan = r'if \(gateway && GatewayUrl\.pathStartsWith\(url, "/scan"\)\)'
    assert "pendingCamera = false" in otherwise(finished, scan)


def test_an_older_gateway_without_a_scan_page_is_told_to_the_member() -> None:
    error = main_fun("onReceivedHttpError")
    missing = block(error, r"errorResponse\.statusCode == 404\)")
    assert "pendingCamera = false" in missing
    assert re.search(r"Toast\.makeText\([^;]*R\.string\.scan_page_missing\)[^{}]*?\.show\(\)", missing)


def test_chromiums_error_code_goes_to_the_log_and_never_to_the_screen() -> None:
    error = main_fun("onReceivedError")
    logged = r'Log\.\w\(TAG, "[^"]*"\)'
    assert any("error.description" in line for line in re.findall(logged, error))
    shown = re.sub(logged, "", error)
    assert "error.description" not in shown
    assert not re.search(r"errorText\.(text = [^}]*\+|append)", shown)


def test_a_dead_renderer_is_replaced_and_reported_handled_so_the_app_does_not_crash() -> None:
    gone = main_fun("onRenderProcessGone")
    assert in_order(
        gone, r"view\.destroy\(\)", r"web = WebView\(", r"configureWebView\(\)", r"web\.loadUrl\(url\)"
    )
    assert set(re.findall(r"\breturn (\w+)", gone)) == {"true"}


@pytest.mark.parametrize("check", [r"!wantsOnlyCamera", r"!GatewayUrl\.isGateway\(origin, request\.origin"])
def test_the_camera_is_granted_to_the_gateways_own_pages_only(check: str) -> None:
    asked = main_fun("onPermissionRequest")
    refusal = re.search(r"if \((.*?)\) \{ request\.deny\(\) return \}", asked)
    assert refusal and re.search(check, refusal.group(1))
    assert " && " not in refusal.group(1)
    assert in_order(asked, r"request\.deny\(\) return", r"request\.grant\(")


def test_only_a_gateway_page_can_open_the_file_picker() -> None:
    chooser = main_fun("onShowFileChooser")
    guard = r"if \(!GatewayUrl\.isGateway\(origin, web\.url\)\) return false"
    assert in_order(chooser, guard, r"fileCallback = filePathCallback", r"startActivityForResult\(")
