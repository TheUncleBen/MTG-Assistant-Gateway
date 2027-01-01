from __future__ import annotations

import base64
from pathlib import Path

import httpx
import pytest

from .test_scan_browser import (
    GLUE_NONCE,
    _chromium_path,
    android_glue,
    card_photo,
    server,  # noqa: F401
    skewed_photo,
)
from .waits import open_page

pytest.importorskip("playwright")

APP_UA = (
    "Mozilla/5.0 (Linux; Android 16; wv) AppleWebKit/537.36 Chrome/140 Mobile Safari/537.36"
    " MTGAssistant/0.7.46"
)
PHOTO_DIR = "/__mtgassistant/photo/"
SW = Path(__file__).resolve().parents[1] / "src" / "mtg_gateway" / "scan" / "static" / "sw.js"


@pytest.fixture
def exe() -> str | None:
    found = _chromium_path()
    if found == "missing":
        pytest.skip("no Chromium available for Playwright")
    return found


@pytest.fixture
def photo(tmp_path: Path) -> bytes:
    card = tmp_path / "sol-ring-card.jpg"
    card_photo(card, "Sol Ring")
    out = tmp_path / "sol-ring.jpg"
    skewed_photo(out, card, [(300, 220), (1130, 300), (1060, 1620), (230, 1520)])
    return out.read_bytes()


def test_the_photo_url_is_never_a_gateway_page(server) -> None:  # noqa: F811
    sid = server.sign_in()
    for cookies in ({}, {"mtg_session": sid}):
        r = httpx.get(f"{server.base}{PHOTO_DIR}1", cookies=cookies, follow_redirects=False)
        assert r.status_code == 404, (r.status_code, r.headers)
        assert "image" not in r.headers.get("content-type", "")


def test_the_scan_worker_leaves_the_app_photo_alone() -> None:
    js = SW.read_text(encoding="utf-8")
    handler = js[js.index("addEventListener('fetch'") :]
    assert "const APP_PHOTO = '/__mtgassistant/';" in js
    early = "if (url.pathname.startsWith(APP_PHOTO)) return;"
    assert early in handler
    assert handler.index(early) < min(handler.index("if (event.request.method"), handler.index("respondWith"))


def test_the_app_photo_reaches_the_page_through_its_service_worker(server, exe, photo: bytes) -> None:  # noqa: F811
    from playwright.sync_api import sync_playwright

    sid = server.sign_in()
    served: dict[int, bytes] = {}
    asked: list[str] = []
    b64 = base64.b64encode(photo).decode()
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=exe, args=["--no-sandbox"])
        ctx = browser.new_context(
            viewport={"width": 412, "height": 915}, is_mobile=True, has_touch=True, user_agent=APP_UA
        )
        ctx.add_cookies([{"name": "mtg_session", "value": sid, "url": server.base}])

        def app(route) -> None:
            url = route.request.url
            asked.append(url)
            n = int(url.rsplit("/", 1)[1])
            if n in served:
                headers = {"Content-Type": "image/jpeg", "Cache-Control": "no-store"}
                route.fulfill(status=200, body=served[n], headers=headers)
            else:
                route.continue_()

        ctx.route(f"**{PHOTO_DIR}*", app)
        page = ctx.new_page()
        errors: list[str] = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        open_page(page, f"{server.base}/scan", idle=False)
        page.wait_for_function("() => window.__scan && window.__scan.flattenCard")
        page.wait_for_function(
            "() => navigator.serviceWorker.controller"
            " && navigator.serviceWorker.controller.scriptURL.includes('/scan/sw.js')",
            timeout=15_000,
        )
        page.evaluate(
            """() => { window.__events = [];
                 window.MtgNative = { scanEvent: (j) => window.__events.push(JSON.parse(j)),
                                      openCamera: () => {}, version: () => 'test' };
                 window.__scanOcrOverride = async (canvas, kind) => kind === 'info'
                   ? {text: '', confidence: 0, words: []}
                   : {text: 'Sol Ring', confidence: 95, words: []}; }"""
        )
        assert page.evaluate(android_glue()) == "installed"
        assert page.evaluate("() => window.__mtgNative.begin()") == "ok"

        def shoot(n: int) -> str:
            page.evaluate("() => { window.__events = []; window.__scan.state.pending = null; }")
            out = page.evaluate(f"() => window.__mtgNative.onPhoto('{server.base}{PHOTO_DIR}{n}', null)")
            assert out == f"ok:{n}", out
            return out

        def wait_for(kind: str) -> dict:
            page.wait_for_function(f"() => window.__events.some((e) => e.type === '{kind}')", timeout=30_000)
            ev = page.evaluate(f"() => window.__events.find((e) => e.type === '{kind}')")
            assert ev["nonce"] == GLUE_NONCE
            return ev

        served[1] = photo
        shoot(1)
        done = wait_for("done")
        assert "error" not in done and done["matched"] is True and done["name"] == "Sol Ring", done
        assert not any(e["type"] == "photo-direct" for e in page.evaluate("() => window.__events"))
        assert asked == [f"{server.base}{PHOTO_DIR}1"]

        shoot(2)
        ask = wait_for("photo-direct")
        assert ask["seq"] == 2
        assert page.evaluate("() => window.__events.some((e) => e.type === 'done')") is False
        assert page.evaluate(f"() => window.__mtgNative.photoData(2, {b64!r})") == "ok"
        done = wait_for("done")
        assert done["seq"] == 2 and "error" not in done and done["matched"] is True, done
        assert page.evaluate(f"() => window.__mtgNative.photoData(2, {b64!r})") == "stale"
        shoot(3)
        assert wait_for("photo-direct")["seq"] == 3
        assert page.evaluate(f"() => window.__mtgNative.photoData(2, {b64!r})") == "stale"

        assert page.evaluate("() => window.__mtgNative.photoData(3, '')") == "ok"
        done = wait_for("done")
        assert done["seq"] == 3 and done["error"] == "photo-lost", done

        page.evaluate("() => { window.__events = []; }")
        shoot(4)
        wait_for("photo-direct")
        done = wait_for("done")
        assert done["seq"] == 4 and done["error"] == "photo-lost", done
        assert errors == []
        browser.close()


APP = Path(__file__).resolve().parents[1] / "android" / "app" / "src" / "main" / "kotlin"
APP = APP / "local" / "mtgassistantgateway" / "app"


def test_the_app_answers_the_photo_on_either_webview_path() -> None:
    import re

    src = (APP / "MainActivity.kt").read_text(encoding="utf-8")
    assert "import android.webkit.ServiceWorkerController" in src
    register = (
        "ServiceWorkerController.getInstance()" + ".setServiceWorkerClient(ServiceWorkerClients.photo(this))"
    )
    assert register in src
    calls = re.findall(r"photoResponse\(request\.url\.toString\(\)\)", src)
    assert len(calls) == 2, calls
    body = src[src.index("internal fun photoResponse") :]
    body = body[: body.index("\n    }\n")]
    assert "ScanGlue.photoSeqOf(origin, url) ?: return null" in body
    assert "wanted != current.first" in body and '"Cache-Control" to "no-store"' in body
    assert "WeakReference<MainActivity>" in src and "ServiceWorkerClients.release(this)" in src
    direct = src[src.index("override fun photoDirect") :]
    direct = direct[: direct.index("\n            }\n")]
    assert "if (!onScanPage()) return" in direct
    assert "current.first == seq" in direct and "photo = null" in direct
    assert "ScanGlue.photoData(seq, b64)" in direct
    gradle = (APP.parents[5] / "build.gradle.kts").read_text(encoding="utf-8")
    assert int(re.search(r"minSdk = (\d+)", gradle).group(1)) >= 24
    panel = (APP / "CameraPanel.kt").read_text(encoding="utf-8")
    assert '"photo-direct" ->' in panel and "host.photoDirect(seq)" in panel
    lost = (
        "ShotLine.Outcome.PhotoLost -> "
        + "pageDone(activity.getString(R.string.scan_photo_lost), stopAuto = true, missed = true)"
    )
    assert lost in panel
    strings = (APP.parents[3] / "res" / "values" / "strings.xml").read_text(encoding="utf-8")
    assert "The app couldn’t hand the photo to the page. Tap Shoot to try again." in strings
